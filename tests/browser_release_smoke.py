"""Real browser regression; run against a release server on localhost."""
import os
from playwright.sync_api import sync_playwright, expect

url=os.environ.get("LIVLY_TEST_URL","http://127.0.0.1:8765")
with sync_playwright() as p:
    launch={"headless":True}
    if os.environ.get("CHROMIUM_PATH"):
        launch["executable_path"]=os.environ["CHROMIUM_PATH"]
    browser=p.chromium.launch(**launch)
    page=browser.new_page(viewport={"width":1440,"height":1000})
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.goto(url,wait_until="networkidle")
    expect(page.locator("#mode-badge")).to_have_text("ML 모델 연결됨")
    def preset(name):
        page.locator(f'[data-preset="{name}"]').click()
        expect(page.locator("#analyze")).to_be_enabled()
        expect(page.locator("#sec-preference")).to_be_visible()
    def count(n):
        expect(page.locator("#sec-preference .count")).to_have_text(f"{n}건")
    preset("similar")
    count(0)
    page.locator('[data-pref="accept"]').click()
    count(1)
    preset("wish_gap")
    page.locator('[data-pref="reject"]').click()
    count(2)
    page.locator('[data-outcome="completed"]').click()
    expect(page.locator("#outcome-log")).to_contain_text("성향 학습은 별도의 본인 선호 입력")
    preset("official")
    expect(page.locator('[data-pref="accept"]')).to_be_disabled()
    expect(page.locator("#sec-preference")).to_contain_text("성향 학습 대상에서 제외")
    page.locator('[data-outcome="completed"]').click()
    expect(page.locator("#bubble-lines")).to_contain_text("앞서 확인한 필수 조건과 다른 기록")
    page.locator('[data-pref="reset"]').click()
    count(0)
    # Programmatic rapid clicks reproduce the original event race.
    page.evaluate("""() => { document.querySelector('[data-preset="similar"]').click();
                              document.querySelector('[data-preset="wish_gap"]').click(); }""")
    expect(page.locator("#analyze")).to_be_enabled()
    expect(page.locator('[data-preset="similar"]')).to_have_attribute("aria-pressed","true")
    expect(page.locator('[data-preset="wish_gap"]')).to_have_attribute("aria-pressed","false")
    assert not errors,errors
    browser.close()
print("Release browser regression passed")
