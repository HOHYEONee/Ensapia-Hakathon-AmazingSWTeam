"""Screenshots of the representative trade: one SR for an R and two N (a 1:N bundle).

The same trade is shot in the general mode (short advice from the buddy, the preference
question) and in the technical demo mode (eight persona views, Bayesian personalization),
on a desktop and a phone viewport. Three more screens show the bundle the other way round
(three N for one SR) and how a required my-rule and an official condition are said plainly.

Run against a release server (real v2 model), from the repository root:

    python -m uvicorn backend.release:app --port 8765 --workers 1
    python qa/final-polish/capture.py                    # bundled Chromium
    LIVLY_BROWSER_CHANNEL=msedge python qa/final-polish/capture.py

Earlier rounds keep their own screens: qa/ux-redesign/screenshots (the 1:1 flow of the UX
redesign) and qa/final/screenshots (v1.0-pre-ux-redesign).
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
PARTNER = "demo-u03"                         # 하루치: "위시템만 받아요! … 레어도는 상관없어요"
TREE = "island_tree/00304"                   # SR, on the partner's wishlist
BUNDLE = ("hom_acc_head/00095",              # R
          "hom_hair_set/00243",              # N
          "island_deco_left_front/00066")    # N
HAIR = "hom_hair_set/00853"                  # N, on the partner's wishlist (sent twice)
BANNER = "island_ceiling_deco/00486"         # N, on the partner's wishlist
YOYO = "island_rumble/00044"                 # SR, on the player's wishlist
SKY = "island_background/00937"              # N, not on the partner's wishlist


def tap(page, side, item):
    tab = page.locator(f"#tab-{side}")
    if tab.is_visible():
        tab.click()
    page.locator(f'#tiles-{side} [data-item="{item}"]').click()


def one_more(page, item):
    page.locator(f'#tray-give [data-item="{item}"] button[aria-label$="하나 늘리기"]').click()


def show_trade(page):
    """Desktop: top of the page. Phone: the trays, which sit below the partner card."""
    if page.locator("#tab-mine").is_visible():
        page.locator("#tray").evaluate("el => el.scrollIntoView({block: 'start'})")
    else:
        page.keyboard.press("Home")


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
    page.click(f'[data-partner="{PARTNER}"]')
    page.wait_for_selector("#tiles-mine .tile")
    shot(page, f"{view}_02_partner_profile_loaded")

    # the representative trade: 밤나팔꽃 나무 (SR) for 해골 (R) + 히나 인형 머리카락 (N) + 도토리 나뭇가지 (N)
    tap(page, "mine", TREE)
    for item in BUNDLE:
        tap(page, "theirs", item)
    page.wait_for_selector("#tray-receive .tray-item >> nth=2")
    page.wait_for_selector("#send:not([disabled])")
    page.wait_for_selector("#buddy[data-tone=good]")
    show_trade(page)
    shot(page, f"{view}_03_bundle_advice")
    page.click("#more-chip")
    page.wait_for_selector("#bubble-more:not([hidden])")
    shot(page, f"{view}_04_bundle_more")
    page.click("#send")
    page.wait_for_selector("[data-answer]")
    shot(page, f"{view}_05_preference_question")
    page.click('[data-answer="like"]')
    page.wait_for_selector('[data-result="completed"]')
    shot(page, f"{view}_06_preference_answer")
    page.click('[data-result="completed"]')
    page.wait_for_selector("#after:not([hidden])")
    shot(page, f"{view}_07_result_reaction")

    # the same trade in the technical demo mode (same browser session, nothing re-run)
    tech = context.new_page()
    tech.on("pageerror", lambda e: errors.append("tech: " + str(e)))
    tech.on("console", lambda m: errors.append("tech: " + m.text) if m.type == "error" else None)
    tech.goto(URL + "/tech", wait_until="networkidle")
    tech.wait_for_selector("#detail:not([hidden])")
    tech.wait_for_selector("#model .seg")
    tech.keyboard.press("Home")
    shot(tech, f"{view}_11_tech_overview")
    # A section taller than the window is scrolled while it is captured, and the sticky
    # top bar would then cover part of it: let the bar scroll away for the section shots.
    tech.locator(".top").evaluate("el => { el.style.position = 'static'; }")
    for number, section in (("12", "voice"), ("13", "myrule"), ("14", "personal"), ("15", "model"), ("16", "bayes")):
        tech.locator(f"#sec-{section}").screenshot(path=str(OUT / f"{view}_{number}_tech_{section}.png"))
        print("saved", f"{view}_{number}_tech_{section}")
    if view == "desktop":
        shot(tech, f"{view}_17_tech_full_page", full_page=True)
    tech.close()

    # the bundle the other way round: 숏헤어 ×2 + 현수막 ×1 for 야미 요요타마 ×1, both sides' wish items
    page.click("#again")
    tap(page, "mine", HAIR)
    one_more(page, HAIR)
    tap(page, "mine", BANNER)
    tap(page, "theirs", YOYO)
    page.wait_for_selector("#send:not([disabled])")
    page.wait_for_selector("#buddy[data-tone=good]")
    show_trade(page)
    shot(page, f"{view}_08_other_direction")
    # … and with one item the partner did not ask for: the required my-rule is said plainly
    page.locator(f'#tray-give [data-item="{BANNER}"] .remove').click()
    tap(page, "mine", SKY)
    page.wait_for_selector("#buddy[data-tone=care]")
    page.keyboard.press("Home")
    shot(page, f"{view}_09_required_myrule_conflict")
    # an official condition that blocks the request (the partner is below Hom level 10)
    page.click("#back")
    page.click('[data-partner="demo-u08"]')
    page.wait_for_selector("#tiles-mine .tile")
    tap(page, "mine", "livly_all/00416")
    tap(page, "theirs", "island_rug/00039")
    page.wait_for_selector("#buddy[data-tone=stop]")
    page.keyboard.press("Home")
    shot(page, f"{view}_10_official_condition")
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
