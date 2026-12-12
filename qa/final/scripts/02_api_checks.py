"""Final API checks against a running release server (real v2 model, real HTTP).

    python -m uvicorn backend.release:app --host 127.0.0.1 --port 8765 --workers 1
    python qa/final/scripts/02_api_checks.py            # LIVLY_TEST_URL overrides the address

Local server only. No external service is contacted.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import copy
import json
import os
import statistics
import sys
import time

import httpx

ROOT = Path(__file__).resolve().parents[3]
BASE = os.environ.get("LIVLY_TEST_URL", "http://127.0.0.1:8765")
OUT = ROOT / "qa/final/results/02_api_checks.json"
R = {"base": BASE, "checks": [], "facts": {}}


def check(name, ok, detail=None):
    R["checks"].append({"name": name, "ok": bool(ok), "detail": detail})
    text = "" if detail is None else " :: " + json.dumps(detail, ensure_ascii=False, default=str)[:500]
    print(("PASS " if ok else "FAIL ") + name + text)


def client():
    return httpx.Client(base_url=BASE, timeout=30)


def result_body(view, result, analysis=None):
    return {"trade_result": {"trade_id": view["analysis"]["trade_id"], "result": result, "is_simulated": True,
                             "previous_suitability_score": view["analysis"]["suitability_score"]},
            "trade_analysis": analysis or view["analysis"], "trade_request": view["trade_request"]}


a = client()
health, meta = a.get("/api/health").json(), a.get("/api/meta").json()
check("health is exactly {'status':'ok','mode':'model'} (the CI container assertion)", health == {"status": "ok", "mode": "model"}, health)
check("meta names the released model: logistic_interaction 2.0.0 (v2)",
      (meta["model"]["name"], meta["model"]["version"], meta["model"]["release"]) == ("logistic_interaction", "2.0.0", "v2"),
      meta["model"])
presets = {p["id"]: p["trade_request"] for p in a.get("/api/presets").json()["presets"]}
check("six demo presets are served", len(presets) == 6, sorted(presets))

# ---------------------------------------------------------------- analysis of every preset
views, table = {}, {}
for pid, request in presets.items():
    response = a.post("/api/analyze", json=request)
    views[pid] = view = response.json()
    an, p = view["analysis"], view["personalization"]
    table[pid] = {"status": response.status_code, "score": an["suitability_score"], "assessment": an["assessment"],
                  "official": view["official"]["status"], "eligible": p["eligible"], "personas": len(an["agent_results"])}
R["facts"]["presets"] = table
check("every preset is analysed with eight persona distributions", all(r["status"] == 200 and r["personas"] == 8 for r in table.values()), table)
check("official-condition and required-rule presets: score 0, unfavorable, excluded from preference learning",
      all(table[i]["score"] == 0 and table[i]["assessment"] == "unfavorable" and not table[i]["eligible"]
          for i in ("official", "rule_conflict")))
# Run 1 expected the "unknown" preset to be eligible. It is not, by design: its official conditions are
# not confirmed, and the service only learns from proposals whose official checks passed on the inputs.
ELIGIBLE = ("similar", "wish_gap", "tree_rule")
check("preference feedback is offered exactly when the official checks passed and no required rule is broken",
      all(r["eligible"] == (r["official"] == "passed_on_inputs" and not views[i]["analysis"]["rule_conflicts"])
          for i, r in table.items()) and sorted(i for i, r in table.items() if r["eligible"]) == sorted(ELIGIBLE),
      {i: [r["official"], r["eligible"]] for i, r in table.items()})

# ---------------------------------------------------------------- input errors (F-09, F-21)
early = copy.deepcopy(presets["similar"])
early["engine_request"]["evaluated_at"] = "2026-11-01T12:00:00+09:00"
response = a.post("/api/analyze", json=early)
body = response.json()
check("F-09 an evaluation time before the data snapshot is a 422 that says what to fix (was a 502)",
      response.status_code == 422 and body["error"] == "contract" and "기준일" in body["detail"] and "evaluated_at" in body["detail"],
      {"status": response.status_code, "detail": body.get("detail")})
unknown_item = copy.deepcopy(presets["similar"])
unknown_item["engine_request"]["proposal"]["give"][0]["item_id"] = "no/such-item"
codes = {"unknown item": a.post("/api/analyze", json=unknown_item).status_code,
         "empty object": a.post("/api/analyze", json={}).status_code,
         "text/plain": a.post("/api/analyze", content="hello", headers={"Content-Type": "text/plain"}).status_code,
         "bad decision": a.post("/api/preferences", json={"token": "x", "decision": "maybe"}).status_code,
         "oversized": a.post("/api/analyze", content=b"{" + b" " * 300_000 + b"}", headers={"Content-Type": "application/json"}).status_code}
R["facts"]["invalid_input_status"] = codes
check("invalid inputs are rejected with 4xx and never reach the model (422, body over 256 KB -> 413)",
      codes == {"unknown item": 422, "empty object": 422, "text/plain": 422, "bad decision": 422, "oversized": 413}, codes)

# ---------------------------------------------------------------- preference feedback (F-01 server side)
a = client()
first = a.post("/api/analyze", json=presets["similar"]).json()["personalization"]
accepted = a.post("/api/preferences", json={"token": first["token"], "decision": "accept"}).json()
check("accept feedback: observations 0 -> 1 and the eight weights change",
      first["observations"] == 0 and accepted["updated"] and accepted["observations"] == 1 and accepted["weights"] != first["weights"]
      and abs(sum(accepted["weights"].values()) - 1) < 1e-9,
      {"before": first["weights"], "after": accepted["weights"]})
again = a.post("/api/preferences", json={"token": first["token"], "decision": "reject"}).json()
check("the same proposal cannot be counted twice", not again["updated"] and again["observations"] == 1, again["message"])
second = a.post("/api/analyze", json=presets["wish_gap"]).json()["personalization"]
stale = a.post("/api/preferences", json={"token": first["token"], "decision": "accept"})
check("feedback on an older analysis is refused (stale token -> 422)", stale.status_code == 422, stale.json())
rejected = a.post("/api/preferences", json={"token": second["token"], "decision": "reject"}).json()
check("reject feedback on a second proposal: observations 2", rejected["updated"] and rejected["observations"] == 2)
blocked = a.post("/api/analyze", json=presets["official"]).json()["personalization"]
ignored = a.post("/api/preferences", json={"token": blocked["token"], "decision": "accept"}).json()
check("F-13 a blocked trade cannot train the preference state", not ignored["updated"] and ignored["observations"] == 2, ignored["message"])
reset = a.post("/api/preferences", json={"token": blocked["token"], "decision": "reset"}).json()
check("reset returns to zero observations and uniform weights",
      reset["observations"] == 0 and all(abs(w - 0.125) < 1e-12 for w in reset["weights"].values()))

# Which persona gains most from one answer depends on the trade (it was always P1 / P2 under v1).
# Run 1 asserted that the persona gaining MOST differs between presets for both answers, and included the
# ineligible "unknown" preset (whose weights never move). Measured fact on the three eligible presets:
# one accept raises P1 most on all three, one reject raises P8 / P3 / P3. What must hold for a
# feature-dependent update is that the ORDER of the eight weights depends on the proposal; under v1 the
# order after an accept was identical on every proposal. The 265-proposal distribution is in script 03.
gain, order = {"accept": {}, "reject": {}}, {"accept": {}, "reject": {}}
for decision in gain:
    for pid in ELIGIBLE:
        c = client()
        p = c.post("/api/analyze", json=presets[pid]).json()["personalization"]
        w = c.post("/api/preferences", json={"token": p["token"], "decision": decision}).json()["weights"]
        gain[decision][pid] = max(w, key=w.get)
        order[decision][pid] = sorted(w, key=w.get, reverse=True)
        c.close()
R["facts"]["persona_gaining_most_from_one_answer"] = gain
R["facts"]["weight_order_after_one_answer"] = order
check("one answer reorders the eight weights differently on different proposals (feature-dependent update)",
      len({tuple(v) for v in order["accept"].values()}) > 1 and len({tuple(v) for v in order["reject"].values()}) > 1,
      {"gains_most": gain, "accept_orders": order["accept"]})

# ---------------------------------------------------------------- session separation (F-17, F-19)
a, b = client(), client()
pa = a.post("/api/analyze", json=presets["similar"]).json()["personalization"]
a.post("/api/preferences", json={"token": pa["token"], "decision": "accept"})
pb = b.post("/api/analyze", json=presets["similar"]).json()["personalization"]
check("another browser session starts with zero observations and uniform weights",
      pb["observations"] == 0 and all(abs(w - 0.125) < 1e-12 for w in pb["weights"].values()))
check("another browser session cannot use this session's token", b.post("/api/preferences", json={"token": pa["token"], "decision": "accept"}).status_code == 422)
shared = copy.deepcopy(presets["similar"])
shared["trade_id"] = "shared-trade-id"
va, vb = a.post("/api/analyze", json=shared).json(), b.post("/api/analyze", json=shared).json()
ha = [a.post("/api/results", json=result_body(va, r)).json()["history"] for r in ("accepted", "completed")][-1]
hb = b.post("/api/results", json=result_body(vb, "rejected")).json()["history"]
check("F-19 result history is per browser session even when two sessions use the same trade ID",
      [e["trade_result"]["result"] for e in ha] == ["accepted", "completed"] and [e["trade_result"]["result"] for e in hb] == ["rejected"],
      {"a": len(ha), "b": len(hb)})
forged = copy.deepcopy(va["analysis"])
forged.update(assessment="unfavorable")
honest = a.post("/api/results", json=result_body(va, "completed")).json()
tampered = a.post("/api/results", json=result_body(va, "completed", forged)).json()
check("F-19 the reaction is computed from the server's own analysis, not from a tampered client copy",
      tampered["receipt"]["analysis_source"] == "server_session" and tampered["character"]["lines"] == honest["character"]["lines"],
      tampered["receipt"])
started = time.perf_counter()
for _ in range(300):
    with client() as anonymous:
        anonymous.post("/api/analyze", json=presets["similar"])
flood_seconds = time.perf_counter() - started
kept = a.post("/api/analyze", json=presets["similar"]).json()["personalization"]
check("F-17 300 cookie-less analyses (more than the 256-session table) do not erase a session that holds feedback",
      kept["observations"] == 1, {"observations": kept["observations"], "flood_seconds": round(flood_seconds, 2)})

# ---------------------------------------------------------------- result reactions (F-03, F-08, F-13)
c = client()
lines = {}
for pid in ("wish_gap", "official"):
    view = c.post("/api/analyze", json=presets[pid]).json()
    for result in ("completed", "rejected", "pending"):
        out = c.post("/api/results", json=result_body(view, result)).json()
        lines[f"{pid}:{view['analysis']['assessment']}:{result}"] = {"lines": out["character"]["lines"], "play": out["character"].get("play"),
                                                                  "note": out["receipt"]["personalization_note"]}
R["facts"]["result_reactions"] = lines
fav_done, fav_rej = lines["wish_gap:favorable:completed"], lines["wish_gap:favorable:rejected"]
blk_done, blk_rej = lines["official:unfavorable:completed"], lines["official:unfavorable:rejected"]
check("F-03 the reaction depends on the earlier assessment and the outcome (four distinct reactions; surprises are marked)",
      len({json.dumps(x["lines"], ensure_ascii=False) for x in (fav_done, fav_rej, blk_done, blk_rej)}) == 4
      and fav_rej["play"] == "surprise" and blk_done["play"] == "surprise", {k: v["lines"][-1] for k, v in lines.items()})
check("F-13 a completed trade that contradicted a confirmed condition is called out",
      any("필수 조건" in line for line in blk_done["lines"]), blk_done["lines"])
check("F-08 the receipt no longer says the personalisation module is missing; it says outcomes are only recorded",
      "별도의 본인 선호 입력" in fav_done["note"] and "연결되지 않아" not in fav_done["note"], fav_done["note"])

# ---------------------------------------------------------------- headers
page, api, frame, script = a.get("/"), a.get("/api/meta"), a.get("/mascot/assets/frames/neutral.png"), a.get("/app.js")
headers = {"page_csp": page.headers.get("content-security-policy"), "page_cache": page.headers.get("cache-control"),
           "script_cache": script.headers.get("cache-control"), "api_cache": api.headers.get("cache-control"),
           "frame_cache": frame.headers.get("cache-control"), "nosniff": api.headers.get("x-content-type-options"),
           "frame_options": page.headers.get("x-frame-options"), "referrer": page.headers.get("referrer-policy")}
R["facts"]["headers"] = headers
check("security headers and cache policy are present",
      "script-src 'self'" in (headers["page_csp"] or "") and headers["nosniff"] == "nosniff" and headers["frame_options"] == "DENY"
      and headers["api_cache"] == "no-store" and headers["script_cache"] == "no-cache" and headers["frame_cache"] == "public, max-age=86400",
      headers)
cookie = a.post("/api/analyze", json=presets["similar"]).headers.get("set-cookie", "")
check("the session cookie is HttpOnly and SameSite=strict", "httponly" in cookie.lower() and "samesite=strict" in cookie.lower(),
      cookie.split(";", 1)[-1].strip())

# ---------------------------------------------------------------- latency and concurrency
c = client()
for _ in range(20):
    c.post("/api/analyze", json=presets["similar"])
samples = []
for _ in range(200):
    started = time.perf_counter()
    c.post("/api/analyze", json=presets["similar"])
    samples.append((time.perf_counter() - started) * 1000)
samples.sort()
latency = {"n": 200, "median_ms": round(statistics.median(samples), 3), "p95_ms": round(samples[189], 3), "max_ms": round(samples[-1], 3)}
R["facts"]["analyze_http_latency_v2"] = latency
check("analysis latency over HTTP stays interactive with v2 (median < 30 ms, P95 < 60 ms; v1 measured 6.27 / 6.93 ms)",
      latency["median_ms"] < 30 and latency["p95_ms"] < 60, latency)


def burst(_):
    with client() as each:
        return [each.post("/api/analyze", json=presets["wish_gap"]).status_code for _ in range(25)]


started = time.perf_counter()
with ThreadPoolExecutor(8) as pool:
    codes = [code for chunk in pool.map(burst, range(8)) for code in chunk]
elapsed = time.perf_counter() - started
R["facts"]["concurrency"] = {"requests": len(codes), "non_200": sum(code != 200 for code in codes),
                             "seconds": round(elapsed, 2), "requests_per_second": round(len(codes) / elapsed, 1)}
check("200 concurrent analyses from 8 clients all succeed", all(code == 200 for code in codes), R["facts"]["concurrency"])

failed = [x["name"] for x in R["checks"] if not x["ok"]]
R["summary"] = {"checks": len(R["checks"]), "failed": failed}
OUT.write_text(json.dumps(R, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print(f"\n{len(R['checks']) - len(failed)} passed, {len(failed)} failed -> {OUT.relative_to(ROOT)}")
sys.exit(1 if failed else 0)
