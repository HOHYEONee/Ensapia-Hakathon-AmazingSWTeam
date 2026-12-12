"""Final real-browser verification (desktop + mobile) against a running release server.

    python -m uvicorn backend.release:app --host 127.0.0.1 --port 8765 --workers 1
    python qa/final/scripts/04_browser_e2e.py

Drives the installed Microsoft Edge through Playwright (set CHROMIUM_PATH to use another Chromium).
Every preference check here watches the actual POST /api/preferences made by the page and then reads
the count and the weights from the DOM. Nothing is replaced by a direct API call.
"""
from pathlib import Path
import json
import os
import subprocess
import sys
import time

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[3]
BASE = os.environ.get("LIVLY_TEST_URL", "http://127.0.0.1:8765")
SHOTS = ROOT / "qa/final/screenshots"
OUT = ROOT / "qa/final/results/04_browser_e2e.json"
R = {"base": BASE, "checks": [], "facts": {}, "screenshots": []}
FIXED_CLOCK = """(() => { const fixed = new Date('2026-11-01T12:00:00+09:00').getTime(); const Real = Date;
  class Fake extends Real { constructor(...a) { if (a.length) super(...a); else super(fixed); } static now() { return fixed; } }
  window.Date = Fake; })();"""


def check(name, ok, detail=None):
    R["checks"].append({"name": name, "ok": bool(ok), "detail": detail})
    text = "" if detail is None else " :: " + json.dumps(detail, ensure_ascii=False, default=str)[:520]
    print(("PASS " if ok else "FAIL ") + name + text, flush=True)


def shot(target, name, **kw):
    path = SHOTS / name
    target.screenshot(path=str(path), **kw)
    R["screenshots"].append(name)


def open_page(browser, *, mobile=False, init=None):
    options = ({"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}
               if mobile else {"viewport": {"width": 1440, "height": 1000}})
    context = browser.new_context(locale="ko-KR", **options)
    if init:
        context.add_init_script(init)
    page = context.new_page()
    log = {"console_errors": [], "page_errors": [], "failed_requests": [], "bad_responses": [], "api": []}
    page.on("console", lambda m: log["console_errors"].append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: log["page_errors"].append(str(e)))
    page.on("requestfailed", lambda r: log["failed_requests"].append([r.url.replace(BASE, ""), r.failure]))
    page.on("response", lambda r: log["bad_responses"].append([r.status, r.url.replace(BASE, "")]) if r.status >= 400 else None)
    page.on("request", lambda r: log["api"].append([r.method, r.url.replace(BASE, "")]) if "/api/" in r.url else None)
    return context, page, log


def boot(page):
    page.goto(BASE, wait_until="networkidle")
    expect(page.locator("#mode-badge")).to_have_text("ML 모델 연결됨")
    expect(page.locator("#presets .preset")).to_have_count(6)


def done(page):
    expect(page.locator("#analyze")).to_be_enabled(timeout=15000)


def preset(page, name, *, tap=False):
    target = page.locator(f'[data-preset="{name}"]')
    target.tap() if tap else target.click()
    done(page)
    expect(page.locator("#sec-preference")).to_be_visible()


def count(page):
    return page.locator("#sec-preference .count").inner_text()


def weights(page):
    return page.locator("#sec-preference .pref-row span:last-child").all_inner_texts()


def press(page, selector, path, *, tap=False):
    """Click and return the request body and response body of the API call the page makes."""
    with page.expect_response(lambda r: r.url.endswith(path) and r.request.method == "POST", timeout=15000) as info:
        target = page.locator(selector)
        target.tap() if tap else target.click()
    response = info.value
    return response.request.post_data_json, response.status, response.json()


def calls(log, path):
    return sum(1 for method, url in log["api"] if method == "POST" and url.endswith(path))


def clean(log):
    return not (log["console_errors"] or log["page_errors"] or log["failed_requests"] or log["bad_responses"])


def analysed(page):
    """The TradeRequest the result cards were built from, as shown in the developer section."""
    return json.loads(page.locator("#sec-dev pre.json").first.text_content())


def form_items(page):
    return sorted(set(page.locator("#form [data-inv][data-id]").evaluate_all("els => els.map(e => e.dataset.id)")))


with sync_playwright() as p:
    launch = {"headless": True}
    if os.environ.get("CHROMIUM_PATH"):
        launch["executable_path"] = os.environ["CHROMIUM_PATH"]
    else:
        launch["channel"] = "msedge"
    browser = p.chromium.launch(**launch)
    R["facts"]["browser"] = browser.version

    # ================================================================ desktop: main flow
    context, page, log = open_page(browser)
    boot(page)
    shot(page, "01_desktop_boot.png")
    check("D1 desktop: the page boots with the real model, six presets, and no console or page error",
          clean(log), {k: v for k, v in log.items() if k != "api" and v})

    preset(page, "similar")
    before_count, before_weights = count(page), weights(page)
    shot(page.locator("#sec-preference"), "02_desktop_preference_before.png")
    sent, status, body = press(page, '[data-pref="accept"]', "/api/preferences")
    expect(page.locator("#sec-preference .count")).to_have_text("1건")
    after_weights = weights(page)
    shot(page.locator("#sec-preference"), "03_desktop_preference_after_accept.png")
    R["facts"]["F01_accept"] = {"request": {"decision": sent["decision"], "token_sent": bool(sent.get("token"))},
                                "status": status, "response": {k: body[k] for k in ("updated", "observations", "message")},
                                "count": [before_count, count(page)], "weights_before": before_weights, "weights_after": after_weights}
    check("D2 F-01: clicking '나라면 이 구성을 선택해요' sends POST /api/preferences (accept), the server answers updated=true, "
          "and the panel goes 0건 -> 1건 with changed weights",
          before_count == "0건" and sent["decision"] == "accept" and status == 200 and body["updated"] and body["observations"] == 1
          and count(page) == "1건" and set(before_weights) == {"12.5%"} and after_weights != before_weights,
          R["facts"]["F01_accept"])
    check("D2b the weights shown in the panel are the ones the server returned",
          after_weights == [f"{100 * w:.1f}%" for w in body["weights"].values()], after_weights)
    sent, status, body = press(page, '[data-pref="accept"]', "/api/preferences")
    check("D3 a second click on the same proposal is sent but not counted twice (still 1건, explained in the panel)",
          not body["updated"] and count(page) == "1건" and "이미 기록" in page.locator("#pref-message").inner_text(),
          page.locator("#pref-message").inner_text())
    panel = page.locator("#sec-preference").inner_text()
    others = page.locator("#sec-perspectives").inner_text()
    check("D4 the own-preference view is labelled as separate from the counterparty analysis and from real acceptance",
          "내 성향을 반영한 참고 관점" in panel and "상대의 판단과 별개" in panel and "실제 수락 가능성을 뜻하지 않아요" in panel
          and "정확히 식별하거나" in panel and "실제 이용자의 응답이나 성사 가능성이 아닙니다" in others)

    preset(page, "wish_gap")
    sent, status, body = press(page, '[data-pref="reject"]', "/api/preferences")
    expect(page.locator("#sec-preference .count")).to_have_text("2건")
    check("D5 reject on a second proposal: POST decision=reject, 2건", sent["decision"] == "reject" and body["observations"] == 2)
    shot(page, "04_desktop_result_wish_gap.png", full_page=True)

    # ---- reactions: earlier assessment x outcome
    reactions = {}
    for outcome in ("completed", "rejected"):
        _, _, body = press(page, f'[data-outcome="{outcome}"]', "/api/results")
        reactions[f"favorable:{outcome}"] = page.locator("#bubble-lines").inner_text()
    history = page.locator("#outcome-log li").count()
    note = page.locator("#outcome-log").inner_text()
    preset(page, "official")
    panel = page.locator("#sec-preference").inner_text()
    disabled = [page.locator(f'[data-pref="{k}"]').is_disabled() for k in ("accept", "reject", "reset")]
    before_calls = calls(log, "/api/preferences")
    page.locator('[data-pref="accept"]').click(force=True)
    page.wait_for_timeout(500)
    shot(page.locator("#sec-preference"), "05_desktop_blocked_preference.png")
    check("D6 F-13 blocked trade: accept/reject are disabled, reset stays usable, the panel says the proposal is excluded "
          "and shows no 'my view' verdict; a forced click sends nothing",
          disabled == [True, True, False] and "성향 학습 대상에서 제외" in panel and "내 성향을 반영한 참고 관점" not in panel
          and calls(log, "/api/preferences") == before_calls and count(page) == "2건", {"disabled": disabled})
    for outcome in ("completed", "rejected"):
        press(page, f'[data-outcome="{outcome}"]', "/api/results")
        reactions[f"blocked:{outcome}"] = page.locator("#bubble-lines").inner_text()
    shot(page, "06_desktop_blocked_completed_reaction.png")
    R["facts"]["F03_reactions"] = reactions
    check("D7 F-03: the character reacts differently for (favorable, blocked) x (completed, rejected)",
          len(set(reactions.values())) == 4 and "다른 결과" in reactions["favorable:rejected"]
          and "필수 조건과 다른 기록" in reactions["blocked:completed"], reactions)
    check("D8 F-08: the outcome log says outcomes are only recorded and learning is a separate explicit input; two entries listed",
          "성향 학습은 별도의 본인 선호 입력" in note and "연결되지 않아" not in note and history == 2, note[-80:])
    preset(page, "rule_conflict")
    panel = page.locator("#sec-preference").inner_text()
    check("D9 required-rule conflict: also excluded from preference learning, with the same wording",
          page.locator('[data-pref="accept"]').is_disabled() and "성향 학습 대상에서 제외" in panel)
    sent, _, body = press(page, '[data-pref="reset"]', "/api/preferences")
    check("D10 reset: POST decision=reset, back to 0건 and eight uniform weights",
          sent["decision"] == "reset" and body["observations"] == 0 and count(page) == "0건" and set(weights(page)) == {"12.5%"})

    # ---- F-07: real, back-to-back mouse clicks on two and three presets
    # Runs 1 and 2 of this script clicked at coordinates that were not on the intended presets: the page
    # was still scrolling, and on the desktop three of the six presets sat behind the strip's horizontal
    # scroll (that layout was then changed so all six are visible at >= 980 px). Run 1 also expected a
    # "demo-" trade ID although the form always sends its own "web-" ID. These were harness mistakes:
    # the points are now taken after scrolling has settled, each point is confirmed to be on the
    # intended preset before clicking, and the analysed proposal is compared with the preset's items.
    served = {q["id"]: sorted({l["item_id"] for side in ("give", "receive")
                               for l in q["trade_request"]["engine_request"]["proposal"][side]})
              for q in page.request.get(BASE + "/api/presets").json()["presets"]}

    def settle():
        page.wait_for_timeout(900)
        page.evaluate("() => { document.querySelector('#presets').scrollLeft = 0; "
                      "document.querySelector('#preset-card').scrollIntoView({block: 'center', behavior: 'instant'}); }")
        page.wait_for_timeout(250)

    def centre(name):
        box = page.locator(f'[data-preset="{name}"]').bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        hit = page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.closest('[data-preset]')?.dataset.preset || null", [x, y])
        return x, y, hit

    rapid = []
    for sequence in (("similar", "wish_gap"), ("tree_rule", "unknown", "similar"), ("wish_gap", "similar", "wish_gap")):
        settle()
        points = [centre(n) for n in sequence]
        started = time.perf_counter()
        for x, y, _ in points:
            page.mouse.click(x, y)
        clicking_ms = round((time.perf_counter() - started) * 1000)
        done(page)
        page.wait_for_timeout(300)
        proposal = analysed(page)["engine_request"]["proposal"]
        result_items = sorted({l["item_id"] for side in ("give", "receive") for l in proposal[side]})
        pressed = page.locator('.preset[aria-pressed="true"]').evaluate_all("els => els.map(e => e.dataset.id)")
        rapid.append({"clicked": list(sequence), "points_were_on": [hit for _, _, hit in points], "clicks_within_ms": clicking_ms,
                      "pressed": pressed, "result_is_first_preset": result_items == served[sequence[0]],
                      "form_matches_result": form_items(page) == result_items})
    R["facts"]["F07_rapid_clicks"] = rapid
    check("D11 F-07: after rapid real mouse clicks on several presets, the highlighted preset, the form and the analysed "
          "proposal all belong to the FIRST click",
          all(r["points_were_on"] == r["clicked"] and r["pressed"] == [r["clicked"][0]] and r["result_is_first_preset"]
              and r["form_matches_result"] for r in rapid), rapid)

    # ---- stale results cannot be used for feedback
    preset(page, "similar")
    page.locator('#form [data-q="1"]').first.click()
    expect(page.locator("#stale-note")).to_be_visible()
    before_pref, before_res, before_count = calls(log, "/api/preferences"), calls(log, "/api/results"), count(page)
    page.locator('[data-pref="accept"]').click()
    page.locator('[data-outcome="completed"]').click()
    page.wait_for_timeout(700)
    message, bubble = page.locator("#pref-message").inner_text(), page.locator("#bubble-lines").inner_text()
    shot(page, "07_desktop_stale_result_guard.png", full_page=True)
    check("D12 after the form is edited, the old result is marked as stale and neither a preference nor an outcome is sent",
          calls(log, "/api/preferences") == before_pref and calls(log, "/api/results") == before_res and count(page) == before_count
          and "다시 살펴본 뒤" in message and "다시 살펴본 뒤" in bubble, {"panel": message, "bubble": bubble})
    # Run 1 re-analysed with the raised quantity; that exceeds the held quantity, so the proposal was
    # (correctly) blocked and its buttons disabled. The quantity is put back before re-analysing.
    page.locator('#form [data-q="-1"]').first.click()
    page.locator("#analyze").click()
    done(page)
    expect(page.locator("#stale-note")).to_have_count(0)
    _, _, body = press(page, '[data-pref="accept"]', "/api/preferences")
    check("D13 re-analysing clears the stale mark and feedback works again",
          body["updated"] and count(page) == "1건", body["message"])
    check("D14 desktop main flow finished with no console error, page error, failed request or 4xx/5xx response",
          clean(log), {k: v for k, v in log.items() if k != "api" and v})
    R["facts"]["desktop_api_calls"] = {path: calls(log, path) for path in ("/api/analyze", "/api/preferences", "/api/results")}

    # ---- demo presets and hand-edited (user-reported) proposals keep separate records
    # Run 2 expected the count above to survive into a preset; it must not: D13's feedback was given on a
    # hand-edited form, which the service files under "user reported", apart from the demo-preset record.
    reported_panel = page.locator("#sec-preference").inner_text()
    preset(page, "wish_gap")
    demo_panel, demo_count = page.locator("#sec-preference").inner_text(), count(page)
    check("D13b a preference given on a hand-edited proposal (1건, 'this session's own record') does not leak into the demo-preset record (0건)",
          "이 브라우저 세션의 본인 선호 기록" in reported_panel and "시연용 성향 기록" in demo_panel and demo_count == "0건",
          {"edited_form": "1건", "demo_preset": demo_count})
    press(page, '[data-pref="accept"]', "/api/preferences")
    expect(page.locator("#sec-preference .count")).to_have_text("1건")

    # ---- the same browser session keeps its state; another one starts empty
    page.reload(wait_until="networkidle")
    preset(page, "wish_gap")
    kept = count(page)
    other_context, other, other_log = open_page(browser)
    boot(other)
    preset(other, "wish_gap")
    check("D15 session separation: this browser still shows 1건 after a reload; a second browser context shows 0건 and uniform weights",
          kept == "1건" and count(other) == "0건" and set(weights(other)) == {"12.5%"} and clean(other_log),
          {"first": kept, "second": count(other)})
    press(other, '[data-outcome="rejected"]', "/api/results")
    check("D16 the second browser's outcome log lists only its own record", other.locator("#outcome-log li").count() == 1)
    other_context.close()
    context.close()

    # ================================================================ desktop: failures that must be explained
    context, page, log = open_page(browser)
    boot(page)
    preset(page, "similar")
    page.route("**/api/analyze", lambda route: route.abort())
    page.locator("#analyze").click()
    expect(page.locator("#form-error")).to_be_visible()
    error_text, bubble = page.locator("#form-error").inner_text(), page.locator("#bubble-lines").inner_text()
    shot(page, "08_desktop_network_error.png")
    check("D17 F-21 network failure: a Korean, actionable message (no raw 'Failed to fetch'), the old result is marked stale, no uncaught error",
          "서버에 연결하지 못했어요" in error_text and "Failed to fetch" not in error_text + bubble and "네트워크" in bubble
          and page.locator("#stale-note").is_visible() and not log["page_errors"], {"form": error_text, "bubble": bubble})
    page.unroute("**/api/analyze")
    page.locator("#analyze").click()
    done(page)
    check("D18 after the connection returns the same input is analysed and the error is gone",
          page.locator("#form-error").is_hidden() and page.locator("#stale-note").count() == 0)
    context.close()

    context, page, log = open_page(browser, init=FIXED_CLOCK)
    boot(page)
    page.locator('[data-preset="similar"]').click()
    done(page)
    expect(page.locator("#form-error")).to_be_visible()
    error_text = page.locator("#form-error").inner_text()
    shot(page, "09_desktop_clock_before_snapshot.png")
    check("D19 F-09 device clock before the data snapshot: the page shows a 422 explanation that names the dates (no 502, no uncaught error)",
          "기준일" in error_text and "날짜와 시간" in error_text and [s for s, _ in log["bad_responses"]] == [422] and not log["page_errors"],
          {"form": error_text, "responses": log["bad_responses"]})
    context.close()

    context, page, log = open_page(browser)
    page.route("**/api/meta", lambda route: route.abort())
    page.goto(BASE, wait_until="networkidle")
    expect(page.locator("[data-retry]")).to_be_visible()
    bubble = page.locator("#bubble-lines").inner_text()
    for selector in ("#free-mode", "#mode-badge", "#reset", '[data-pick="give"]'):
        if page.locator(selector).count():
            page.locator(selector).first.click(force=True)
    page.wait_for_timeout(300)
    shot(page, "10_desktop_boot_failure_retry.png")
    check("D20 first load failure: explained, the analyse button is disabled, a retry button is offered, and other buttons throw nothing",
          "서버에 연결하지 못했어요" in bubble and page.locator("#analyze").is_disabled() and not log["page_errors"],
          {"bubble": bubble, "page_errors": log["page_errors"]})
    page.unroute("**/api/meta")
    page.locator("[data-retry]").click()
    expect(page.locator("#mode-badge")).to_have_text("ML 모델 연결됨", timeout=15000)
    expect(page.locator("#presets .preset")).to_have_count(6)
    check("D21 the retry button reloads into a working page", True)
    context.close()

    # ================================================================ mobile
    context, page, log = open_page(browser, mobile=True)
    boot(page)
    shot(page, "11_mobile_boot.png")
    preset(page, "similar", tap=True)
    page.wait_for_timeout(400)
    shot(page, "12_mobile_after_analysis.png")
    page.locator("#sec-preference").scroll_into_view_if_needed()
    before_count, before_weights = count(page), weights(page)
    sent, status, body = press(page, '[data-pref="accept"]', "/api/preferences", tap=True)
    expect(page.locator("#sec-preference .count")).to_have_text("1건")
    page.locator("#sec-preference").scroll_into_view_if_needed()
    shot(page, "13_mobile_preference_after_accept.png")
    check("M1 mobile (390x844, touch): tapping the preference button sends POST /api/preferences and the panel goes 0건 -> 1건 with changed weights",
          before_count == "0건" and sent["decision"] == "accept" and body["updated"] and count(page) == "1건" and weights(page) != before_weights,
          {"weights_after": weights(page)})
    sent, _, body = press(page, '[data-pref="reset"]', "/api/preferences", tap=True)
    check("M2 mobile: reset works (0건, uniform weights)", body["observations"] == 0 and count(page) == "0건" and set(weights(page)) == {"12.5%"})
    layout = page.evaluate("""() => { const b = [...document.querySelectorAll('[data-pref],[data-outcome],#analyze')].map(e => e.getBoundingClientRect());
        return {scrollWidth: document.documentElement.scrollWidth, innerWidth, pageHeight: document.documentElement.scrollHeight,
                screens: +(document.documentElement.scrollHeight / innerHeight).toFixed(1),
                minButtonHeight: Math.round(Math.min(...b.map(r => r.height))), buttons: b.length,
                offscreenButtons: b.filter(r => r.left < 0 || r.right > innerWidth + 1).length}; }""")
    R["facts"]["mobile_layout"] = layout
    check("M3 mobile: no horizontal overflow and every action button is inside the viewport width",
          layout["scrollWidth"] <= layout["innerWidth"] + 1 and layout["offscreenButtons"] == 0, layout)
    preset(page, "official", tap=True)
    page.locator("#sec-preference").scroll_into_view_if_needed()
    shot(page, "14_mobile_blocked_preference.png")
    shot(page, "15_mobile_full_page.png", full_page=True)
    check("M4 mobile: blocked trade wording and disabled buttons match the desktop",
          page.locator('[data-pref="accept"]').is_disabled() and "성향 학습 대상에서 제외" in page.locator("#sec-preference").inner_text())
    check("M5 mobile flow finished with no console error, page error, failed request or 4xx/5xx response",
          clean(log), {k: v for k, v in log.items() if k != "api" and v})
    context.close()

    # ================================================================ first load (F-15)
    # Run 2 asserted that sending the three API calls before creating the character makes the page usable
    # sooner on a slow link. One sample each said 2.97 s (previous order) vs 3.47 s (new order): the claim
    # was not supported. qa/final/scripts/05_first_load_timing.py repeats the comparison; this script only
    # records the load times of the code as shipped.
    def cold_load(*, throttled, old=False):
        context, page, log = open_page(browser)
        session = context.new_cdp_session(page)
        session.send("Network.enable")
        total = {"bytes": 0, "requests": 0}
        session.on("Network.loadingFinished", lambda e: total.update(bytes=total["bytes"] + e["encodedDataLength"], requests=total["requests"] + 1))
        if throttled:   # 1.6 Mbit/s down, 750 kbit/s up, 150 ms latency
            session.send("Network.emulateNetworkConditions", {"offline": False, "latency": 150,
                                                              "downloadThroughput": 200_000, "uploadThroughput": 93_750})
        started = time.perf_counter()
        page.goto(BASE, wait_until="commit")
        expect(page.locator("#presets .preset")).to_have_count(6, timeout=120000)
        usable = time.perf_counter() - started
        page.locator('[data-preset="similar"]').click()
        expect(page.locator("#sec-preference")).to_be_visible(timeout=120000)
        first_result = time.perf_counter() - started
        page.wait_for_load_state("networkidle", timeout=180000)
        everything = time.perf_counter() - started
        result = {"presets_usable_s": round(usable, 2), "first_analysis_shown_s": round(first_result, 2),
                  "all_assets_loaded_s": round(everything, 2), "requests": total["requests"],
                  "transferred_mb": round(total["bytes"] / 1e6, 2), "clean": clean(log),
                  "failed_requests": log["failed_requests"],
                  "errors": {k: log[k][:3] for k in ("console_errors", "page_errors", "bad_responses") if log[k]}}
        context.close()
        return result

    loading = {"local": cold_load(throttled=False), "slow_link": cold_load(throttled=True)}
    R["facts"]["first_load"] = {"slow_link_profile": "1.6 Mbit/s down, 150 ms latency, cold cache", **loading}
    print(json.dumps(loading, ensure_ascii=False, indent=1))
    check("L1 on an ordinary connection the presets are usable within one second and the first analysis is on screen within three",
          loading["local"]["presets_usable_s"] < 1.0 and loading["local"]["first_analysis_shown_s"] < 3.0 and loading["local"]["clean"],
          loading["local"])
    # Run 3 required zero failed requests here and failed on one cancelled character frame. On a slow link
    # the animation moves to its next frame before the previous image has arrived, and the browser cancels
    # that download (net::ERR_ABORTED). That is the only kind of failed request accepted below; console
    # errors, page errors and HTTP errors must still be absent.
    slow = loading["slow_link"]
    only_cancelled_frames = all(url.startswith("/mascot/assets/frames/") and "ERR_ABORTED" in (why or "")
                                for url, why in slow["failed_requests"])
    check("L2 F-15 on a slow link (1.6 Mbit/s) the form is usable within 6 s and a first analysis within 12 s; no console, "
          "page or HTTP error; the only failed requests are character frames the animation itself cancelled",
          slow["presets_usable_s"] < 6.0 and slow["first_analysis_shown_s"] < 12.0 and not slow["errors"] and only_cancelled_frames,
          slow)
    browser.close()

failed = [c["name"] for c in R["checks"] if not c["ok"]]
R["summary"] = {"checks": len(R["checks"]), "failed": failed}
OUT.write_text(json.dumps(R, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print(f"\n{len(R['checks']) - len(failed)} passed, {len(failed)} failed -> {OUT.relative_to(ROOT)}")
sys.exit(1 if failed else 0)
