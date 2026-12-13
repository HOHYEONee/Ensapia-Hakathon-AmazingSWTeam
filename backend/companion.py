"""The in-game buddy: what the helper character says in the general (player) mode.

The pipeline thinks in checks, rules and model outputs; the buddy talks like a friend.
For one proposal it says at most two short sentences, and stays light when there is
nothing to add. Everything else waits until the player asks for more. Lines are situation
templates: no LLM, no network.

What it chooses to say:
  1. An official condition or a required my-rule that is not met comes before anything else.
  2. Otherwise it does not stop at one fact the screen already shows (an item being on a
     wishlist). It opens with that as a short reaction and adds what the analysis means:
     where the two sides differ and that views may differ over it (`read()` below).
  3. The partner's stated preferences and an unread my-rule sentence still come before
     that, and the player's own earlier answers are woven in once there are enough.
  4. Nothing is forced: with nothing grounded to add, it is a light reaction and no more.
The analysis is kept simple in the telling, not replaced by a simpler fact.

How the buddy sounds (enforced by tests over every template):
  - like a friend playing along, not a guide reading a report: it reacts ("앗! 서로 갖고
    싶었던 아이템이네요!") instead of describing ("…하는 구성이에요"), and it does not use
    the words of the analysis (구성, 해당, 확인이 필요 …);
  - short and calm: one or two sentences, at most one interjection, no baby talk;
  - plain when it matters: an official condition or a required my-rule that is not met is
    said outright, with the partner's name and what is off.

What the buddy never does (also enforced by tests):
  - read out numbers of the analysis (score, weight, percentage) or name a persona,
  - tell the player to accept or reject, or call a trade a gain or a loss,
  - promise an outcome, or state the player's taste without their own answers behind it.

`advise()` also returns a `trace` with every candidate topic and why one was chosen.
The trace is for the technical demo mode only and is never sent to the general screen.
"""
import hashlib

from . import character
from .catalog import RARITY_ORDER, ROUTE_LABEL, SALE_LABEL
from .comparison import WISH_FLAG_MULTIPLIER

PLAYER = "집사님"
FORBIDDEN = ("%", "확률", "점수", "적합도", "가중치", "페르소나", "모델", "성사 가능성", "손해", "이득",
             "수락하세요", "거절하세요", "받아들이세요", "불공정", "분석 결과", "유리한", "불리한")
# Words of a report, not of a friend. "구성" alone turned most lines into descriptions.
STIFF = ("구성", "해당", "확인이 필요", "불러왔", "불러오", "충족", "판단", "분석", "교환 스타일", "프로필")
INTERJECTIONS = ("앗", "와", "우와", "어라", "음", "참")     # at most one, and only in front

# mood -> mascot kit animation (`base` loops, `play` runs once)
MOODS = {
    "hello":   {"base": "idle", "play": "greet"},
    "happy":   {"base": "idle", "play": "greet"},
    "excited": {"base": "idle", "play": "jump"},
    "cheer":   {"base": "idle", "play": "success"},
    "calm":    {"base": "idle", "play": None},
    "curious": {"base": "thinking", "play": None},
    "worried": {"base": "waiting", "play": "surprise"},
    "sorry":   {"base": "waiting", "play": None},
    "comfort": {"base": "idle", "play": None},
    "waiting": {"base": "waiting", "play": None},
    "oops":    {"base": "error", "play": "surprise"},
}

ASK_OPTIONS = (("like", "마음에 들어요!"), ("dislike", "제 취향은 아니에요."), ("unsure", "아직 잘 모르겠어요."))
ANSWER_DECISION = {"like": "accept", "dislike": "reject"}        # "unsure" is never learned
MIN_TASTE_ANSWERS = 3     # answers needed before the buddy mentions the player's taste at all
MIN_SAME_DIRECTION = 2    # ... and this many of them must point the same way
EARLY_ANSWERS = 3         # until then ask every other request, later every third

STATIC = {
    "greeting": ("hello", ["안녕하세요, {player}!", "오늘은 누구랑 교환해 볼까요?"]),
    "pick_give": ("calm", ["어떤 아이템을 보내 볼까요?"]),
    "pick_receive": ("calm", ["좋아요, 이제 받고 싶은 아이템도 골라 봐요!"]),
    "thinking": ("curious", ["음, 잠깐만요…"]),
    "error": ("oops", ["앗, 잠깐 문제가 생겼어요.", "조금 뒤에 다시 해 볼까요?"]),
    "cleared": ("calm", ["좋아요, 처음부터 다시 골라 봐요!"]),
}

OFFICIAL_ORDER = ("friends", "hom_level", "transfer_registered", "item_tradeability",
                  "duplicate_inventory", "quantity_limit", "postage", "request_expiry")
OFFICIAL_LINES = {     # said plainly: the first sentence always states what cannot be done
    ("friends", "trade"): ["아쉽지만 {nick}님과는 아직 친구가 아니라서 교환을 신청할 수 없어요.", "먼저 친구가 되어 볼까요?"],
    ("hom_level", "counterparty"): ["아쉽지만 {nick}님은 호무 레벨이 아직 10이 안 돼서 교환할 수 없어요.",
                                     "레벨이 오르면 그때 같이 해 봐요!"],
    ("hom_level", "user"): ["{player} 호무 레벨이 10이 되어야 교환할 수 있어요.", "조금만 더 힘내 봐요!"],
    ("transfer_registered", "user"): ["인계 ID를 등록해야 교환할 수 있어요.", "게임 설정에서 먼저 등록해 볼까요?"],
    ("transfer_registered", "counterparty"): ["아쉽지만 {nick}님이 아직 인계 ID를 등록하지 않아서 교환할 수 없어요."],
    ("item_tradeability", "user"): ["앗, {item}{은는} 교환할 수 없는 아이템이에요.", "다른 아이템으로 골라 볼까요?"],
    ("item_tradeability", "counterparty"): ["아쉽지만 {item}{은는} {nick}님이 교환으로 내줄 수 없는 아이템이에요."],
    ("duplicate_inventory", "user"): ["앗, {item}{은는} 하나뿐이라 보낼 수 없어요.", "두 개 이상 가진 아이템만 교환할 수 있거든요."],
    ("duplicate_inventory", "counterparty"): ["아쉽지만 {nick}님에게 {item}{이가} 하나뿐이라 받을 수 없어요.",
                                               "두 개 이상 가진 아이템만 교환할 수 있거든요."],
    ("quantity_limit", "trade"): ["한 번에 보낼 수 있는 건 8개까지예요.", "조금만 덜어 볼까요?"],
    ("postage", "user"): ["앗, 보내는 데 필요한 GP가 모자라요.", "아이템 하나에 30 GP가 들어요."],
    ("postage", "counterparty"): ["아쉽지만 {nick}님 쪽에서 보내는 데 필요한 GP가 모자라요."],
    ("request_expiry", "trade"): ["보낸 지 24시간이 지나서 신청이 끝났어요."],
}
OFFICIAL_UNKNOWN = {
    "quantity_limit": ["주고받는 걸 합치면 8개가 넘어요.", "게임에서 막힐 수도 있으니 한 번만 살펴봐요."],
}

# One sentence each: who asked for what, and what is off right now. A second sentence
# (what the player can do) follows. Cute is fine here; vague is not.
REQUIRED_LINES = {
    "same_rarity": "앗, {nick}님은 같은 레어도끼리만 교환한다고 적어 두셨는데 지금은 레어도가 서로 달라요.",
    "same_quantity": "앗, {nick}님은 같은 수량으로만 교환한다고 적어 두셨는데 지금은 주고받는 개수가 달라요.",
    "wishlist_only": "앗, {nick}님은 위시템만 받는다고 적어 두셨는데 지금 고른 아이템은 위시리스트에 없어요.",
    "max_wish_gap": "앗, {nick}님은 위시 수 차이가 {value} 이내일 때만 교환한다고 적어 두셨는데 지금은 그보다 차이가 커요.",
    "received_acquisition_route": "앗, {nick}님은 {value} 아이템만 받는다고 적어 두셨는데 지금 고른 아이템은 아니에요.",
    "received_sale_status": "앗, {nick}님은 {value} 아이템만 받는다고 적어 두셨는데 지금 고른 아이템은 아니에요.",
    "forbid_received_item": "앗, {nick}님은 {item}{은는} 받지 않는다고 적어 두셨어요.",
    "group_match": "앗, {nick}님은 {group}{은는} {group}끼리 교환한다고 적어 두셨는데 지금은 짝이 맞지 않아요.",
    "only_group": "앗, {nick}님은 {group}만 받는다고 적어 두셨는데 지금 고른 아이템은 아니에요.",
    "forbid_group": "앗, {nick}님은 {group}{은는} 받지 않는다고 적어 두셨는데 지금 고른 아이템 중에 있어요.",
    "other": "앗, {nick}님이 꼭 지켜 달라고 적어 둔 것과 지금 교환이 달라요.",
}
# Sending several kinds of item: one of them is enough to break these, so do not blame them all.
REQUIRED_SOME = {
    "wishlist_only": "앗, {nick}님은 위시템만 받는다고 적어 두셨는데 지금 고른 아이템 중에 위시리스트에 없는 게 있어요.",
    "received_acquisition_route": "앗, {nick}님은 {value} 아이템만 받는다고 적어 두셨는데 지금 고른 아이템 중에 아닌 게 있어요.",
    "received_sale_status": "앗, {nick}님은 {value} 아이템만 받는다고 적어 두셨는데 지금 고른 아이템 중에 아닌 게 있어요.",
    "only_group": "앗, {nick}님은 {group}만 받는다고 적어 두셨는데 지금 고른 아이템 중에 아닌 게 있어요.",
}
REQUIRED_EXCEPTION = {
    "same_rarity": "앗, {nick}님은 위시템이 아니면 같은 레어도끼리만 교환한다고 적어 두셨는데 지금은 둘 다 아니에요.",
    "other": "앗, {nick}님이 꼭 지켜 달라고 적어 둔 것에도 예외에도 맞지 않아요.",
}
REQUIRED_ASIDES = ["아이템을 바꿔 보거나 {nick}님께 먼저 물어봐도 좋아요.",
                   "그래도 보내 보고 싶다면, 결정은 {player} 몫이에요."]
PREFERRED_LINES = {
    "wishlist_only": ["{nick}님은 위시템을 먼저 본대요.", "꼭은 아니라서, 마음에 들면 보내 봐도 괜찮아요."],
    "same_rarity": ["{nick}님은 같은 레어도를 더 좋아하신대요.", "꼭 지켜야 하는 건 아니에요."],
    "same_quantity": ["{nick}님은 같은 수량 교환을 더 좋아하신대요.", "꼭 지켜야 하는 건 아니에요."],
    "other": ["{nick}님이 더 좋아한다고 적어 둔 것과는 조금 달라요.", "꼭 지켜야 하는 건 아니에요."],
}
PREFERRED_ASIDES = {
    "wishlist_only": "다만 {nick}님은 위시템을 먼저 본대요.",
    "same_rarity": "다만 {nick}님은 같은 레어도를 더 좋아하신대요.",
    "same_quantity": "다만 {nick}님은 같은 수량 교환을 더 좋아하신대요.",
    "other": "다만 {nick}님이 더 좋아한다고 적어 둔 것과는 조금 달라요.",
}

# Reactions, not descriptions. A one-line reaction leaves room for one more thing to mention.
TOPIC_LINES = {
    "mutual_wish": [["앗! 서로 갖고 싶었던 아이템이네요!", "이런 만남은 저도 반가워요."],
                    ["{nick}님도 {player}도 찾던 아이템이에요!", "서로 딱 맞는 걸 들고 만났네요."]],
    # Short on purpose: the item is on the screen, and a second sentence usually follows.
    "partner_wish": [["{nick}님이 찾던 {kind}{이네요}!"], ["와, {nick}님이 찾던 {kind}{이에요}!"]],
    "partner_wish_some": [["이 중에 {item}{은는} {nick}님이 찾고 있던 아이템이에요!"]],
    "my_wish": [["{player}{이가} 찾던 {item}{이가} 여기 있었네요!", "저까지 두근두근해요."],
                ["와, {item}{은는} {player} 위시템이잖아요!"]],
    "wishlist_ambiguous": [["{nick}님 위시리스트의 ‘{entry}’{이가} 이 아이템인지는 저도 잘 모르겠어요.",
                            "{nick}님께 먼저 물어보면 좋겠어요."]],
    "unparsed_rule": [["{nick}님 마이룰에 제가 잘 못 읽은 문장이 있어요.", "보내기 전에 한번 읽어 봐 주세요."]],
    "rules_unknown": [["{nick}님 마이룰은 제가 아직 못 봤어요.", "따로 정해 둔 게 있는지 물어보면 좋겠어요."]],
    "info_scarce": [["{nick}님은 위시리스트랑 마이룰을 비워 두셨네요.", "그럼 {player} 마음에 드는 걸로 골라 봐요!"]],
    "give_higher_rarity": [["보내는 아이템이 레어도는 더 높네요.", "{player}{이가} 괜찮다면 저도 좋아요!"]],
    "give_higher_wish": [["보내는 아이템은 찾는 분이 훨씬 많은 편이에요.", "그래도 {player} 마음에 드는 교환이면 충분해요!"]],
    "styles_positive": [["여러 집사님 입장에서 떠올려 봐도 걸리는 데가 없어요!"],
                        ["제가 보기엔 걸리는 데 없이 깔끔해요!"]],
    "styles_mixed": [["딱히 걸리는 점은 없어요.", "다만 집사님마다 생각이 조금 갈릴 수는 있겠어요."]],
    "styles_hesitant": [["음, 사람에 따라서는 조금 망설일 수도 있는 교환 같아요.",
                         "{nick}님 생각은 다를 수 있으니 참고만 해 주세요."]],
    "all_clear": [["걸리는 점은 없어요!"], ["제가 보기엔 다 괜찮아요.", "마음에 들면 보내 봐요!"], ["좋아요, 문제없어요!"]],
}
TOPIC_STYLE = {   # topic -> (tone, mood)
    "official_fail": ("stop", "sorry"), "required_conflict": ("care", "worried"),
    "official_unknown": ("care", "curious"), "mutual_wish": ("good", "excited"),
    "partner_wish": ("good", "happy"), "partner_wish_some": ("good", "happy"), "my_wish": ("good", "happy"),
    "wishlist_ambiguous": ("care", "curious"), "preferred_mismatch": ("calm", "calm"),
    "unparsed_rule": ("care", "curious"), "rules_unknown": ("care", "curious"), "info_scarce": ("calm", "calm"),
    "give_higher_rarity": ("calm", "curious"), "give_higher_wish": ("calm", "curious"),
    "balance": ("calm", "curious"),
    "styles_positive": ("good", "happy"), "styles_mixed": ("calm", "calm"),
    "styles_hesitant": ("calm", "curious"), "all_clear": ("calm", "calm"),
}
# Openers: a reaction to something the screen already shows (a wishlist match, an empty
# profile). The first sentence stands alone, so a second one may take the place of the
# variant's own when the analysis has something to add.
OPENERS = ("mutual_wish", "partner_wish", "partner_wish_some", "my_wish", "info_scarce")
KIND_WORDS = ("나무", "의상", "헤어", "배경", "액세서리")      # categories that read well as "…네요!"

# ---- what the analysis means, in one sentence -------------------------------
# A persona's first primary criterion (agents/personas.json) names the difference it looks
# at first. Only three of them are spoken about, each from a fact in the dataset.
DIMENSION = {"rarity": "rarity",
             "wish_count": "demand", "wish_percentile_in_rarity": "demand", "wish_tier_in_rarity": "demand",
             "acquisition_channel": "supply", "sale_status": "supply", "revival_possible": "supply",
             "is_limited": "supply",
             "wishlist": "wishlist", "personal_preference": "wishlist", "quantity": "quantity"}
SPOKEN_DIMENSIONS = ("rarity", "supply", "demand")
DIMENSION_LABEL = {"rarity": "희귀도", "supply": "한정·판매 상태", "demand": "위시 수"}
LEAN_MARGIN = 0.2          # accept − reject beyond this counts as leaning one way
MIN_EACH_WAY = 2           # views "differ" when at least this many lean each way
DEMAND_MULTIPLIER = WISH_FLAG_MULTIPLIER      # "찾는 분이 훨씬 많은": the factor the comparison uses

SIDE_WORDS = {"give": {"side": "보내는 쪽", "one": "보내는 건"}, "receive": {"side": "받는 쪽", "one": "받는 건"}}
WHAT = {"limited_ended": "판매가 끝난 한정 아이템", "limited": "한정 아이템", "ended": "판매가 끝난 아이템",
        "sought": "찾는 분이 훨씬 많은 아이템"}
# The same difference conceded ("…지만"), given as a reason ("…서") and said on its own.
# "some": that side holds several items and one of them is such an item; "one": it is the only item.
SHAPES = {
    "rarity": {"but": "레어도는 {side}이 높지만", "so": "레어도는 {side}이 높아서", "plain": "레어도는 {side}이 더 높아요."},
    "some": {"but": "{side}엔 {what}이 있지만", "so": "{side}엔 {what}도 있어서", "plain": "{side}엔 {what}도 있어요."},
    "one": {"but": "{one} {what}이지만", "so": "{one} {what}이라서", "plain": "{one} {what}이에요."},
}
SO_VIEWS_DIFFER = "그래서 무엇을 더 아끼느냐에 따라 생각이 갈릴 수 있겠어요."
SPLIT_ASIDE = "다만 무엇을 더 아끼느냐에 따라 생각이 갈릴 수는 있겠어요."
# kind -> (the second sentence after a wishlist reaction, the two sentences when nothing else leads).
# `{but}` / `{so}` / `{plain}` are clauses from SHAPES; in "tension" the first is what the player
# sends more of and the second what they receive more of.
INSIGHT = {
    "tension": ("{but}, {so} 생각이 갈릴 수 있겠어요.", ["{but}, {plain}", SO_VIEWS_DIFFER]),
    "reason": ("다만 {so} 생각이 갈릴 수 있겠어요.", ["{plain}", SO_VIEWS_DIFFER]),
    "differ": (SPLIT_ASIDE, ["딱히 걸리는 점은 없어요.", SPLIT_ASIDE]),
    "hesitant_reason": ("다만 {so} 조금 망설이는 분도 있을 것 같아요.",
                        ["{plain}", "그래서 조금 망설이는 분도 있을 것 같아요."]),
    # Facts about the items only, with nothing claimed about views:
    "heads_up": ("다만 {plain}", ["{plain}", "{player}{이가} 괜찮다면 저도 좋아요!"]),
    "both_ways": ("{but}, {plain}", ["{but}, {plain}", "{player} 마음이 가는 쪽으로 골라 봐요!"]),
    "welcome": ("여러모로 떠올려 봐도 걸리는 데가 없어요!", None),      # leading: TOPIC_LINES["styles_positive"]
    "hesitant": (None, None),                                            # HESITANT_ASIDE / TOPIC_LINES["styles_hesitant"]
}
INSIGHT_TOPIC = {"tension": "styles_mixed", "reason": "styles_mixed", "differ": "styles_mixed",
                 "hesitant_reason": "styles_hesitant", "hesitant": "styles_hesitant",
                 "heads_up": "balance", "both_ways": "balance", "welcome": "styles_positive"}
REASONED = ("tension", "reason", "hesitant_reason", "heads_up", "both_ways")      # they name a difference
CAUTIOUS = REASONED + ("differ", "hesitant")                                      # not said in a cheering tone
DETAIL = {     # the item behind a clause, for "조금 더 알려 줘"
    "limited_ended": "{item}{은는} 판매가 끝난 한정 아이템인데, 다시 판매될지는 저도 몰라요.",
    "ended": "{item}{은는} 판매가 끝난 아이템인데, 다시 판매될지는 저도 몰라요.",
    "limited": "{item}{은는} 한정 아이템이에요.",
    "sought": "{item}{은는} 찾는 분이 훨씬 많은 아이템이에요.",
}
# With enough of the player's own answers the same point is put to them, still as a question.
TASTE_SPLIT_ASIDES = {
    "like": "생각이 갈릴 만한 교환인데, 전에 마음에 든다고 하셨던 교환이랑 닮지 않았나요?",
    "dislike": "생각이 갈릴 만한 교환인데, 전에 취향이 아니라고 하셨던 교환이랑 조금 닮지 않았나요?",
}
SHORT = {     # one-sentence form used when the player asks for more
    "mutual_wish": "서로 갖고 싶었던 아이템을 주고받아요.",
    "partner_wish": "{item}{은는} {nick}님 위시리스트에 있어요.",
    "partner_wish_some": "{item}{은는} {nick}님 위시리스트에 있어요.",
    "my_wish": "{item}{은는} {player} 위시템이에요.",
    "wishlist_ambiguous": "{nick}님 위시리스트의 ‘{entry}’{이가} 어떤 아이템인지는 저도 잘 모르겠어요.",
    "unparsed_rule": "{nick}님 마이룰 중 “{text}”{은는} 제가 잘 못 읽었어요.",
    "rules_unknown": "{nick}님 마이룰은 제가 아직 못 봤어요.",
    "info_scarce": "{nick}님은 위시리스트와 마이룰을 비워 두셨어요.",
    "give_higher_rarity": "보내는 아이템이 레어도는 더 높아요.",
    "give_higher_wish": "보내는 아이템은 찾는 분이 훨씬 많은 편이에요.",
    "styles_positive": "여러 집사님 입장에서 떠올려 봐도 걸리는 데가 없어요.",
    "styles_mixed": "집사님마다 생각이 조금 갈릴 수 있는 교환이에요.",
    "styles_hesitant": "사람에 따라서는 조금 망설일 수도 있는 교환이에요.",
    "exception": "위시템이라서 {nick}님이 적어 둔 예외에 들어가요.",
    "postage": "이대로 보내면 {gp} GP가 들어요.",
    "more_official": "교환 조건 중에 걸리는 게 {count}가지 더 있어요.",
}
TASTE_ASIDES = {
    "like": "전에 마음에 든다고 하셨던 교환이랑 닮은 것 같은데, 맞나요?",
    "dislike": "다만 전에 취향이 아니라고 하셨던 교환이랑 조금 닮았는데, 이번엔 어떠세요?",
}
UNPARSED_ASIDE = "그런데 {nick}님 마이룰에 제가 잘 못 읽은 문장이 있으니 한번 읽어 봐 주세요."
HESITANT_ASIDE = "다만 사람에 따라서는 조금 망설일 수도 있는 교환이에요."
MORE_EMPTY = ["지금은 더 알려 드릴 게 없어요.", "마음 가는 대로 골라 봐요!"]

ASK_LINES = ["{player}{은는} 이번 교환이 마음에 드세요?", "참, {player}{은는} 이번 교환이 마음에 드세요?"]
ANSWER_LINES = {
    ("like", True): ["알려 줘서 고마워요!", "{player} 취향을 조금 더 알게 됐어요."],
    ("dislike", True): ["그렇군요, 기억해 둘게요.", "다음엔 더 마음에 드는 교환을 같이 찾아봐요."],
    ("unsure", False): ["괜찮아요, 천천히 알아 가면 되죠."],
    ("like", False): ["알려 줘서 고마워요!", "이번 답은 따로 기억해 두지는 않았어요."],
    ("dislike", False): ["알려 줘서 고마워요!", "이번 답은 따로 기억해 두지는 않았어요."],
    "stale": ["앗, 그사이 아이템이 바뀌어서 이번 답은 기억해 두지 않았어요."],
}
SEND_LINES = {
    "plain": ["신청을 보냈어요!", "{nick}님 답을 같이 기다려 봐요."],
    "conflict": ["신청을 보냈어요!", "마이룰이랑은 달랐지만, {nick}님 답을 같이 기다려 봐요."],
}
# (result, stance before the result) -> (mood, lines). `stance` is good / plain / care.
RESULT_LINES = {
    ("completed", "good"): ("cheer", ["와, 교환이 이루어졌어요!", "저도 기뻐요, 축하해요 {player}!"]),
    ("completed", "plain"): ("cheer", ["교환이 이루어졌어요!", "잘됐네요, {player}!"]),
    ("completed", "care"): ("cheer", ["어라, 교환이 이루어졌어요!", "제가 괜한 걱정을 했나 봐요, 잘됐어요!"]),
    ("rejected", "good"): ("comfort", ["앗, 아쉬워요…", "{nick}님에게는 다른 사정이 있었나 봐요, 다음에 또 해 봐요."]),
    ("rejected", "plain"): ("comfort", ["이번에는 인연이 아니었나 봐요.", "괜찮아요, 다른 아이템으로 또 해 봐요!"]),
    ("rejected", "care"): ("comfort", ["아쉽지만 이번에는 어려웠네요.", "아이템을 조금 바꿔서 다시 해 볼까요?"]),
    ("rejected", "conflict"): ("comfort", ["아쉽지만 이번에는 어려웠네요.", "{nick}님 마이룰에 맞춰서 다시 골라 볼까요?"]),
    ("completed", "conflict"): ("cheer", ["어라, 교환이 이루어졌어요!", "마이룰이랑 달라서 걱정했는데, 잘됐어요!"]),
    ("expired", "any"): ("comfort", ["답이 오지 않아서 신청이 끝났어요.", "보낸 아이템과 GP는 선물함으로 돌아온대요."]),
    ("cancelled", "any"): ("calm", ["신청을 취소했어요.", "다른 교환이 떠오르면 또 불러 주세요!"]),
    ("accepted", "any"): ("happy", ["{nick}님이 받아 줬어요!", "교환이 끝날 때까지 조금만 기다려 봐요."]),
    ("pending", "any"): ("waiting", ["아직 답을 기다리는 중이에요."]),
}
INTRO_LINES = {
    "not_friends": ("sorry", ["{nick}님과는 아직 친구가 아니에요.", "친구가 되어야 교환을 신청할 수 있어요."]),
    "low_level": ("sorry", ["{nick}님은 아직 호무 레벨이 10이 안 돼요.", "레벨 10부터 교환할 수 있어요."]),
    "wish_hits": ("happy", ["{nick}님을 만났어요!", "{player} 가방에 {nick}님이 찾던 아이템이 {count}개 있어요!"]),
    "empty": ("calm", ["{nick}님은 위시리스트랑 마이룰을 비워 두셨네요.", "편하게 골라 봐요!"]),
    "default": ("hello", ["{nick}님을 만났어요!", "위시리스트랑 마이룰은 제가 먼저 읽어 뒀어요."]),
}


# ---- wording helpers ------------------------------------------------------
_DIGIT_FINAL = {"0": True, "1": True, "3": True, "6": True, "7": True, "8": True}


def _has_final(word):
    for ch in reversed(word):
        if "가" <= ch <= "힣":
            return (ord(ch) - 0xAC00) % 28 != 0
        if ch.isdigit():
            return _DIGIT_FINAL.get(ch, False)
        if ch.isalpha():
            return None
    return None


def _josa(word, with_final, without_final):
    final = _has_final(word)
    return f"{with_final}({without_final})" if final is None else with_final if final else without_final


def render(template, **values):
    """Fill a template. `{은는}` style markers follow the value written just before them."""
    out, last = "", ""
    parts = template.replace("{", "\u0000{").replace("}", "}\u0000").split("\u0000")
    for part in parts:
        if part.startswith("{") and part.endswith("}"):
            key = part[1:-1]
            pairs = {"은는": ("은", "는"), "이가": ("이", "가"), "을를": ("을", "를"), "과와": ("과", "와"),
                     "이네요": ("이네요", "네요"), "이에요": ("이에요", "예요")}
            if key in pairs:
                out += _josa(last, *pairs[key])
            else:
                last = str(values[key])
                out += last
        else:
            out += part
            last = part.rstrip("’” ") or last
    return out


def _pick(variants, seed, salt=""):
    digest = hashlib.sha256(f"{seed}|{salt}".encode("utf-8")).digest()
    return variants[digest[0] % len(variants)], digest[0] % len(variants)


def _quote(name):
    return f"‘{name}’"


def _say(mood, lines, **values):
    values.setdefault("player", PLAYER)
    return {"name": character.CONFIG["name"], "mood": mood, **MOODS[mood],
            "lines": [render(line, **values) for line in lines]}


def static_lines():
    return {key: _say(mood, lines) for key, (mood, lines) in STATIC.items()}


def partner_intro(partner, viewer, are_friends):
    """What the buddy says right after a partner is picked (their profile was just loaded)."""
    nick = partner["nickname"]
    wanted = set(partner["wishlist"]["item_ids"] or ())
    hits = sum(1 for item_id in viewer["inventory"] if item_id in wanted)
    level = partner["raw"].get("hom_level")
    if are_friends is False:
        key = "not_friends"
    elif level is not None and level < 10:
        key = "low_level"
    elif hits:
        key = "wish_hits"
    elif not wanted and not partner["myrule"]["rules"]:
        key = "empty"
    else:
        key = "default"
    mood, lines = INTRO_LINES[key]
    return {**_say(mood, lines, nick=nick, count=hits), "topic": key}


# ---- advice ---------------------------------------------------------------
def _rule_kind(check):
    details = check["details"]
    extension = details.get("extension")
    if not extension:
        return check["code"], None
    return (details.get("base_kind") if extension["op"] == "contract" else extension["op"]), extension


def _rule_values(check, items):
    kind, extension = _rule_kind(check)
    value = check["details"].get("value")
    if extension and extension["op"] == "contract":
        value = extension["base"].get("value")
    values = {}
    if kind == "max_wish_gap":
        values["value"] = f"{value:,}"
    elif kind == "received_acquisition_route":
        values["value"] = ROUTE_LABEL.get(value, value)
    elif kind == "received_sale_status":
        values["value"] = SALE_LABEL.get(value, value)
    elif kind == "forbid_received_item":
        values["item"] = _quote(items[value]["name_ko"] if value in items else value)
    if extension and extension.get("group"):
        values["group"] = extension["group"]
    return kind, extension, values


def _official_candidate(fails, nick):
    order = {code: index for index, code in enumerate(OFFICIAL_ORDER)}
    fails = sorted(fails, key=lambda c: order.get(c["code"], len(order)))
    first = fails[0]
    lines = OFFICIAL_LINES.get((first["code"], first["scope"])) or ["지금은 교환 조건에 맞지 않는 부분이 있어요."]
    item = first["title"].split(" · ", 1)[1] if " · " in first["title"] else ""
    return {"topic": "official_fail", "lines": lines, "values": {"nick": nick, "item": _quote(item)},
            "evidence": [c["id"] for c in fails], "blocks_send": True,
            "reason": f"공식 조건 fail {len(fails)}건 ({first['code']}/{first['scope']}): 가장 먼저 알립니다.",
            "extra": len(fails) - 1}


def camps(personas):
    """persona id -> the difference it looks at first. Views that weigh three or more at once
    (and so explain none of them) belong to no camp."""
    out = {}
    for persona in personas or ():
        seen = [DIMENSION[c] for c in persona.get("primary_criteria", ()) if c in DIMENSION]
        if seen and len(set(seen)) < 3:
            out[persona["persona_id"]] = seen[0]
    return out


def _clause(dimension, side, what=None, single=False):
    words = {**SIDE_WORDS[side], "what": WHAT.get(what, "")}
    shape = SHAPES["rarity" if dimension == "rarity" else "one" if single else "some"]
    return {form: render(template, **words) for form, template in shape.items()}


def contrasts(give, receive):
    """Where the two sides differ, from dataset facts only: rarity, a limited or sale-ended
    item on one side only, and an item wished for at least twice as much as any on the other
    side. Acquisition routes alone say nothing here, and wish counts are never added up."""
    rows = {"give": give, "receive": receive}
    other = {"give": "receive", "receive": "give"}
    single = {side: len(lines) == 1 and lines[0].get("quantity", 1) == 1 for side, lines in rows.items()}
    out = []

    def add(dimension, side, fact, what=None, item=None):
        out.append({"dimension": dimension, "side": side, "fact": fact, "what": what,
                    "item": item and item["name"], "single": single[side],
                    **_clause(dimension, side, what, single[side])})

    if all(row.get("rarity") in RARITY_ORDER for row in give + receive):
        top = {side: max(RARITY_ORDER.index(row["rarity"]) for row in lines) for side, lines in rows.items()}
        if top["give"] != top["receive"]:
            side = max(top, key=top.get)
            add("rarity", side, f"가장 높은 희귀도: 보내는 쪽 {RARITY_ORDER[top['give']]}, 받는 쪽 {RARITY_ORDER[top['receive']]}")

    limited = {side: [row for row in lines if row.get("is_limited") is True] for side, lines in rows.items()}
    ended = {side: [row for row in lines if row.get("sale_state") == "ended"] for side, lines in rows.items()}
    if bool(limited["give"]) != bool(limited["receive"]):
        side = "give" if limited["give"] else "receive"
        item = next((row for row in limited[side] if row.get("sale_state") == "ended"), limited[side][0])
        over = item.get("sale_state") == "ended"
        add("supply", side, f"확인된 한정 아이템이 {SIDE_WORDS[side]['side']}에만 있음 ({item['name']}, {item.get('sale_label')})",
            "limited_ended" if over else "limited", item)
    elif not limited["give"]:
        # "Sale ended" is only set against items still on sale. An item without a sale period
        # (야미 상점, 배포) is not comparable, and its route alone is never read as hard to get.
        for side in rows:
            if ended[side] and all(row.get("sale_state") == "on_sale" for row in rows[other[side]]):
                add("supply", side, f"{SIDE_WORDS[side]['side']}에 판매가 끝난 아이템이 있고 반대쪽은 모두 판매 중 "
                                    f"({ended[side][0]['name']})", "ended", ended[side][0])

    wishes = [row.get("wish_count") for row in give + receive]
    if all(isinstance(w, int) for w in wishes) and len({row.get("wish_observed_date") for row in give + receive}) == 1:
        top = {side: max(lines, key=lambda row: row["wish_count"]) for side, lines in rows.items()}
        for side in rows:
            if top[side]["wish_count"] >= DEMAND_MULTIPLIER * max(top[other[side]]["wish_count"], 1):
                add("demand", side, f"{top[side]['name']}의 위시 수가 반대쪽 어느 아이템보다 {DEMAND_MULTIPLIER}배 이상 많음 "
                                    "(같은 날 관측, 묶음 합산 아님)", "sought", top[side])
    return out


def views(analysis):
    """How the eight synthetic views lean on this proposal, seen from the partner's seat."""
    leans = {}
    for row in analysis.get("agent_results") or ():
        chance = row.get("probabilities")
        if chance:
            leans[row["persona_id"]] = chance["accept"] - chance["reject"]
        elif row.get("decision") in ("accept", "reject"):
            leans[row["persona_id"]] = 1.0 if row["decision"] == "accept" else -1.0
    yes = sorted(p for p, lean in leans.items() if lean >= LEAN_MARGIN)
    no = sorted(p for p, lean in leans.items() if lean <= -LEAN_MARGIN)
    overall = analysis.get("assessment")
    if overall == "unfavorable":
        state = "hesitant"                      # most lean away, even if a few do not
    elif len(yes) >= MIN_EACH_WAY and len(no) >= MIN_EACH_WAY:
        state = "differ"                        # never called a good trade while views are split
    elif overall == "favorable":
        state = "welcome"
    else:
        state = "unclear"
    return {"state": state, "accept": yes, "reject": no, "leans": {p: round(v, 3) for p, v in leans.items()}}


def read(view, personas=None, personalization=None):
    """What the analysis means for this proposal, as one thing to say. None without a model.

    A difference between the two sides is only given as a reason when it is a fact in the data
    and the views that look at that difference first lean the way the fact points (the partner
    receives what the player sends, so more on the sending side should read as "accept" there).
    That is a consistency check between persona definitions and model outputs, not a feature
    attribution of the model.
    """
    analysis = view["analysis"]
    if view["mode"]["kind"] != "model" or analysis.get("rule_conflicts") or not analysis.get("agent_results"):
        return None
    seen = views(analysis)
    camp = camps(personas)
    found = contrasts(view["comparison"]["give"], view["comparison"]["receive"])
    for contrast in found:
        members = sorted(p for p, dimension in camp.items() if dimension == contrast["dimension"] and p in seen["leans"])
        lean = sum(seen["leans"][p] for p in members) / len(members) if members else None
        contrast.update(camp=members, camp_lean=None if lean is None else round(lean, 3),
                        backed=lean is not None and (lean >= LEAN_MARGIN if contrast["side"] == "give"
                                                     else lean <= -LEAN_MARGIN))
    backed = sorted((c for c in found if c["backed"]), key=lambda c: -abs(c["camp_lean"]))
    sent = next((c for c in backed if c["side"] == "give"), None)        # the player sends more of it
    got = next((c for c in backed if c["side"] == "receive"), None)      # the player receives more of it
    gives = [c for c in found if c["side"] == "give"]
    gets = [c for c in found if c["side"] == "receive"]
    player_side = (personalization or {}).get("assessment")             # the same views from the player's seat
    state, used = seen["state"], []
    if state == "differ":
        kind, used = ("tension", [sent, got]) if sent and got else ("reason", [got or sent]) if got or sent else ("differ", [])
    elif state == "hesitant":
        kind, used = ("hesitant_reason", [got]) if got else ("hesitant", [])
    elif gives and not gets:
        # Nothing in the way, but every difference is on the side the player sends. That is a
        # plain fact about the items and claims nothing about views, so it needs no backing.
        kind, used = "heads_up", [sent or gives[0]]
    elif state == "welcome" and player_side in (None, "favorable"):
        kind = "welcome"                         # both seats, or it would be one-sided praise
    elif gives and gets:
        kind, used = "both_ways", [sent or gives[0], got or gets[0]]     # the two facts side by side, no more
    else:
        kind = None
    for contrast in found:
        contrast["spoken"] = any(contrast is c for c in used)

    def fill(template):
        first, last = (used + used)[:2] if used else ({}, {})
        return (template.replace("{but}", first.get("but", "")).replace("{so}", last.get("so", ""))
                .replace("{plain}", last.get("plain", "")))

    def named(contrast):       # the item behind a difference, when naming it adds something
        if contrast["what"] and (contrast["dimension"] == "supply" or not contrast["single"]):
            return render(DETAIL[contrast["what"]], item=_quote(contrast["item"]))

    aside = lines = None
    if kind:
        aside, lines = INSIGHT[kind]
        aside = fill(aside) if aside else HESITANT_ASIDE
        lines = [fill(line) for line in lines] if lines else None       # None: the topic's own variants
    # For "조금 더 알려 줘": the items behind what was said and the differences left unsaid ("said"),
    # or the whole point when the buddy talked about something else ("unsaid").
    items_behind = [named(c) for c in used if named(c)]
    others = [named(c) or c["plain"] for c in found if not c["spoken"]]
    point = [lines[0]] if kind in ("tension", "both_ways") else [c["plain"] for c in used if not named(c)]
    verdict = [SHORT[INSIGHT_TOPIC[kind]]] if INSIGHT_TOPIC.get(kind, "balance") != "balance" else []
    more = {"said": items_behind + others, "unsaid": point + items_behind + verdict + others,
            "split_said": point + items_behind + others}
    names = {"differ": "엇갈림", "welcome": "대체로 수락 방향", "hesitant": "대체로 거절 방향", "unclear": "뚜렷하지 않음"}
    reason = (f"가상 성향 8개 중 수락 쪽 {len(seen['accept'])}개, 거절 쪽 {len(seen['reject'])}개({names[state]}). "
              + (" ".join(f"{DIMENSION_LABEL[c['dimension']]}: {c['fact']}." for c in used) + " " if used else "")
              + "실제 상대의 응답 예측이 아니라 ‘생각이 다를 수 있다’는 정도로만 말합니다.")
    return {"kind": kind, "topic": INSIGHT_TOPIC.get(kind), "aside": aside, "lines": lines, "more": more,
            "reason": reason, "views": {**seen, "player_side": player_side, "margin": LEAN_MARGIN},
            "contrasts": [{k: c[k] for k in ("dimension", "side", "fact", "camp", "camp_lean", "backed", "spoken")}
                          for c in found]}


def _kind_word(rows):
    """"나무" for a tree and so on; "아이템" when the items differ or the category reads oddly."""
    words = {(row.get("category") or "").split(" - ")[-1] for row in rows}
    word = words.pop() if len(words) == 1 else ""
    return word if word in KIND_WORDS else "아이템"


def collect(view, partner, viewer, items, reading=None):
    """Every topic that applies to this proposal, most important first. `reading` is `read()`'s
    result; without one (no model) only the deterministic observations are listed."""
    nick = partner["nickname"]
    official, personal = view["official"], view["personal"]
    give, receive = view["comparison"]["give"], view["comparison"]["receive"]
    name = {row["item_id"]: row["name"] for row in give + receive}
    out = []

    fails = [c for c in official["checks"] if c["status"] == "fail"]
    if fails:
        out.append(_official_candidate(fails, nick))

    for check in (c for c in personal["checks"] if c["status"] == "fail"):
        kind, extension, values = _rule_values(check, items)
        excepted = bool(extension and extension.get("unless_wishlist"))
        table = REQUIRED_EXCEPTION if excepted else REQUIRED_LINES
        line = table.get(kind, table["other"])
        if not excepted and len(give) > 1:
            line = REQUIRED_SOME.get(kind, line)
        out.append({"topic": "required_conflict", "lines": [line],
                    "values": {"nick": nick, **values}, "evidence": [check["id"]], "kind": kind,
                    "rule_id": check["details"]["rule_id"], "aside_pool": REQUIRED_ASIDES,
                    "reason": f"필수 마이룰 {check['details']['rule_id']}({kind}) 위반: 규칙 검사기가 fail로 확정했습니다."})

    unknown = [c for c in official["checks"] if c["status"] == "unknown"]
    if unknown:
        first = unknown[0]
        lines = OFFICIAL_UNKNOWN.get(first["code"]) or ["게임에서 한 번 더 확인이 필요한 조건이 있어요."]
        out.append({"topic": "official_unknown", "lines": lines, "values": {"nick": nick},
                    "evidence": [c["id"] for c in unknown],
                    "reason": f"공식 조건 unknown {len(unknown)}건: 확인이 필요합니다."})

    theirs = set(partner["wishlist"]["item_ids"] or ())
    mine = set(viewer["wishlist"]["item_ids"] or ())
    wanted_by_them = [row["item_id"] for row in give if row["item_id"] in theirs]
    wanted_by_me = [row["item_id"] for row in receive if row["item_id"] in mine]
    all_theirs = bool(wanted_by_them) and len(wanted_by_them) == len(give)
    all_mine = bool(wanted_by_me) and len(wanted_by_me) == len(receive)
    if all_theirs and all_mine:
        out.append({"topic": "mutual_wish", "values": {"nick": nick, "item": _quote(name[wanted_by_them[0]])},
                    "evidence": ["wishlist.counterparty", "wishlist.user"],
                    "reason": "보내는 아이템은 모두 상대 위시리스트에, 받는 아이템은 모두 내 위시리스트에 있습니다."})
    else:
        if wanted_by_them:
            out.append({"topic": "partner_wish" if all_theirs else "partner_wish_some",
                        "values": {"nick": nick, "item": _quote(name[wanted_by_them[0]]), "kind": _kind_word(give)},
                        "evidence": ["wishlist.counterparty"],
                        "reason": f"보내는 아이템 {len(wanted_by_them)}/{len(give)}종이 상대 위시리스트에 있습니다."})
        if wanted_by_me:
            out.append({"topic": "my_wish", "values": {"nick": nick, "item": _quote(name[wanted_by_me[0]])},
                        "evidence": ["wishlist.user"],
                        "reason": f"받는 아이템 {len(wanted_by_me)}/{len(receive)}종이 내 위시리스트에 있습니다."})

    for check in personal["checks"]:
        details = check["details"]
        if check["status"] == "unknown" and details.get("wishlist_ambiguous"):
            entry = next((e["name"] for e in partner["wishlist"]["entries"] if e["status"] == "ambiguous"
                          and any(row["item_id"] in e["candidates"] for row in give)), "")
            out.append({"topic": "wishlist_ambiguous", "values": {"nick": nick, "entry": entry},
                        "evidence": [check["id"]],
                        "reason": "위시리스트의 모호한 이름이 보내는 아이템의 후보라서 확정하지 않았습니다."})
    for check in (c for c in personal["checks"] if c["status"] == "preference_mismatch"):
        kind, _, values = _rule_values(check, items)
        out.append({"topic": "preferred_mismatch", "kind": kind, "values": {"nick": nick, **values},
                    "lines": PREFERRED_LINES.get(kind, PREFERRED_LINES["other"]),
                    "aside": PREFERRED_ASIDES.get(kind, PREFERRED_ASIDES["other"]),
                    "short": PREFERRED_ASIDES.get(kind, PREFERRED_ASIDES["other"]).replace("다만 ", ""),
                    "evidence": [check["id"]], "rule_id": details["rule_id"],
                    "reason": f"선호 마이룰 {details['rule_id']}({kind})과 다릅니다. 필수는 아닙니다."})
    for check in personal["checks"]:
        details = check["details"]
        if check["status"] != "unknown" or details.get("wishlist_ambiguous"):
            continue
        if check["code"] == "rules_not_reported":
            out.append({"topic": "rules_unknown", "values": {"nick": nick}, "evidence": [check["id"]],
                        "reason": "프로필 출처가 마이룰을 주지 않았습니다. 규칙 없음으로 보지 않습니다."})
        elif check["code"] == "unparsed" and not details.get("extension"):
            out.append({"topic": "unparsed_rule", "values": {"nick": nick, "text": details.get("profile_text") or ""},
                        "evidence": [check["id"]], "rule_id": details["rule_id"],
                        "reason": f"마이룰 {details['rule_id']}은(는) 해석하지 못해 미확인으로 남겼습니다."})

    rules = (view["trade_request"]["engine_request"].get("counterparty") or {}).get("rules")
    if not theirs and rules == [] and not out:
        out.append({"topic": "info_scarce", "values": {"nick": nick}, "evidence": ["input.counterparty"],
                    "reason": "상대 위시리스트와 마이룰이 모두 비어 있습니다."})

    if reading is None:      # no model: the comparison's own cautions, as plain observations
        for signal in view["comparison"]["signals"]:
            if signal["level"] == "caution" and signal["code"] in ("give_higher_rarity", "give_higher_wish"):
                out.append({"topic": signal["code"], "values": {"nick": nick}, "evidence": [signal["id"]],
                            "reason": f"비교 관측 {signal['code']} (caution)."})
    elif reading["kind"] or reading["more"]["unsaid"]:
        # The differences are read together with the eight views, for 1:1 and bundles alike.
        # With nothing to say out loud ("side_facts") they only wait for "조금 더 알려 줘".
        out.append({"topic": reading["topic"] or "side_facts", "values": {"nick": nick}, "reading": reading,
                    "lines": reading["lines"], "silent": reading["kind"] is None,
                    "evidence": ["model.analysis", "comparison"], "reason": reading["reason"]})
    out.append({"topic": "all_clear", "values": {"nick": nick}, "evidence": [],
                "reason": "따로 짚을 점이 없을 때의 가벼운 반응입니다."})
    return out


def taste_hint(personalization, feedback):
    """Whether the buddy may mention the player's taste. Needs the player's own answers."""
    likes = sum(1 for f in feedback if f["answer"] == "like" and f["updated"])
    dislikes = sum(1 for f in feedback if f["answer"] == "dislike" and f["updated"])
    result = {"answers": likes + dislikes, "likes": likes, "dislikes": dislikes, "hint": None,
              "reason": "취향을 언급하지 않습니다."}
    if not personalization or not personalization.get("eligible"):
        result["reason"] = "개인화 모델이 없거나 학습 대상이 아닌 제안입니다."
    elif likes + dislikes < MIN_TASTE_ANSWERS:
        result["reason"] = f"명시적 응답이 {likes + dislikes}건뿐입니다(기준 {MIN_TASTE_ANSWERS}건)."
    elif personalization["assessment"] == "favorable" and likes >= MIN_SAME_DIRECTION:
        result.update(hint="like", reason="개인화 관점이 긍정 방향이고 ‘마음에 들어요’ 응답이 충분합니다. 단정하지 않고 되묻습니다.")
    elif personalization["assessment"] == "unfavorable" and dislikes >= MIN_SAME_DIRECTION:
        result.update(hint="dislike", reason="개인화 관점이 부정 방향이고 ‘취향이 아니에요’ 응답이 충분합니다. 단정하지 않고 되묻습니다.")
    else:
        result["reason"] = "개인화 관점이 뚜렷하지 않거나 같은 방향의 응답이 부족합니다."
    return result


def advise(view, partner, viewer, items, *, seed, personalization=None, feedback=(), told_unparsed=False,
           personas=None):
    """-> (what the general screen gets, trace for the technical demo mode)."""
    reading = read(view, personas, personalization)
    candidates = collect(view, partner, viewer, items, reading)
    nick = partner["nickname"]
    sayable = [c for c in candidates if not c.get("silent")]
    if told_unparsed:           # already said once for this partner: keep it for "tell me more"
        first = next((c for c in sayable if c["topic"] != "unparsed_rule"), sayable[0])
    else:
        first = sayable[0]
    topic = first["topic"]
    tone, mood = TOPIC_STYLE[topic]
    variants = [first["lines"]] if first.get("lines") else TOPIC_LINES[topic]
    lines, variant = _pick(variants, seed, topic)
    lines = list(lines)
    taste = taste_hint(personalization, feedback)
    rest = [c for c in candidates if c is not first]
    mismatch = next((c for c in rest if c["topic"] == "preferred_mismatch"), None)
    unparsed = next((c for c in rest if c["topic"] == "unparsed_rule"), None)
    insight = next((c for c in candidates if c.get("reading") and not c["silent"]), None)
    kind = insight["reading"]["kind"] if insight else None
    split = kind in ("tension", "reason", "differ")
    hook = topic in OPENERS     # an opener gives up its own second sentence for something to add
    room = hook or len(lines) == 1
    aside, aside_source, told_insight = None, None, None      # told_insight: "all" / "split" (only that views differ)
    if "aside_pool" in first:
        if len(lines) == 1:
            aside, _ = _pick(first["aside_pool"], seed, "aside")
            aside_source = "required_conflict"
    elif room and tone == "good" and mismatch:
        aside, aside_source = mismatch["aside"], "preferred_mismatch"
    elif room and tone in ("good", "calm") and unparsed and not told_unparsed:
        aside, aside_source = UNPARSED_ASIDE, "unparsed_rule"
    elif split and taste["hint"] and (hook or insight is first):
        # Views differ and the player has told us enough: put the point to them, as a question.
        aside, aside_source, told_insight = TASTE_SPLIT_ASIDES[taste["hint"]], f"taste_{taste['hint']}", "split"
    elif (hook and kind in (REASONED if topic == "info_scarce" else CAUTIOUS)
          and not (kind in ("heads_up", "both_ways") and taste["hint"] == "like")):
        # (a player who keeps liking such trades is asked about that instead of being reminded)
        aside, aside_source, told_insight = insight["reading"]["aside"], insight["topic"], "all"
        if topic == "info_scarce":                  # not a cheer to set a "다만" against
            aside = aside.removeprefix("다만 ")
    elif room and tone in ("good", "calm") and taste["hint"]:
        aside, aside_source = TASTE_ASIDES[taste["hint"]], f"taste_{taste['hint']}"
    elif hook and kind == "welcome" and len(lines) == 1:
        aside, aside_source, told_insight = insight["reading"]["aside"], insight["topic"], "all"
    if insight is first:
        told_insight = "all"
    if aside:
        lines = lines[:1] + [aside]
    if hook and kind in CAUTIOUS:
        tone, mood = "calm", "curious"              # with a point to think over, the opener is not a cheer
    values = {"player": PLAYER, **first["values"]}
    spoken = [render(line, **values) for line in lines]

    more = []
    if first.get("extra"):
        more.append(render(SHORT["more_official"], count=first["extra"], **values))
    for candidate in candidates:
        if candidate["topic"] in ("all_clear", "official_fail"):
            continue
        if candidate.get("reading"):
            templates = candidate["reading"]["more"][{"all": "said", "split": "split_said"}.get(told_insight, "unsaid")]
        elif candidate is first or (candidate["topic"] == aside_source and candidate["topic"] != "unparsed_rule"):
            continue
        else:
            templates = [candidate.get("short") or SHORT.get(candidate["topic"]) or candidate["lines"][0]]
        for template in templates:
            line = render(template, **{"player": PLAYER, **candidate["values"]})
            if line not in more and line not in spoken:
                more.append(line)
    for check in view["personal"]["checks"]:
        if check["details"].get("exception_applied"):
            more.append(render(SHORT["exception"], nick=nick))
    postage = next((c for c in view["official"]["checks"] if c["code"] == "postage" and c["scope"] == "user"), None)
    if postage and not any(c["topic"] == "official_fail" for c in candidates):
        more.append(render(SHORT["postage"], gp=postage["details"]["required_gp"]))
    more = more[:5]

    # Only the my-rule sentences the buddy is talking about right now are pointed at.
    highlight_rules = [c["rule_id"] for c in candidates if c.get("rule_id")
                       and (c is first or c["topic"] == aside_source)]
    said_unparsed = topic == "unparsed_rule" or aside_source == "unparsed_rule"
    public = {"name": character.CONFIG["name"], "mood": mood, **MOODS[mood], "tone": tone, "topic": topic,
              "lines": spoken, "more": more, "highlight_rules": highlight_rules}
    insight_trace = None
    if reading:
        insight_trace = {"kind": reading["kind"], "views": reading["views"], "contrasts": reading["contrasts"],
                         "said": {"all": "대사에 담음", "split": "취향 질문과 함께 ‘생각이 갈릴 만하다’까지만 담음"}.get(
                             told_insight, "요청 시에만(‘조금 더 알려 줘’)" if reading["kind"] or reading["more"]["unsaid"]
                             else "따로 말할 것이 없음"),
                         "note": "차이는 데이터의 사실이고, 그 차이를 가장 먼저 보는 성향의 모델 출력이 같은 방향일 때만 "
                                 "이유로 말합니다. 성향 정의와 출력의 일치 확인이며 모델 내부 기여도 계산이 아닙니다."}
    trace = {"chosen": topic, "tone": tone, "mood": mood, "variant": variant, "variant_count": len(variants),
             "aside": aside_source, "said_unparsed": said_unparsed, "taste": taste, "reading": insight_trace,
             "can_send": not any(c.get("blocks_send") for c in candidates),
             "policy": "공식 조건·필수 마이룰 위반을 가장 먼저 말합니다. 그 밖에는 위시리스트 같은 한 가지 사실에서 멈추지 않고, "
                       "분석이 뜻하는 바(양쪽의 차이와 관점에 따른 엇갈림)를 한 문장으로 덧붙여 최대 두 문장으로 말합니다. "
                       "덧붙일 근거가 없으면 가벼운 반응만 하고, 나머지는 ‘조금 더 알려 줘’를 눌렀을 때만 보여 줍니다.",
             "candidates": [{"rank": i + 1, "topic": c["topic"], "reason": c["reason"], "evidence": c["evidence"],
                             "spoken": c is first, "added": bool(aside) and c is not first and c["topic"] == aside_source,
                             "skipped": told_unparsed and c["topic"] == "unparsed_rule" and c is not first}
                            for i, c in enumerate(candidates)]}
    return public, trace


def stance(view):
    """How the buddy felt about the proposal before the result: good / plain / care / conflict."""
    analysis = view["analysis"]
    if analysis["rule_conflicts"] or view["personal"]["status"] == "required_mismatch":
        return "conflict"
    if view["mode"]["kind"] == "model" and analysis["assessment"] == "favorable":
        return "good"
    if view["mode"]["kind"] == "model" and analysis["assessment"] == "unfavorable":
        return "care"
    return "plain"


def sent_line(view, nick):
    key = "conflict" if view["personal"]["status"] == "required_mismatch" else "plain"
    return {**_say("waiting", SEND_LINES[key], nick=nick), "topic": f"sent_{key}"}


def result_line(result, view, nick):
    feeling = stance(view)
    mood, lines = RESULT_LINES.get((result, feeling)) or RESULT_LINES[(result, "any")]
    return {**_say(mood, lines, nick=nick), "topic": f"{result}_{feeling}",
            "trace": {"result": result, "stance_before": feeling,
                      "note": "결과와 그 전의 판단 방향을 함께 보고 감정 반응을 고릅니다. 취향 학습과는 별개입니다."}}


# ---- preference question --------------------------------------------------
def ask_policy(*, eligible, enabled, already_answered, answers, sends_since_ask, asked_before):
    """Whether to ask "집사님은 이번 교환이 마음에 드세요?" after this request was sent."""
    gap = 1 if answers < EARLY_ANSWERS else 2
    if not enabled:
        return False, "개인화 모델이 연결되지 않았습니다."
    if not eligible:
        return False, "공식 조건 미충족 또는 필수 마이룰 위반 제안은 취향 학습에서 제외합니다."
    if already_answered:
        return False, "같은 교환 구성에 대해서는 이미 답을 들었습니다."
    if asked_before and sends_since_ask < gap:
        return False, f"질문이 잦지 않도록 신청 {gap}번을 건너뜁니다({sends_since_ask}/{gap})."
    return True, "학습 가능한 제안이고 질문 간격도 충분합니다."


def ask_line(seed):
    line, _ = _pick(ASK_LINES, seed, "ask")
    return {**_say("curious", [line]), "topic": "ask_preference",
            "options": [{"id": key, "label": label} for key, label in ASK_OPTIONS]}


def answer_line(answer, updated):
    lines = ANSWER_LINES.get((answer, bool(updated))) or ANSWER_LINES[("unsure", False)]
    return {**_say("happy" if answer == "like" else "calm", lines), "topic": f"answer_{answer}"}


def stale_answer_line():
    return {**_say("calm", ANSWER_LINES["stale"]), "topic": "answer_stale"}


def more_empty():
    return list(MORE_EMPTY)


def all_templates():
    """Every sentence the buddy can say, unfilled. For the wording tests."""
    lines = []
    for _, group in STATIC.values():
        lines += group
    for table in (OFFICIAL_LINES, OFFICIAL_UNKNOWN, PREFERRED_LINES):
        for group in table.values():
            lines += group
    for table in (REQUIRED_LINES, REQUIRED_SOME, REQUIRED_EXCEPTION, PREFERRED_ASIDES, SHORT, TASTE_ASIDES):
        lines += list(table.values())
    for variants in TOPIC_LINES.values():
        for group in variants:
            lines += group
    for value in ANSWER_LINES.values():
        lines += value
    for group in SEND_LINES.values():
        lines += group
    for _, group in list(RESULT_LINES.values()) + list(INTRO_LINES.values()):
        lines += group
    lines += REQUIRED_ASIDES + [UNPARSED_ASIDE, HESITANT_ASIDE] + MORE_EMPTY + ASK_LINES
    lines += [label for _, label in ASK_OPTIONS]
    return lines + insight_templates()


def insight_templates():
    """Every sentence `read()` can put together, written out."""
    def clauses(side):
        out = [("rarity", _clause("rarity", side))]
        for what in WHAT:
            dimension = "demand" if what == "sought" else "supply"
            out += [(dimension, _clause(dimension, side, what, single)) for single in (False, True)]
        return out

    def fill(template, first, last):
        return template.replace("{but}", first["but"]).replace("{so}", last["so"]).replace("{plain}", last["plain"])

    lines = [SPLIT_ASIDE, SO_VIEWS_DIFFER, INSIGHT["welcome"][0], *INSIGHT["differ"][1],
             *DETAIL.values(), *TASTE_SPLIT_ASIDES.values()]
    for side in SIDE_WORDS:
        for _, clause in clauses(side):
            for kind in ("reason", "hesitant_reason", "heads_up"):
                aside, lead = INSIGHT[kind]
                lines += [fill(line, clause, clause) for line in [aside, aside.removeprefix("다만 "), *lead]]
    for sent_dimension, sent in clauses("give"):
        for got_dimension, got in clauses("receive"):
            if sent_dimension != got_dimension:
                for kind in ("tension", "both_ways"):
                    aside, lead = INSIGHT[kind]
                    lines += [fill(line, sent, got) for line in [aside, *lead]]
    return sorted(set(lines))
