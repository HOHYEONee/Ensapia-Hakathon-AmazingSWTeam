"""Real browser regression; run against a release server on localhost.

Covers the three pages: the earlier analysis dashboard (/classic), the game-native general
mode (/) on a desktop and a phone viewport, and the technical demo mode (/tech).
LIVLY_BROWSER_CHANNEL=msedge uses an installed Edge instead of the bundled Chromium.
"""
from datetime import date, datetime, timedelta, timezone
import os
from playwright.sync_api import sync_playwright, expect

url=os.environ.get("LIVLY_TEST_URL","http://127.0.0.1:8765").rstrip("/")
# Sale states are read on the day of the request and the model follows them. While the
# representative tree's gacha is on sale (until 2027-01-29, KST) the eight views split over the
# bundle; afterwards they agree, and the buddy names the same two differences and no more.
# LIVLY_TEST_DAY (YYYY-MM-DD) is the server's day when it does not run on today's date.
DAY=date.fromisoformat(os.environ["LIVLY_TEST_DAY"]) if os.environ.get("LIVLY_TEST_DAY") else datetime.now(timezone(timedelta(hours=9))).date()
VIEWS_SPLIT=DAY<=date(2027,1,29)
BUNDLE_MEANING=("레어도는 보내는 쪽이 높지만, 받는 쪽엔 판매가 끝난 한정 아이템도 있어서 생각이 갈릴 수 있겠어요." if VIEWS_SPLIT
                else "레어도는 보내는 쪽이 높지만, 받는 쪽엔 판매가 끝난 한정 아이템도 있어요.")
# Words that belong to the technical mode only. The general screen must never show them.
HIDDEN=("적합도","가중치","페르소나","확률","점수","%")


def tap(page,side,item):
    tab=page.locator(f"#tab-{side}")
    if tab.is_visible():          # phones show one bag at a time
        tab.click()
    page.locator(f'#tiles-{side} [data-item="{item}"]').click()


def general_and_tech(browser,errors,name,options):
    context=browser.new_context(locale="ko-KR",**options)
    game=context.new_page()
    game.on("pageerror",lambda e:errors.append(f"{name} /: {e}"))
    game.on("console",lambda m:errors.append(f"{name} /: {m.text}") if m.type=="error" else None)
    game.goto(url+"/",wait_until="networkidle")
    expect(game.locator("#demo-pill")).to_contain_text("합성 프로필")
    expect(game.locator("[data-partner]")).to_have_count(9)
    # The representative trade is a bundle: one SR for an R and two N. The buddy reacts to the
    # wishlist match in a few words and adds what the analysis means, in one sentence; which item
    # is behind it waits for "조금 더 알려 줘".
    game.locator('[data-partner="demo-u03"]').click()
    expect(game.locator("#myrule")).to_contain_text("위시템만 받아요")
    tap(game,"mine","island_tree/00304")
    for item in ("hom_acc_head/00095","hom_hair_set/00243","island_deco_left_front/00066"):
        tap(game,"theirs",item)
    expect(game.locator("#send")).to_be_enabled()
    expect(game.locator("#tray-give .tray-item")).to_have_count(1)
    expect(game.locator("#tray-receive .tray-item")).to_have_count(3)
    expect(game.locator("#buddy")).to_have_attribute("data-tone","calm")      # a point to think over: not a cheer
    expect(game.locator("#bubble-lines")).to_contain_text("하루치님이 찾던 나무")
    expect(game.locator("#bubble-lines")).to_contain_text(BUNDLE_MEANING)
    assert game.locator("#bubble-lines p").count()==2
    bundle=game.locator("#bubble-lines p").first.inner_text()
    bundle_meaning=game.locator("#bubble-lines p").nth(1).inner_text()
    game.locator("#more-chip").click()
    expect(game.locator("#bubble-more")).to_contain_text("‘도토리 숲의 작은 나뭇가지’는 판매가 끝난 한정 아이템인데, 다시 판매될지는 저도 몰라요.")
    assert not [w for w in HIDDEN if w in game.locator("body").inner_text()]
    # The other way round, three N for one SR: quantities come from the tray stepper.
    game.locator("#clear").click()
    tap(game,"mine","hom_hair_set/00853")
    game.locator('#tray-give [data-item="hom_hair_set/00853"] button[aria-label$="하나 늘리기"]').click()
    tap(game,"mine","island_ceiling_deco/00486")
    tap(game,"theirs","island_rumble/00044")
    expect(game.locator('#tray-give [data-item="hom_hair_set/00853"] .qty')).to_have_text("2")
    expect(game.locator("#bubble-lines")).to_contain_text("서로 갖고 싶었던 아이템이네요")
    expect(game.locator("#bubble-lines")).to_contain_text("레어도는 받는 쪽이 높아서 생각이 갈릴 수 있겠어요")
    expect(game.locator("#send")).to_be_enabled()
    game.locator("#back").click()
    # Choosing a partner loads their my-rule and wishlist: nothing is typed in.
    game.locator('[data-partner="demo-u01"]').click()
    expect(game.locator("#myrule")).to_contain_text("같은 레어도끼리 교환해요!")
    expect(game.locator("#wish-chips .wish-chip")).to_have_count(3)
    assert game.locator("textarea, input[type=text]").count()==0
    expect(game.locator("#send")).to_be_disabled()
    tap(game,"mine","island_tree/00304")
    tap(game,"theirs","island_tree/00229")
    expect(game.locator("#send")).to_be_enabled()
    expect(game.locator("#bubble-lines")).to_contain_text("아이템")
    assert game.locator("#bubble-lines p").count()<=2
    # The preference question comes from the buddy, after the request is sent.
    game.locator("#send").click()
    expect(game.locator('[data-answer="like"]')).to_be_visible()
    expect(game.locator("[data-answer]")).to_have_count(3)
    game.locator('[data-answer="like"]').click()
    expect(game.locator("#bubble-lines")).to_contain_text("취향")
    game.locator('[data-result="completed"]').click()
    expect(game.locator("#after")).to_be_visible()
    # A required my-rule violation is said out loud, and the request stays the player's call.
    game.locator("#again").click()
    tap(game,"mine","hom_makeup_eye/00679")
    tap(game,"theirs","island_tree/00316")
    expect(game.locator("#buddy")).to_have_attribute("data-tone","care")
    expect(game.locator("#bubble-lines")).to_contain_text("레어도")
    expect(game.locator(".clause.pointed")).to_have_count(1)
    expect(game.locator("#send")).to_be_enabled()
    shown=game.locator("body").inner_text()
    assert not [w for w in HIDDEN if w in shown],[w for w in HIDDEN if w in shown]
    assert game.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),f"{name}: page scrolls sideways"
    said=game.locator("#bubble-lines p").first.inner_text()

    tech=context.new_page()
    tech.on("pageerror",lambda e:errors.append(f"{name} /tech: {e}"))
    tech.on("console",lambda m:errors.append(f"{name} /tech: {m.text}") if m.type=="error" else None)
    tech.goto(url+"/tech",wait_until="networkidle")
    expect(tech.locator("#detail")).to_be_visible()
    expect(tech.locator("#model-badge")).to_contain_text("logistic_interaction")
    expect(tech.locator("#limits li")).to_have_count(4)
    expect(tech.locator(".said")).to_contain_text(said)          # the same words, with the reasons behind them
    expect(tech.locator("#personal")).to_contain_text("불충족")
    expect(tech.locator("#model .seg")).to_have_count(8)
    expect(tech.locator("#bayes .bar-row")).to_have_count(8)
    expect(tech.locator("#bayes")).to_contain_text("마음에 들어요!")
    expect(tech.locator("#contract")).to_contain_text("TradeRequest v1.1")
    # The same bundle in the technical mode: its eight views and the personalization behind it.
    expect(tech.locator("[data-scenario]").first).to_have_attribute("data-scenario","one_for_many")
    tech.locator('[data-scenario="one_for_many"]').click()
    expect(tech.locator("#flow-lead")).to_contain_text("하루치")
    expect(tech.locator("#flow-lead")).to_contain_text("도토리 숲의 작은 나뭇가지")
    expect(tech.locator(".said")).to_contain_text(bundle)
    expect(tech.locator(".said")).to_contain_text(bundle_meaning)
    # … and why that sentence: the two facts, and the views that look at each of them first.
    expect(tech.locator("#voice")).to_contain_text("분석을 한 문장으로 옮긴 근거")
    expect(tech.locator("#voice")).to_contain_text("가장 높은 희귀도: 보내는 쪽 SR, 받는 쪽 R")
    expect(tech.locator("#voice")).to_contain_text("확인된 한정 아이템이 받는 쪽에만 있음")
    # While the views split, both differences are backed by the views that look at them first.
    # Once they agree, only the rarity one is: nobody leans away over the limited item any more.
    expect(tech.locator("#voice .tag.on",has_text="방향 일치")).to_have_count(2 if VIEWS_SPLIT else 1)
    expect(tech.locator("#voice")).to_contain_text("기여도 계산이 아닙니다")
    # On a phone the wide tables scroll inside their own frames: the cards and the page stay as wide as the screen.
    assert tech.evaluate("() => [...document.querySelectorAll('.card > div')].every(c => c.scrollWidth <= c.clientWidth + 1)"),f"{name}: a /tech card is wider than the screen"
    assert tech.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"),f"{name}: /tech scrolls sideways"
    expect(tech.locator("#personal")).to_contain_text("통과")
    expect(tech.locator("#model .seg")).to_have_count(8)
    expect(tech.locator("#bayes .bar-row")).to_have_count(8)
    tech.locator('[data-scenario="tree_conflict"]').click()
    expect(tech.locator("#flow-lead")).to_contain_text("밤나무집사")
    expect(tech.locator("#myrule")).to_contain_text("나무끼리 교환")
    tech.locator("#rule-text").fill("위시템만 받아요\n분위기 맞는 것만요")
    tech.locator("#rule-run").click()
    expect(tech.locator("#rule-out")).to_contain_text("wishlist_only")
    expect(tech.locator("#rule-out")).to_contain_text("미확인")
    context.close()


with sync_playwright() as p:
    launch={"headless":True}
    if os.environ.get("CHROMIUM_PATH"):
        launch["executable_path"]=os.environ["CHROMIUM_PATH"]
    if os.environ.get("LIVLY_BROWSER_CHANNEL"):
        launch["channel"]=os.environ["LIVLY_BROWSER_CHANNEL"]
    browser=p.chromium.launch(**launch)
    page=browser.new_page(viewport={"width":1440,"height":1000})
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    # The earlier analysis dashboard moved from / to /classic; its behaviour is unchanged.
    page.goto(url+"/classic",wait_until="networkidle")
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
    page.close()
    general_and_tech(browser,errors,"desktop",{"viewport":{"width":1280,"height":800}})
    general_and_tech(browser,errors,"mobile",{"viewport":{"width":390,"height":844},"device_scale_factor":2,
                                             "is_mobile":True,"has_touch":True})
    assert not errors,errors
    browser.close()
print("Release browser regression passed")
