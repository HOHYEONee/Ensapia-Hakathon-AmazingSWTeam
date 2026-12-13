"""Screenshots of the game-native trade experience (general mode, technical demo mode).

Run against a release server (real v2 model), from the repository root:

    python -m uvicorn backend.release:app --port 8765 --workers 1
    python qa/ux-redesign/capture.py                    # bundled Chromium
    LIVLY_BROWSER_CHANNEL=msedge python qa/ux-redesign/capture.py

The earlier screens are kept in qa/final/screenshots (v1.0-pre-ux-redesign).
"""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = os.environ.get("LIVLY_TEST_URL", "http://127.0.0.1:8765").rstrip("/")
OUT = Path(__file__).parent / "screenshots"
OUT.mkdir(exist_ok=True)
VIEWS = (("desktop", {"viewport": {"width": 1280, "height": 800}}),
         ("mobile", {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2,
                     "is_mobile": True, "has_touch": True}))


def tap(page, side, item):
    tab = page.locator(f"#tab-{side}")
    if tab.is_visible():
        tab.click()
    page.locator(f'#tiles-{side} [data-item="{item}"]').click()


def shot(page, name, **kwargs):
    page.wait_for_timeout(700)          # let the mascot clip and the bubble settle
    page.screenshot(path=str(OUT / f"{name}.png"), **kwargs)
    print("saved", name)


def run(browser, view, options):
    context = browser.new_context(locale="ko-KR", **options)
    errors = []
    page = context.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(URL + "/", wait_until="networkidle")
    page.wait_for_selector("[data-partner]")
    shot(page, f"{view}_01_friends")
    page.click('[data-partner="demo-u01"]')
    page.wait_for_selector("#tiles-mine .tile")
    shot(page, f"{view}_02_partner_profile_loaded")
    tap(page, "mine", "island_tree/00304")
    tap(page, "theirs", "island_tree/00229")
    page.wait_for_selector("#send:not([disabled])")
    shot(page, f"{view}_03_advice")
    page.click("#send")
    page.wait_for_selector("[data-answer]")
    shot(page, f"{view}_04_preference_question")
    page.click('[data-answer="like"]')
    page.click('[data-result="completed"]')
    page.wait_for_selector("#after:not([hidden])")
    shot(page, f"{view}_05_result_reaction")
    page.click("#again")
    tap(page, "mine", "hom_makeup_eye/00679")
    tap(page, "theirs", "island_tree/00316")
    page.wait_for_selector("#buddy[data-tone=care]")
    page.keyboard.press("Home")
    shot(page, f"{view}_06_required_myrule_conflict")
    # an official condition that blocks the request (the partner is below Hom level 10)
    page.click("#back")
    page.click('[data-partner="demo-u08"]')
    page.wait_for_selector("#tiles-mine .tile")
    tap(page, "mine", "livly_all/00416")
    tap(page, "theirs", "island_rug/00039")
    page.wait_for_selector("#buddy[data-tone=stop]")
    page.keyboard.press("Home")
    shot(page, f"{view}_07_official_condition")

    tech = context.new_page()
    tech.on("pageerror", lambda e: errors.append("tech: " + str(e)))
    tech.on("console", lambda m: errors.append("tech: " + m.text) if m.type == "error" else None)
    tech.goto(URL + "/tech", wait_until="networkidle")
    tech.wait_for_selector("#detail:not([hidden])")
    tech.click('[data-scenario="exception_not_met"]')       # a my-rule with an exception clause
    tech.wait_for_timeout(900)
    tech.keyboard.press("Home")
    shot(tech, f"{view}_08_tech_overview")
    for number, section in (("09", "voice"), ("10", "myrule"), ("11", "personal"), ("12", "model"), ("13", "bayes")):
        tech.locator(f"#sec-{section}").screenshot(path=str(OUT / f"{view}_{number}_tech_{section}.png"))
        print("saved", f"{view}_{number}_tech_{section}")
    if view == "desktop":
        shot(tech, f"{view}_14_tech_full_page", full_page=True)
    context.close()
    assert not errors, errors


with sync_playwright() as p:
    launch = {"headless": True}
    if os.environ.get("LIVLY_BROWSER_CHANNEL"):
        launch["channel"] = os.environ["LIVLY_BROWSER_CHANNEL"]
    browser = p.chromium.launch(**launch)
    for view, options in VIEWS:
        run(browser, view, options)
    browser.close()
print("done")
