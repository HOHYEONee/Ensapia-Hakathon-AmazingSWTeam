"""Natural-language my-rule (마이룰) reader. Rule-based: no LLM, no network, deterministic.

A player writes their trade rules as free text on their profile. This module turns that
text into

  * contract rules (`personal_rule` in contracts/schemas/request_payload.json), and
  * service-level *extensions* for wording the contract v1.1 cannot express
    ("나무는 나무끼리", "야미템은 안 받아요", "단, 위시템이면 상관없어요").

The contract is not changed. An extended rule travels in the contract as `unparsed`
(so the trained model sees exactly what it saw in training) and is evaluated by
backend/checks.py from the extension entry.

Safety rules, each covered by tests:
  - A rule is made only when a whole piece of a sentence is a wording listed here. Seeing
    a topic word is not enough: "위시템은 안 받아요" is not "위시템만 받아요", and
    "레어도가 다르면 좋아요" is not "같은 레어도끼리". Wording the contract has no rule
    for stays 미확인.
  - A clause that is not confidently understood stays 미확인 (`unparsed`). It is never
    dropped and never read as "no rule"; a half-understood sentence keeps its other half.
  - Required and preferred are told apart from wording cues ("꼭", "가급적", "우선").
  - Permissive wording ("레어도는 상관없어요") yields no constraint and is reported as such.
    Said next to a rule about the same thing, it turns that rule into a preference.
  - A rule with an exception that cannot be evaluated, or contradicted by a sentence that
    widens what is accepted, is downgraded to 미확인 instead of being enforced.
  - Sentences about what the writer GIVES ("…만 드려요") are not rules about what they receive.
"""
import re
import unicodedata

MAX_TEXT = 2000

# ---- vocabulary -----------------------------------------------------------------------
# Every pattern below is matched against one piece of a sentence with spaces removed and
# letters lower-cased, and always against the WHOLE piece (re.fullmatch). A topic word
# alone never makes a rule: the wording around it has to be one of the forms listed here.
RARITY = r"(?:레어도|레어리티|희귀도|등급|레어)"
QUANTITY = r"(?:수량|개수|갯수)"
RATIO = r"(?:1:1|1대1|일대일|1=1)"
WISH = r"(?:위시템|위시리스트|위시아이템|위시품|위시|wish)"
WISH_COUNT = r"(?:위시(?:수|카운트|숫자|갯수|개수)|차이|격차|갭|비슷|높은|낮은|많은|적은|이상|이하|이내|미만|초과)"

P = r"(?:은|는|이|가|을|를|도|로|으로|의)?"             # any particle
TP = r"(?:은|는|이|가|을|를|로|으로)?"                  # a particle that adds no meaning ("도" does)
HARD_CUE = r"(?:꼭|반드시|무조건|필수로|필히)"
SOFT_CUE = r"(?:가급적(?:이면)?|되도록(?:이면)?|웬만하면|가능하면|가능한한|될수있으면|주로|대체로|보통은?|기본적으로|이왕이면)"
CUE = rf"({HARD_CUE}|{SOFT_CUE})?"                       # the only capturing group besides numbers: see _cue()
LEAD = rf"(?:(?:교환|거래)(?:은|는|시|시에는|할때|할때는)?)?{CUE}"
TRADE = r"(?:(?:교환|거래)(?:을|를|은|는|만)?)?"
DO = r"(?:해요|해용|합니다|할게요|하고있어요|해주세요|해주셔요|원해요|원합니다|해|함|하)"
PLEASE = r"(?:부탁(?:드려요|드립니다|드릴게요|드려용|해요|합니다)?|주세요|주셔요)"
BE = r"(?:이에요|예요|에요|입니다|이요|요|이|임)"
TAKE = r"(?:받아요|받습니다|받을게요|받고있어요|받음|받|구해요|구합니다|찾아요|찾습니다)"
ACCEPT = rf"{TRADE}(?:{DO}|{PLEASE}|{BE}|가능(?:해요|합니다)?|돼요|됩니다)?"
RECEIVE = rf"(?:{TAKE}|{ACCEPT})"                        # never a giving verb: "…만 드려요" is about what they give
MUST = r"(?:이|가|은|는)?필수(?:예요|에요|입니다)?"
GLAD = r"(?:좋아요|좋겠어요|좋겠습니다|좋습니다|좋을것같아요|감사해요|감사합니다|감사하겠습니다|기뻐요)"
PREFER = (rf"(?:(?:이|가|은|는|을|를|로|으로)?(?:우선|선호|위주|권장)(?:으로|로)?(?:{TRADE}(?:{DO}|{PLEASE}|{BE})|{TAKE})?"
          rf"|(?:이면|면|라면|이라면|으로|로|주시면)?(?:더)?(?:{GLAD}|좋아해요|좋아합니다)"
          rf"|(?:을|를|은|는|으로|로)?{HARD_CUE}?(?:교환|거래)?(?:하고|받고)싶(?:어요|습니다))")
WELCOME = r"(?:은|는|을|를|도|이면|면)?환영(?:해요|합니다|이에요|입니다)?"
REFUSE = (rf"{TRADE}(?:안받(?:아요|습니다|을게요|음|아)?|받지않(?:아요|습니다|을게요|음)?|못받(?:아요|습니다)?|"
          r"사양(?:해요|합니다|할게요|이에요)?|사절(?:이에요|입니다|해요)?|불가(?:해요|합니다|능해요|능합니다|예요|입니다)?|"
          r"거절(?:해요|합니다|할게요)?|ㄴㄴ|안해요?|안합니다|하지않(?:아요|습니다)|안돼요|안됩니다|안되요|"
          r"금지(?:예요|에요|입니다)?|어려워요|어렵습니다|힘들어요|힘듭니다|죄송(?:해요|합니다))")
# "상관없어요": the writer lifts a constraint. Never turned into a rule.
LIFT = (r"(?:상관(?:이|은|도)?없(?:어요|습니다|음|어)?|상관x|상관안해요|상관하지않아요|무관(?:해요|합니다)?|노상관|"
        r"괜찮(?:아요|습니다|아)?|ㄱㅊ|자유(?:예요|에요|입니다)?|안봐요|안봅니다|안따져요|안따집니다|안가려요|안가립니다|"
        r"가리지않아요|따지지않아요|보지않아요|신경안써요|신경쓰지않아요)")
FINE = (r"(?:돼요|됩니다|되요|되|돼|괜찮(?:아요|습니다|아)?|상관(?:이|은)?없(?:어요|습니다|음|어)?|좋아요|ㄱㅊ|"
        r"가능(?:해요|합니다)?|ok|오케이|무관(?:해요)?|받아요|받습니다|받|환영(?:해요|이에요|합니다)?)")   # after "…어도"
NOT_BE = r"(?:아니에요|아니예요|아닙니다|아님|아녜요|아니야|아니)"
NOT_IF = r"(?:아니면|아닌건|아닌것은|아닌교환은|아니라면)"                 # "…아니면 안 받아요"
NOT_EVEN = r"(?:아니어도|아니여도|아니더라도|아니라도|안해도|하지않아도)"    # "…아니어도 돼요"
UNEQUAL_IF = r"(?:다르면|다른건|다른것은|다른교환은|안맞으면|맞지않으면|틀리면|차이나면|같지않으면)"
UNEQUAL_EVEN = r"(?:달라도|다르더라도|안맞아도|맞지않아도|안맞춰도|맞추지않아도|틀려도|차이나도|같지않아도)"
NO_NEED = r"필요(?:는|가)?없(?:어요|습니다|음|어)?"
NEG_TOPIC = (r"(?:이|가)?(?:아니면|아니라면|아닌(?:것|건|거|템|아이템)(?:은|는)?|외(?:에는|엔|에|는)?|"
             r"이외(?:에는|엔|에|는)?|말고는|빼고는|아니고는)")                 # "X 아니면 / X 외에는 (안 받아요)"
MATCH = r"(?:같게|같아야|같도록|동일하게|동일|맞는것|맞춰서?|맞게|맞추어|똑같이|똑같게)"
JOIN = r"(?:끼리만|끼리|으로만|로만|으로|로|만|것만|것끼리|아이템끼리|템끼리|아이템만|템만|아이템|템|것)?"
AND = r"(?:랑|이랑|와|과|하고|및|·)"
ANDOR = r"(?:랑|이랑|와|과|하고|및|·|나|이나|또는|혹은|든|이든)"
SAME_RARITY = rf"(?:(?:같은|동일한?|똑같은|동)(?:{RARITY}|급)|{RARITY}{TP}{MATCH}|{RARITY}(?:별로|끼리))"
SAME_QUANTITY = rf"(?:{RATIO}|(?:같은|동일한?|똑같은)(?:수량|개수|갯수)|{QUANTITY}{TP}{MATCH}|동수)"
SAMENESS = (("same_rarity", "rarity", RARITY, SAME_RARITY), ("same_quantity", "quantity", QUANTITY, SAME_QUANTITY))

# "단, 위시템이면 (레어도) 상관없어요": the one exception this reader can evaluate.
EXCEPTION = (rf"{WISH}(?:에있는(?:것|거|템|아이템)?|아이템)?(?:이|가)?"
             r"(?:(?:면|이면|라면|이라면|인경우(?:에는|엔)?|일경우(?:에는|엔)?|일때(?:는)?|은|는)"
             rf"(?:(?P<topic>{RARITY}|{QUANTITY}|{RATIO})(?:교환|거래)?(?:은|는|이|가|도)?(?:{UNEQUAL_EVEN}|{NOT_EVEN})?)?"
             rf"(?:(?P<lift>{LIFT})|가능(?:해요|합니다)?|돼요|됩니다|ok|오케이|예외(?:예요|에요|입니다|로해요|로할게요)?)"
             r"|만예외(?:예요|에요|입니다|로해요|로할게요)?)")
NO_EXCEPTION = rf"(?:{WISH}(?:아이템)?(?:도|이어도|여도|라도|이라도|은|는)?)?예외(?:는|가|도)?없(?:어요|습니다|음|이|어)?"
STARTER = r"\s*(?:단|다만|하지만|그치만|대신|근데|그래도)(?=[\s,]|$)[\s,]*"   # on the sentence as written
# Where one sentence holds several statements (matched on the sentence as written).
SPLIT = (r"[,，、]|그리고|이며"
         r"|(?<=[가-힣])(?:지만|는데|은데|인데)(?=\s|$)"
         r"|(?<=상관없)이(?=\s)|(?<=관계없)이(?=\s)|(?<=무관)하게(?=\s)"
         r"|(?<=[받없않같니이되])고(?=\s+(?!싶|있|계))")
GIVING = r"(?<!부탁)(?<!감사)(?<!말씀)(?:드려요|드립니다|드릴게요|드릴수|드림|줘요|줍니다|줄게요|보내요|보냅니다|내놓)"
RESTRICTS_RECEIVED = ("wishlist_only", "only_group", "forbid_group", "forbid_received_item")

# (label, dimension, value, pattern). Dimensions are evaluated by backend/checks.in_group.
GROUPS = (
    ("나무", "category", "island_tree", r"(?:나무|트리)"),
    ("배경", "category", "Island - 배경", r"배경"),
    ("헤어", "category", "Hom - 헤어", r"(?:헤어|머리)"),
    ("의상", "category", "Hom - 의상", r"(?:의상|옷)"),
    ("야미 상점 아이템", "route", "yami", r"야미(?:템|아이템|상점|샵|숍|품)?"),
    ("한정 판매 아이템", "route", "limited", r"(?:한정(?:템|아이템|품|판)?|바자(?:템|아이템)?|너츠(?:템|아이템)?)"),
    ("일반 가챠 아이템", "route", "gacha", r"(?:일반)?가챠(?:템|아이템|산)?"),
    ("배포·특전 아이템", "route", "gift", r"(?:배포(?:템|아이템|품)?|특전(?:템|아이템)?)"),
    ("판매 종료 아이템", "sale", "ended", r"(?:판매종료|판종|종료된|절판|판매끝난)(?:템|아이템|품|가챠|것|거)?"),
    ("판매 중인 아이템", "sale", "on_sale", r"(?:현행|판매중인?|현재판매(?:중인)?)(?:템|아이템|품|가챠|것|거)?"),
    ("SR 아이템", "rarity", "SR", r"(?<![a-z])sr(?:템|아이템|급|등급)?(?![a-z])"),
    ("R 아이템", "rarity", "R", r"(?<![a-z])r(?:템|아이템|급|등급)?(?![a-z])"),
    ("N 아이템", "rarity", "N", r"(?<![a-z])n(?:템|아이템|급|등급)(?![a-z])"),
)

# Anything that hints at a trade condition. A clause with a hint is never filed as a
# harmless note.
HINT = (r"(레어|희귀|등급|수량|개수|갯수|위시|wish|끼리|만받|안받|받지않|사양|사절|불가|금지|나무|트리|배경|헤어|의상|"
        r"야미|한정|바자|너츠|가챠|배포|특전|판매|종료|현행|판종|차이|이내|이하|이상|미만|템|아이템|\d|"
        r"(?<![a-z])(sr|r)(?![a-z]))")
NOTE = (r"(^(안녕|반갑|반가워|잘부탁|감사|고맙|고마워|죄송|미안|실례|편하게|천천히|언제든|환영합니다|환영해요|초보|뉴비|교환처음|"
        r"교환은처음|처음이|늦답|답장|답이늦|무언|인사|좋은하루|즐거운|행복)|집사(예요|에요|입니다)|말걸어|"
        r"메시지(한번)?(주|남겨)|쪽지|노크)")

LABEL = {"same_rarity": "같은 희귀도끼리 교환", "same_quantity": "같은 수량끼리 교환",
         "wishlist_only": "위시리스트 아이템 받기"}
SALE_VALUE_LABEL = {"ended": "판매 종료", "on_sale": "판매 중"}
ROUTE_VALUE_LABEL = {"gacha": "일반 가챠", "limited": "한정 판매", "yami": "야미 상점", "gift": "배포·특전"}
TOPIC_LABEL = {"rarity": "희귀도", "quantity": "수량", "wishlist": "위시리스트"}


def _normalize(text):
    """NFKC (full-width forms), but keep ㄴㄴ / ㅠㅠ style jamo as typed."""
    text = "".join(ch if "㄰" <= ch <= "㆏" else unicodedata.normalize("NFKC", ch) for ch in text)
    return re.sub(r"\s*(↔|⇄|⇔|<->|<=>)\s*", "↔", text)


def _compact(text):
    text = re.sub(r"\s+", "", text.lower())
    return re.sub(r"(?<=\d),(?=\d{3})", "", text)          # 1,000 is one number, not two segments


def split_clauses(text):
    """Sentence-sized pieces, in order. Decimal points and 1:1 survive."""
    text = _normalize(text)
    text = re.sub(r"(?<=\d)\.(?=\d)", "\u0001", text)
    text = re.sub(r"[,\s]+(단|다만|하지만|그치만|대신)(?=[,\s])", r"\n\1", text)   # exception starts its own clause
    parts = re.split(r"[\n\r]+|[.!?~…]+|[ㅠㅜㅎㅋ]{2,}|[/|;()\[\]]|[☀-➿\U0001f300-\U0001faff♪♡♥★☆]+", text)
    out = []
    for part in parts:
        part = part.replace("\u0001", ".").strip(" \t,·-:")
        if re.search(r"[가-힣a-zA-Z0-9]", part):
            out.append(part)
    return out


def _number(text):
    match = re.search(r"(\d+(?:[.,]\d+)*)(천|만|k)?", text)
    if not match:
        return None
    raw = match.group(1)
    value = float(raw.replace(",", "")) if re.fullmatch(r"\d{1,3}(,\d{3})+", raw) else float(raw.replace(",", "."))
    value *= {"천": 1000, "만": 10000, "k": 1000, None: 1}[match.group(2)]
    return int(value) if value == int(value) else None


def _is_filler(seg):
    """A piece that carries no condition of its own: a greeting or a politeness."""
    if re.search(NOTE, seg) and not re.search(HINT, seg):
        return True
    rest = re.sub(r"(부탁|드려요|드립니다|드릴게요|합니다|할게요|해요|해주세요|주세요|교환|원해요|이에요|예요|입니다|으로|로|만|은|는|요)", "", seg)
    return not rest


def _unread_strength(seg):
    """How firm an unread sentence sounds. Shown with it; an unread sentence is never applied."""
    if re.search(HARD_CUE + r"|필수|안받|받지않|안해요|하지않|불가|금지|사절|거절|사양|ㄴㄴ", seg):
        return "required"
    return "preferred" if re.search(SOFT_CUE + r"|우선|선호|위주|환영|좋아|좋겠|좋습니다|권장", seg) else "required"


def _fits(u, *patterns):
    """The first pattern the whole piece matches. Nothing is ever matched in part."""
    for pattern in patterns:
        match = re.fullmatch(pattern, u)
        if match:
            return match
    return None


def _cue(match, fixed=None):
    """Strength said by an adverb in the piece ("꼭", "가급적"); `fixed` is what the wording itself says."""
    for part in match.groups():
        if part and re.fullmatch(SOFT_CUE, part):
            return "preferred"
        if part and re.fullmatch(HARD_CUE, part):
            return "required"
    return fixed


def _rule(kind, strength, topic, **more):
    """`strength` None: nothing in the piece says it; the sentence's cue or "required" decides."""
    return {"kind": kind, "value": None, "topic": topic, "strength": strength, **more}


def _read_plain(u):
    """Pieces that name no topic: a softener, a strength word, or "anything goes"."""
    if _fits(u, rf"{HARD_CUE}?(?:{NOT_EVEN}|{UNEQUAL_EVEN}|없어도|안돼도|어긋나도){FINE}", rf"(?:필수|의무|강제)(?:는|가|까지는)?{NOT_BE}"):
        return "soften", None
    if _fits(u, rf"필수(?:예요|에요|입니다)?|{HARD_CUE}(?:이요|요)?"):
        return "cue", "required"
    if _fits(u, rf"(?:우선|선호|권장)(?:{BE}|해요|합니다)?|{SOFT_CUE}"):
        return "cue", "preferred"
    if _fits(u, rf"(?:아무거나|아무템이나|뭐든지?|무엇이든|어떤것이든|다|전부|모두)(?:다)?(?:{FINE}|받을게요|좋습니다)"):
        return "lift", {"topics": [], "widen": "all"}
    if _fits(u, r"(?:특별한|딱히|따로|별다른|별도의?|다른|그외(?:에는|엔)?|그밖에는?|이외(?:에는|엔)?|나머지)?(?:교환)?"
                r"(?:조건|제한|마이룰|룰|규칙|기준)(?:은|는|이|가|도)?(?:딱히|따로|별로)?없(?:어요|습니다|음|어)?",
             r"자유롭게(?:제안|교환|신청)?(?:해)?(?:주세요|주셔요|부탁드려요|하셔도돼요|해도돼요)",
             rf"(?:나머지|그외|그밖|그밖에|이외)(?:는|은|엔|에는)?(?:{LIFT}|{FINE})"):
        return "lift", {"topics": []}
    return None


def _read_gap(u):
    """"위시" also names the wish *count*. Count wording is never read as a wishlist rule."""
    wish = re.search(WISH, u)
    if not wish or not (re.search(WISH_COUNT, u) or re.search(r"\d", re.sub(RATIO, "", u[wish.end():]))):
        return None
    head = rf"{LEAD}{WISH}(?:수|카운트|숫자|갯수|개수)?(?:의)?(?:차이|격차|갭){TP}"
    amount = r"(?P<n>\d+(?:\.\d+)?)(?P<u>천|만|k)?(?:개)?"
    match = _fits(u, rf"{head}{amount}(?P<b>이내|이하|까지|안쪽|내|미만|밑)(?:으로만|로만|으로|로|만)?{CUE}{RECEIVE}",
                  rf"{head}{amount}(?:보다)?(?P<b>이상|넘|초과)(?:이면|으면|하면|면|시|은|는)?{REFUSE}")   # "5천 이상이면 안 받아요"
    value = _number(match.group("n") + (match.group("u") or "")) if match else None
    if value is not None:
        if match.group("b") in ("미만", "밑", "이상"):
            value = max(0, value - 1)
        return "rules", [_rule("max_wish_gap", _cue(match), "wish_gap", value=value)]
    if _fits(u, rf"{WISH}(?:(?:수|카운트|숫자|갯수|개수)(?:의)?(?:차이|격차|갭)?|(?:의)?(?:차이|격차|갭)){P}{LIFT}"):
        return "lift", {"topics": ["wish_gap"]}
    return "unknown", "위시 수에 대한 조건이지만 기준을 확실하게 읽지 못했어요."


def _read_same(u):
    """Same rarity / same quantity. "같은 레어도끼리" is a rule; "같은 레어도는 안 받아요" and
    "레어도가 다르면 좋아요" are not this rule and match nothing here."""
    deal = r"(?:교환|거래)?"
    for kind, topic, noun, same in SAMENESS:
        match = _fits(u, rf"{LEAD}{same}{JOIN}{CUE}(?:{RECEIVE}|{MUST})")
        if match:
            return "rules", [_rule(kind, "required" if "필수" in u else _cue(match), topic)]
        if _fits(u, rf"{LEAD}{same}{JOIN}{deal}{PREFER}", rf"{LEAD}{noun}{TP}(?:같으면|맞으면|동일하면|맞추면|맞춰주시면)(?:더)?{GLAD}"):
            return "rules", [_rule(kind, "preferred", topic)]
        if _fits(u, rf"{LEAD}(?:{noun}{TP}{UNEQUAL_IF}|{same}{JOIN}{deal}(?:이|가)?{NOT_IF}){REFUSE}"):
            return "rules", [_rule(kind, "required", topic)]      # "다르면 안 받아요": two negatives, one rule
        must = rf"{HARD_CUE}?"                                    # "꼭 … 필요는 없어요" still lifts
        if _fits(u, rf"{noun}{P}{LIFT}", rf"{noun}{P}{must}{UNEQUAL_EVEN}{FINE}", rf"{must}{same}{JOIN}{deal}(?:이|가)?{NOT_EVEN}{FINE}",
                 rf"{must}{same}{JOIN}(?:일|이어야할|로할|할)?{NO_NEED}", rf"{noun}{P}{must}(?:맞출|맞춰줄|같을|따질|볼){NO_NEED}",
                 rf"{same}{JOIN}(?:이|가|은|는)?(?:필수|의무)(?:는|가|까지는)?{NOT_BE}"):
            return "lift", {"topics": [topic]}
    match = _fits(u, rf"{LEAD}(?:{RARITY}{AND}{QUANTITY}|{QUANTITY}{AND}{RARITY}){TP}{MATCH}{CUE}{RECEIVE}")
    if match:                                                       # "레어도랑 수량 맞춰 주세요"
        return "rules", [_rule(kind, _cue(match), topic) for kind, topic, _, _ in SAMENESS]
    if _fits(u, rf"(?:{RARITY}{ANDOR}{QUANTITY}|{QUANTITY}{ANDOR}{RARITY}){P}{LIFT}"):
        return "lift", {"topics": ["rarity", "quantity"]}
    return None


def _read_wishlist(u):
    """Only wording that asks FOR wishlist items makes a rule. "위시템은 안 받아요" has no
    counterpart in the contract and stays unread."""
    listed = rf"{WISH}(?:에있는(?:것|거|템|아이템)?)?"
    match = _fits(u, rf"{LEAD}{listed}만{CUE}{RECEIVE}")
    if match:
        return "rules", [_rule("wishlist_only", _cue(match, "required"), "wishlist")]
    if _fits(u, rf"{LEAD}{listed}{NEG_TOPIC}{REFUSE}", rf"{LEAD}{WISH}에없는(?:것|건|거|템|아이템)(?:은|는)?{REFUSE}"):
        return "rules", [_rule("wishlist_only", "required", "wishlist")]
    if _fits(u, rf"{LEAD}{listed}(?:{PREFER}|{WELCOME})"):
        return "rules", [_rule("wishlist_only", "preferred", "wishlist")]
    match = _fits(u, rf"{LEAD}{listed}{TP}{CUE}(?:{TAKE}|{PLEASE}|원해요|원합니다|참고(?:{DO}|{PLEASE}|바랍니다)?|봐주세요|확인(?:{DO}|{PLEASE}))")
    if match:        # "위시리스트 참고해 주세요" points at the list; it does not refuse anything else
        return "rules", [_rule("wishlist_only", "required" if _cue(match) == "required" else "preferred", "wishlist")]
    if _fits(u, rf"{listed}(?:이|가)?(?:{NOT_EVEN}|말고도|외에도|이외에도|아닌(?:것|거|템|아이템)도){FINE}", rf"{listed}{P}{LIFT}",
             rf"{listed}만받는(?:건|것은|거|거는){NOT_BE}", rf"{listed}{TP}(?:우선|필수|위주)(?:은|는|이|가)?{NOT_BE}",
             rf"{listed}(?:말고|외에|이외에)(?:다른)?(?:것|거|템|아이템)?도{FINE}"):
        bare = _fits(u, rf"(?:위시|wish){P}{LIFT}")               # "위시 무관" may mean the wish count as well
        return "lift", {"topics": ["wishlist", "wish_gap"] if bare else ["wishlist"], "widen": "wishlist"}
    return None


def _read_item(u, items):
    """"<아이템 이름>은 안 받아요" for items named in full."""
    named = _named_items(u, items) if items else []
    for _, name in named:
        u = u.replace(_compact(name), "\x02", 1)
    if named and _fits(u, rf"{LEAD}\x02(?:{AND}?\x02)*(?:은|는|도|만)?{CUE}{REFUSE}"):
        return "rules", [_rule("forbid_received_item", "required", "item", value=item_id, name=name) for item_id, name in named]
    return None


def _read_groups(u):
    """Rules about a kind of item: "나무는 나무끼리", "야미템만 받아요", "가챠템은 안 받아요"."""
    match = _fits(u, rf"{LEAD}(?P<letter>sr|r|n)↔(?P=letter)(?:만)?{CUE}{RECEIVE}")  # "R↔R" names one rarity on both sides
    if match:
        letter = match.group("letter").upper()
        return "rules", [_rule("group_match", _cue(match), "rarity", dimension="rarity", value=letter, group=f"{letter} 아이템")]
    for label, dimension, value, p in GROUPS:
        if not re.search(p, u):
            continue
        group = {"dimension": dimension, "value": value, "group": label}
        both = rf"{p}{TP}(?:{p})?끼리(?:만)?"
        match = _fits(u, rf"{LEAD}{both}{CUE}(?:{RECEIVE}|{MUST})", rf"{LEAD}{p}↔{p}{CUE}{RECEIVE}")
        if match:
            return "rules", [_rule("group_match", "required" if "필수" in u else _cue(match), dimension, **group)]
        if _fits(u, rf"{LEAD}{both}{PREFER}"):
            return "rules", [_rule("group_match", "preferred", dimension, **group)]
        if _fits(u, rf"{p}{TP}(?:{p})?끼리(?:가|이|는|만)?{NOT_EVEN}{FINE}"):
            return "lift", {"topics": [], "pair": True, "group": (dimension, value)}
        match = _fits(u, rf"{LEAD}{p}만{CUE}{RECEIVE}")
        if match:
            return "rules", [_rule("only_group", _cue(match, "required"), dimension, **group)]
        if _fits(u, rf"{LEAD}{p}{NEG_TOPIC}{REFUSE}"):               # "나무 아니면 안 받아요"
            return "rules", [_rule("only_group", "required", dimension, **group)]
        if _fits(u, rf"{LEAD}{p}(?:은|는|도|이면|면|만)?{CUE}{REFUSE}",
                 rf"{p}(?:빼고|빼곤|제외하고|제외하곤|말고|제외)(?:는)?(?:다|전부|모두|뭐든|나머지는|나머지)(?:다)?(?:{TAKE}|{FINE})"):
            return "rules", [_rule("forbid_group", "required", dimension, **group)]
        if _fits(u, rf"{LEAD}{p}{PREFER}"):
            return "rules", [_rule("only_group", "preferred", dimension, **group)]
        if _fits(u, rf"{p}{P}{LIFT}", rf"{p}도{FINE}", rf"{p}(?:이|가)?(?:{NOT_EVEN}|말고도|외에도){FINE}", rf"{p}{WELCOME}"):
            return "lift", {"topics": [], "widen": "group", "group": (dimension, value)}   # "야미템도 받아요"
        match = _fits(u, rf"{p}(?:은|는|이면|면|라면|일때|인경우)(?P<prop>{RARITY}|{QUANTITY}|{RATIO})(?:교환|거래)?{P}"
                         rf"(?:{LIFT}|{UNEQUAL_EVEN}{FINE}|{NOT_EVEN}{FINE})")
        if match:                                                    # "판종템은 레어도 상관없어요"
            prop = "rarity" if re.fullmatch(RARITY, match.group("prop")) else "quantity"
            return "lift", {"topics": [], "unless_group": prop, "group": (dimension, value)}
    return None


def _read_unit(u, items):
    """What one piece of a sentence says: ("rules", [...]), ("lift", {...}), ("exception", {...}),
    ("soften", None), ("cue", strength), ("filler", None) or ("unknown", reason).

    A rule comes back only when the whole piece is a wording this reader knows. A piece it
    recognises in part ("위시템" + "안 받아요") is unknown, never the nearest rule."""
    match = re.fullmatch(EXCEPTION, u)
    if match:
        topic = match.group("topic")
        return "exception", {"topic": topic and ("rarity" if re.fullmatch(RARITY, topic) else "quantity"),
                             "lift": bool(match.group("lift"))}
    hit = _read_plain(u) or _read_gap(u) or _read_same(u) or _read_wishlist(u) or _read_item(u, items) or _read_groups(u)
    if hit:
        return hit
    if _is_filler(u):
        return "filler", None
    if re.search(GIVING, u):
        return "unknown", "드리는 아이템에 대한 문장으로 보여서 받는 조건으로 확정하지 않았어요."
    if re.search(HINT, u):
        return "unknown", "교환 조건으로 보이지만 뜻을 한 가지로 정할 수 없어서 확정하지 않았어요."
    return "unknown", None


def _named_items(seg, items):
    """Catalog items whose full name is written in the clause (longest names first)."""
    hits = []
    for item in sorted(items.values(), key=lambda i: -len(i.get("name_ko") or "")):
        name = item.get("name_ko") or ""
        key = _compact(name)
        if len(key) >= 3 and key in seg:
            hits.append((item["item_id"], name))
            seg = seg.replace(key, " ")
    return hits


def _contract_form(rule):
    """(contract kind, value, extension or None) for one recognised rule."""
    kind = rule["kind"]
    if kind in ("same_rarity", "same_quantity", "wishlist_only", "max_wish_gap", "forbid_received_item"):
        return kind, rule.get("value"), None
    if kind == "only_group" and rule["dimension"] == "route":
        return "received_acquisition_route", rule["value"], None
    if kind == "only_group" and rule["dimension"] == "sale":
        return "received_sale_status", rule["value"], None
    return "unparsed", None, {"op": kind, "dimension": rule["dimension"], "value": rule["value"],
                              "group": rule["group"]}


def parse(text, items=None):
    """Read a my-rule text. `items` (catalog rows by id) enables item-name rules."""
    result = {"source_text": text, "clauses": [], "rules": [], "extensions": {}, "interpretations": []}
    if text is None:
        result["status"] = "not_provided"        # the profile source gave nothing: rules stay unknown
        return result
    text = text[:MAX_TEXT]
    pending, lifts = [], []          # rules in reading order (ids come later); what the text relaxes
    for index, clause in enumerate(split_clauses(text)):
        entry = {"index": index, "text": clause, "status": "unparsed", "reason": None, "rule_ids": []}
        result["clauses"].append(entry)
        _read_clause(entry, clause, pending, lifts, items)
    _reconcile(pending, lifts)
    for entry in result["clauses"]:  # a rule that was withdrawn changes how its sentence is reported
        mine = [r for r in pending if r["clause"] is entry]
        withdrawn = [r for r in mine if r.get("downgraded")]
        if withdrawn:
            kept = any(r["kind"] != "unresolved" and not r.get("downgraded") for r in mine)
            entry["status"], entry["reason"] = "partial" if kept else "unparsed", withdrawn[0]["downgraded"]

    for number, rule in enumerate(pending, 1):
        rule_id, clause = f"r{number}", rule["clause"]
        clause["rule_ids"].append(rule_id)
        text_field = (rule.get("text") or clause["text"])[:500]
        if rule["kind"] == "unresolved" or rule.get("downgraded"):
            result["rules"].append({"id": rule_id, "kind": "unparsed", "strength": rule["strength"],
                                    "profile_text": text_field})
            result["interpretations"].append({
                "rule_id": rule_id, "clause_index": clause["index"], "via": "unresolved", "kind": "unparsed",
                "strength": rule["strength"], "label": "해석하지 못한 문장",
                "reason": rule.get("downgraded") or rule.get("reason") or clause["reason"]})
            continue
        kind, value, extension = _contract_form(rule)
        if rule.get("unless_wishlist"):
            extension = extension or {"op": "contract", "base": {"kind": kind, "value": value}}
            extension["unless_wishlist"] = True
            kind, value = "unparsed", None
        contract_rule = {"id": rule_id, "kind": kind, "strength": rule["strength"], "profile_text": text_field}
        if value is not None:
            contract_rule["value"] = value
        result["rules"].append(contract_rule)
        label = _label(rule) + (" (위시리스트 아이템이면 예외)" if rule.get("unless_wishlist") else "")
        if extension:
            extension["label"] = label
            result["extensions"][rule_id] = extension
        result["interpretations"].append({
            "rule_id": rule_id, "clause_index": clause["index"], "via": "extension" if extension else "contract",
            "kind": rule["kind"], "contract_kind": kind, "strength": rule["strength"], "label": label,
            "value": rule.get("value"), "dimension": rule.get("dimension"),
            "unless_wishlist": bool(rule.get("unless_wishlist"))})
    count = lambda status: sum(c["status"] == status for c in result["clauses"])
    result["status"] = "parsed"
    result["summary"] = {"clauses": len(result["clauses"]), "parsed": count("parsed"), "unparsed": count("unparsed"),
                         "partial": count("partial"), "exceptions": count("exception"),
                         "no_constraint": count("no_constraint"), "notes": count("note"),
                         "rules": len(result["rules"]),
                         "unresolved_rules": sum(r["kind"] == "unparsed" and r["id"] not in result["extensions"]
                                                 for r in result["rules"])}
    return result


def _label(rule):
    kind, strength = rule["kind"], rule["strength"]
    if kind in ("same_rarity", "same_quantity"):
        return LABEL[kind]
    if kind == "wishlist_only":
        return "위시리스트 아이템만 받기" if strength == "required" else "위시리스트 아이템 우선"
    if kind == "max_wish_gap":
        return f"위시 수 차이 {rule['value']:,} 이하"
    if kind == "forbid_received_item":
        return f"‘{rule['name']}’은(는) 받지 않기"
    if kind == "only_group":
        return f"{rule['group']}만 받기" if strength == "required" else f"{rule['group']} 우선"
    return {"group_match": "{}끼리 교환", "forbid_group": "{}은(는) 받지 않기"}[kind].format(rule["group"])


def _read_clause(entry, clause, pending, lifts, items):
    """Read one sentence: its rules go to `pending`, what it relaxes to `lifts`.

    A sentence may also touch the rules before it: "단, 위시템이면 …" attaches an exception,
    "아니어도 괜찮아요" turns them into preferences, and an exception this reader cannot
    evaluate makes them 미확인 instead of leaving them enforced."""
    c = _compact(clause)
    starter = re.match(STARTER, clause)
    body = clause[starter.end():] if starter else clause
    before = [r for r in pending if r["kind"] != "unresolved" and not r.get("downgraded")]
    last = [r for r in before if r["clause"] is before[-1]["clause"]] if before else []
    if re.fullmatch(NO_EXCEPTION, _compact(body)):
        entry["status"], entry["reason"] = "note", "예외를 두지 않는다는 뜻으로 읽었어요. 앞 조건은 그대로예요."
        return
    pieces = [p.strip() for p in re.split(SPLIT, re.sub(r"(?<=\d),(?=\d{3})", "", body)) if p and p.strip()]
    read = [(piece, *_read_unit(_compact(piece), items)) for piece in pieces]
    cue = next((value for _, kind, value in read if kind == "cue"), None)
    lead = re.match(rf"(?:(?:교환|거래)(?:은|는|시|할때는?)?)?({HARD_CUE}|{SOFT_CUE})", _compact(pieces[0])) if pieces else None
    if not cue and lead:                 # "가급적 A, B": the adverb covers the list
        cue = "required" if re.fullmatch(HARD_CUE, lead.group(1)) else "preferred"
    rules, relaxed, unread, touched = [], [], [], None
    for piece, kind, value in read:
        scope = rules or last            # what a softener or an exception in this piece refers to
        if kind == "rules":
            rules += [{**rule, "clause": entry, "strength": rule["strength"] or cue or "required"} for rule in value]
        elif kind == "lift":
            relaxed.append({**value, "clause": entry})
        elif kind == "soften" and scope:
            for rule in scope:
                rule["strength"] = "preferred"
            touched = "앞 조건을 꼭 지키지 않아도 된다는 뜻으로 읽어서 선호 조건으로 낮췄어요."
        elif kind == "exception":
            if value["topic"]:
                scope = [r for r in before + rules if r.get("topic") == value["topic"]]
            if scope and all(r["kind"] != "wishlist_only" for r in scope):
                for rule in scope:
                    rule["unless_wishlist"] = True
                touched = "위시리스트 아이템이면 앞 조건을 적용하지 않는 예외로 읽었어요."
            elif not scope and value["lift"]:
                relaxed.append({"topics": [], "clause": entry})      # nothing before it to relax
            else:
                unread.append((piece, "예외 조건을 확실하게 해석하지 못했어요."))
        elif kind in ("unknown", "soften"):
            unread.append((piece, value))    # a part of the sentence nobody understood: never dropped

    widening = [lift for lift in relaxed if lift.get("widen") in ("all", "group") or lift.get("unless_group")]
    if (starter or "예외" in c) and (unread or widening) and (rules or before):
        if starter or not rules:         # the exception belongs to what was said before this sentence
            topics = [t for t, p in (("rarity", RARITY), ("quantity", QUANTITY + "|" + RATIO)) if re.search(p, c)]
            topics += [dim for _, dim, _, p in GROUPS if re.search(p, c)]
            for rule in [r for r in before if r.get("topic") in topics] or last:
                rule["downgraded"] = "뒤따르는 예외 조건을 해석하지 못해서 이 조건도 확정하지 않았어요."
        entry["reason"] = "예외 조건을 확실하게 해석하지 못했어요."
        pending.append({"kind": "unresolved", "clause": entry, "strength": "required"})
        return

    pending += rules
    lifts += relaxed
    if rules or relaxed:
        entry["status"] = "parsed" if rules else "no_constraint"
        if not rules:
            entry["relieved"] = list(dict.fromkeys(topic for lift in relaxed for topic in lift["topics"]))
            entry["reason"] = "제한을 두지 않는다는 뜻으로 읽었어요. 규칙을 만들지 않았어요."
        if unread:
            entry["status"] = "partial"
            entry["reason"] = f"문장의 일부(“{', '.join(piece for piece, _ in unread)}”)는 해석하지 못해 미확인으로 남겼어요."
            pending += [{"kind": "unresolved", "clause": entry, "text": piece, "reason": why,
                         "strength": _unread_strength(_compact(piece))} for piece, why in unread]
    elif touched and not unread:
        entry["status"], entry["reason"] = "exception", touched
    elif not unread and re.search(NOTE, c) and not re.search(HINT, c):
        entry["status"], entry["reason"] = "note", "인사·소개 문장이라 교환 조건으로 보지 않았어요."
    else:
        entry["reason"] = next((why for _, why in unread if why), None) or "교환 조건일 수 있지만 확실하게 해석하지 못했어요."
        pending.append({"kind": "unresolved", "clause": entry, "strength": _unread_strength(c)})


def _reconcile(pending, lifts):
    """What one sentence relaxes also changes the rules read from the other sentences."""
    for lift in lifts:
        for rule in pending:
            if rule["kind"] == "unresolved" or rule.get("downgraded"):
                continue
            same_group = (rule.get("dimension"), rule.get("value")) == lift.get("group")
            if (rule["kind"] in ("same_rarity", "same_quantity", "max_wish_gap") and rule["topic"] in lift["topics"]) \
                    or (rule["kind"] == "group_match" and same_group and lift.get("pair")) \
                    or (rule["kind"] == "wishlist_only" and lift.get("widen") == "wishlist"):
                rule["strength"] = "preferred"       # "…끼리 해요" + "달라도 괜찮아요": a wish, not a condition
            elif lift.get("unless_group") and rule.get("topic") == lift["unless_group"]:
                rule["downgraded"] = "특정 아이템에는 이 조건을 적용하지 않는다는 문장이 있어서 확정하지 않았어요."
            elif lift.get("widen") in ("all", "group") and rule["strength"] == "required" \
                    and rule["kind"] in RESTRICTS_RECEIVED and not (rule["kind"] == "only_group" and same_group):
                rule["downgraded"] = "받는 아이템의 범위를 넓히는 문장이 따로 있어서 확정하지 않았어요."
