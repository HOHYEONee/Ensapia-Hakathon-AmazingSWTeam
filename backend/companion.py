"""The in-game buddy: what the helper character says in the general (player) mode.

The pipeline thinks in checks, rules and model outputs; the buddy talks like a friend.
For one proposal it says at most two short sentences about the single most important
point, and stays light when nothing is wrong. Everything else waits until the player
asks for more. Lines are situation templates: no LLM, no network.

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
from .catalog import ROUTE_LABEL, SALE_LABEL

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
    "partner_wish": [["{item}{은는} {nick}님이 찾고 있던 아이템이에요!"],
                     ["와, {nick}님 위시리스트에 {item}{이가} 있었어요!"]],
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
    "styles_positive": ("good", "happy"), "styles_mixed": ("calm", "calm"),
    "styles_hesitant": ("calm", "curious"), "all_clear": ("calm", "calm"),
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
            pairs = {"은는": ("은", "는"), "이가": ("이", "가"), "을를": ("을", "를"), "과와": ("과", "와")}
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


def collect(view, partner, viewer, items):
    """Every topic that applies to this proposal, most important first."""
    nick = partner["nickname"]
    official, personal, analysis = view["official"], view["personal"], view["analysis"]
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
                        "values": {"nick": nick, "item": _quote(name[wanted_by_them[0]])},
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

    for signal in view["comparison"]["signals"]:
        if signal["level"] == "caution" and signal["code"] in ("give_higher_rarity", "give_higher_wish"):
            out.append({"topic": signal["code"], "values": {"nick": nick}, "evidence": [signal["id"]],
                        "reason": f"비교 관측 {signal['code']} (caution)."})

    if view["mode"]["kind"] == "model" and not analysis["rule_conflicts"]:
        lean = {"favorable": "styles_positive", "neutral": "styles_mixed", "unfavorable": "styles_hesitant"}
        topic = lean.get(analysis["assessment"])
        if topic:
            out.append({"topic": topic, "values": {"nick": nick}, "evidence": ["model.analysis"],
                        "reason": f"합성 교환 성향 집계가 {analysis['assessment']} 방향입니다. "
                                  "실제 상대의 응답 예측이 아니라서 ‘집사님마다 생각이 다를 수 있다’는 정도로만 말합니다."})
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


def advise(view, partner, viewer, items, *, seed, personalization=None, feedback=(), told_unparsed=False):
    """-> (what the general screen gets, trace for the technical demo mode)."""
    candidates = collect(view, partner, viewer, items)
    nick = partner["nickname"]
    if told_unparsed:           # already said once for this partner: keep it for "tell me more"
        first = next((c for c in candidates if c["topic"] != "unparsed_rule"), candidates[0])
    else:
        first = candidates[0]
    topic = first["topic"]
    tone, mood = TOPIC_STYLE[topic]
    variants = [first["lines"]] if "lines" in first else TOPIC_LINES[topic]
    lines, variant = _pick(variants, seed, topic)
    lines = list(lines)
    aside, aside_source = None, None
    taste = taste_hint(personalization, feedback)
    if len(lines) == 1:
        rest = [c for c in candidates if c is not first]
        mismatch = next((c for c in rest if c["topic"] == "preferred_mismatch"), None)
        unparsed = next((c for c in rest if c["topic"] == "unparsed_rule"), None)
        if "aside_pool" in first:
            aside, _ = _pick(first["aside_pool"], seed, "aside")
            aside_source = "required_conflict"
        elif tone == "good" and mismatch:
            aside, aside_source = mismatch["aside"], "preferred_mismatch"
        elif tone in ("good", "calm") and unparsed and not told_unparsed:
            aside, aside_source = UNPARSED_ASIDE, "unparsed_rule"
        elif tone == "good" and any(c["topic"] == "styles_hesitant" for c in rest):
            aside, aside_source = HESITANT_ASIDE, "styles_hesitant"
        elif tone in ("good", "calm") and taste["hint"]:
            aside, aside_source = TASTE_ASIDES[taste["hint"]], f"taste_{taste['hint']}"
        if aside:
            lines.append(aside)
    values = {"player": PLAYER, **first["values"]}
    spoken = [render(line, **values) for line in lines]

    more = []
    if first.get("extra"):
        more.append(render(SHORT["more_official"], count=first["extra"], **values))
    for candidate in candidates:
        if candidate is first or candidate["topic"] in ("all_clear", "official_fail"):
            continue
        if candidate["topic"] == aside_source and candidate["topic"] != "unparsed_rule":
            continue
        template = candidate.get("short") or SHORT.get(candidate["topic"]) or candidate["lines"][0]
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
    trace = {"chosen": topic, "tone": tone, "mood": mood, "variant": variant, "variant_count": len(variants),
             "aside": aside_source, "said_unparsed": said_unparsed, "taste": taste,
             "can_send": not any(c.get("blocks_send") for c in candidates),
             "policy": "가장 중요한 한 가지만 최대 두 문장으로 말합니다. 나머지는 ‘더 알려 줘’를 눌렀을 때만 보여 줍니다.",
             "candidates": [{"rank": i + 1, "topic": c["topic"], "reason": c["reason"], "evidence": c["evidence"],
                             "spoken": c is first, "skipped": told_unparsed and c["topic"] == "unparsed_rule" and c is not first}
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
    return lines
