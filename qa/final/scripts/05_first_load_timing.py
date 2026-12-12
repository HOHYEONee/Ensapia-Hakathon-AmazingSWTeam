"""First-load timing on a slow link (F-15): does the order of the first requests matter?

    python qa/final/scripts/05_first_load_timing.py

Compares the page as it is on disk with a variant in which only the first lines of boot() differ
(API calls issued before / after the character is created). The variant is produced in memory by a
text substitution and served through request interception; no file is changed. Three cold loads
each, alternating, at 1.6 Mbit/s down with 150 ms latency.
"""
from pathlib import Path
import json
import os
import statistics
import sys
import time

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[3]
BASE = os.environ.get("LIVLY_TEST_URL", "http://127.0.0.1:8765")
OUT = ROOT / "qa/final/results/05_first_load_timing.json"
source = (ROOT / "frontend/app.js").read_text(encoding="utf-8")
API_FIRST = ("  const loading = Promise.all([api('api/meta'), api('api/items'), api('api/presets')]);")
CREATE = "  try { S.pet = Mascot.create($('#stage'), {assets:'mascot/assets/'}); }"
AWAIT_NEW = "    const [meta, items, presets] = await loading;"
AWAIT_OLD = "    const [meta, items, presets] = await Promise.all([api('api/meta'), api('api/items'), api('api/presets')]);"
api_first_on_disk = API_FIRST in source
if api_first_on_disk:
    assert AWAIT_NEW in source
    other = source.replace(AWAIT_NEW, AWAIT_OLD)
    start = other.index(API_FIRST)
    end = other.index(CREATE)
    other = other[:start] + other[end:]                      # drop the early request lines
else:
    assert AWAIT_OLD in source and CREATE in source
    other = source.replace(CREATE, API_FIRST + "\n  loading.catch(() => {});\n" + CREATE, 1).replace(AWAIT_OLD, AWAIT_NEW)
VARIANTS = {"api_calls_first": source if api_first_on_disk else other,
            "character_first": other if api_first_on_disk else source}


def cold_load(browser, script):
    context = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="ko-KR")
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    session = context.new_cdp_session(page)
    session.send("Network.enable")
    session.send("Network.emulateNetworkConditions", {"offline": False, "latency": 150,
                                                      "downloadThroughput": 200_000, "uploadThroughput": 93_750})
    page.route("**/app.js", lambda route: route.fulfill(status=200, content_type="text/javascript", body=script))
    started = time.perf_counter()
    page.goto(BASE, wait_until="commit")
    expect(page.locator("#presets .preset")).to_have_count(6, timeout=120000)
    usable = time.perf_counter() - started
    page.locator('[data-preset="similar"]').click()
    expect(page.locator("#sec-preference")).to_be_visible(timeout=120000)
    first = time.perf_counter() - started
    context.close()
    return {"presets_usable_s": round(usable, 2), "first_analysis_shown_s": round(first, 2), "page_errors": errors}


with sync_playwright() as p:
    launch = {"headless": True}
    if os.environ.get("CHROMIUM_PATH"):
        launch["executable_path"] = os.environ["CHROMIUM_PATH"]
    else:
        launch["channel"] = "msedge"
    browser = p.chromium.launch(**launch)
    runs = {name: [] for name in VARIANTS}
    for _ in range(3):
        for name, script in VARIANTS.items():
            runs[name].append(cold_load(browser, script))
            print(name, runs[name][-1], flush=True)
    browser.close()

summary = {name: {"presets_usable_s": [r["presets_usable_s"] for r in rows],
                  "median_presets_usable_s": statistics.median(r["presets_usable_s"] for r in rows),
                  "median_first_analysis_shown_s": statistics.median(r["first_analysis_shown_s"] for r in rows),
                  "page_errors": sum(len(r["page_errors"]) for r in rows)} for name, rows in runs.items()}
gain = summary["character_first"]["median_presets_usable_s"] - summary["api_calls_first"]["median_presets_usable_s"]
result = {"profile": "1.6 Mbit/s down, 750 kbit/s up, 150 ms latency, cold cache, 3 alternating loads each",
          "on_disk": "api_calls_first" if api_first_on_disk else "character_first", "variants": summary,
          "median_gain_of_api_first_s": round(gain, 2),
          "conclusion": ("API-first is faster by more than 0.3 s" if gain > 0.3 else
                         "character-first is faster by more than 0.3 s" if gain < -0.3 else
                         "no difference beyond 0.3 s: the request order does not matter at this link speed")}
OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=1))
sys.exit(0)
