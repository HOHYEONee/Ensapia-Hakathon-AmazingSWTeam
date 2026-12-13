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
  - A clause that is not confidently understood stays 미확인 (`unparsed`). It is never
    dropped and never read as "no rule".
  - Required and preferred are told apart from wording cues.
  - Permissive wording ("레어도는 상관없어요") yields no constraint and is reported as such.
  - A rule with an exception that cannot be evaluated is downgraded to 미확인 instead of
    being enforced.
"""
import re
import unicodedata

MAX_TEXT = 2000

RARITY = r"(레어도|레어리티|희귀도|등급|레어)"
QUANTITY = r"(수량|개수|갯수|1:1|1대1|일대일|1=1)"
WISH = r"(위시템|위시리스트|위시아이템|위시품|위시|wish)"
WISH_COUNT = r"(위시(수|카운트|숫자|갯수|개수)|차이|격차|갭|비슷|높은|낮은|많은|적은|이상|이하|이내|미만|초과)"

SAME_RARITY = (r"(같은|동일한?|똑같은|동)(레어도|레어리티|희귀도|등급|레어|급)",
               RARITY + r"(가|는|은|를|을|이|도|만)?(같은|같게|같아야|동일|맞는|맞춰|맞게|맞추|똑같)",
               RARITY + r"(별로|끼리)")
DIFFERENT_RARITY_REFUSED = RARITY + r"(가|이)?(다르|안맞|틀리|차이나)면"
SAME_QUANTITY = (r"1:1", r"1대1", r"일대일", r"1=1", r"(같은|동일한?)(수량|개수|갯수)",
                 r"(수량|개수|갯수)(가|는|은|를|을|이|도|만)?(같게|같은|같아야|동일|맞춰|맞게|맞추)", r"동수")

# "상관없어요": the writer lifts a constraint. Never turned into a rule.
PERMISSIVE = (r"(상관없|상관x|상관안|무관|노상관|아니어도|아니여도|달라도|안맞아도|맞지않아도|없어도|"
              r"안가려|가리지않|괜찮|ㄱㅊ|자유|말고도|외에도|외도)")
HARD = r"(필수|반드시|무조건|안받|받지않|안해요|하지않|불가|금지|사절|거절|사양|ㄴㄴ)"
SOFT = (r"(우선|선호|위주|가급적|되도록|웬만하면|가능하면|가능한한|이면좋|면좋겠|으면좋|좋아요|좋아해|좋습니다|"
        r"환영|편이에요|편입니다|주로|대체로|보통은|권장)")
ONLY = (r"(꼭|only|아니면(안|죄송)|외(에는|엔|에)?(안|죄송)|끼리만|"
        r"만(받|교환|구해|구합|원해|해요|합니다|가능|돼|됩|할게|드려|요|이에요|입니다|$))")
REFUSE = r"(은|는|도|이|가|류|종류)?(안받|받지않|사양|사절|불가|거절|ㄴㄴ|안해|안돼|안됩|못받)"
ACCEPT_ONLY = r"(만)(받|교환|구해|구합|원해|해요|합니다|가능|돼|됩|할게|드려|요|이에요|입니다|$)"
PREFER = r"(은|는|이|가|을|를)?(우선|선호|위주|환영|좋아)"

# Wording that signals a condition this reader does not model. A clause that carries
# one is left 미확인 even when a rule keyword was recognised in it.
COMPLEX = r"(는데|지만|다만|대신|예외|경우|제외|빼고|말고는|아니면(?!안|죄송)|\d+:\d+)"
EXCEPTION_START = r"^(단|다만|하지만|그치만|대신|근데|그래도|예외)(?![가-힣])"
CONDITIONAL_RELIEF = r"(이면|면|라면|일때|일경우|인경우|은|는).{0,14}(상관없|괜찮|가능|ok|오케이|돼요|됩니다|예외|무관)"
WISH_CONDITION = r"위시(템|리스트|아이템|품)?(에있(는|으)?(것|거|템)?)?(이|가)?(면|이면|라면|인경우|일경우|일때|은|는)"

# (label, dimension, value, pattern). Dimensions are evaluated by backend/checks.in_group.
GROUPS = (
    ("나무", "category", "island_tree", r"(나무|트리)"),
    ("배경", "category", "Island - 배경", r"배경"),
    ("헤어", "category", "Hom - 헤어", r"(헤어|머리)"),
    ("의상", "category", "Hom - 의상", r"(의상|옷)"),
    ("야미 상점 아이템", "route", "yami", r"야미(템|아이템|상점|샵|숍|품)?"),
    ("한정 판매 아이템", "route", "limited", r"(한정(템|아이템|품|판)?|바자(템|아이템)?|너츠(템|아이템)?)"),
    ("일반 가챠 아이템", "route", "gacha", r"(일반)?가챠(템|아이템|산)?"),
    ("배포·특전 아이템", "route", "gift", r"(배포(템|아이템|품)?|특전(템|아이템)?)"),
    ("판매 종료 아이템", "sale", "ended", r"(판매종료|판종|종료된|절판|판매끝난)(템|아이템|품|가챠|것|거)?"),
    ("판매 중인 아이템", "sale", "on_sale", r"(현행|판매중인?|현재판매(중인)?)(템|아이템|품|가챠|것|거)?"),
    ("SR 아이템", "rarity", "SR", r"(?<![a-z])sr(템|아이템|급|등급)?(?![a-z])"),
    ("R 아이템", "rarity", "R", r"(?<![a-z])r(템|아이템|급|등급)?(?![a-z])"),
    ("N 아이템", "rarity", "N", r"(?<![a-z])n(템|아이템|급|등급)(?![a-z])"),
)

# Anything that hints at a trade condition. A clause with a hint is never filed as a
# harmless note.
HINT = (r"(레어|희귀|등급|수량|개수|갯수|위시|wish|끼리|만받|안받|받지않|사양|사절|불가|금지|나무|트리|배경|헤어|의상|"
        r"야미|한정|바자|너츠|가챠|배포|특전|판매|종료|현행|판종|차이|이내|이하|이상|미만|템|아이템|\d|"
        r"(?<![a-z])(sr|r)(?![a-z]))")
NOTE = (r"(^(안녕|반갑|반가워|잘부탁|감사|고맙|고마워|죄송|미안|편하게|천천히|언제든|환영합니다|환영해요|초보|뉴비|교환처음|"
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
    """A piece that carries no condition of its own: a greeting, a politeness or a strength cue."""
    if (re.search(NOTE, seg) or re.search(PERMISSIVE, seg)) and not re.search(HINT, seg):
        return True               # "…, 아니어도 괜찮아요" only softens what was just said
    rest = re.sub(SOFT + "|" + HARD, "", seg)
    rest = re.sub(r"(부탁|드려요|드립니다|드릴게요|합니다|할게요|해요|해주세요|주세요|교환|원해요|이에요|예요|입니다|으로|로|만|은|는|요)", "", rest)
    return not rest


def _strength(segment, clause, default):
    for scope in (segment, clause):
        if re.search(HARD, scope):
            return "required"
        if re.search(SOFT, scope):
            return "preferred"
        if re.search(ONLY, scope):
            return "required"
    return default


def _segment_rules(seg, clause, items):
    """Rules recognised in one comma-separated piece. Returns (found, relieved topics, vague)."""
    found, relieved = [], []
    permissive = bool(re.search(PERMISSIVE, seg))
    for letter in ("sr", "r", "n"):      # "R↔R" names one rarity on both sides
        if re.search(rf"(?<![a-z]){letter}↔{letter}(?![a-z])", seg):
            found.append({"kind": "group_match", "dimension": "rarity", "value": letter.upper(), "topic": "rarity",
                          "group": f"{letter.upper()} 아이템",
                          "label": f"{letter.upper()} 아이템끼리 교환", "strength": _strength(seg, clause, "required")})
            seg = re.sub(rf"(?<![a-z]){letter}↔{letter}(?![a-z])", "", seg)
    wish = re.search(WISH, seg)
    # "위시" also names the wish *count*. Count wording is never read as a wishlist rule.
    counting = wish and (re.search(WISH_COUNT, seg) or re.search(r"\d", re.sub(r"1:1|1대1|1=1", "", seg[wish.start():])))
    if counting:
        tail = seg[wish.end():]
        value = _number(tail)
        if permissive and value is None:
            relieved.append("wish_gap")
        elif re.search(r"(차이|격차|갭)", tail) and value is not None and re.search(r"(이내|이하|까지|안쪽|내로|미만|밑)", tail):
            if re.search(r"(미만|밑)", tail):
                value = max(0, value - 1)
            found.append({"kind": "max_wish_gap", "value": value, "topic": "wish_gap",
                          "strength": _strength(seg, clause, "required"),
                          "label": f"위시 수 차이 {value:,} 이하"})
        else:
            return [], [], "위시 수에 대한 조건이지만 기준을 확실하게 읽지 못했어요."
        seg = seg[:wish.start()]         # what follows belonged to the wish-count wording

    if any(re.search(p, seg) for p in SAME_RARITY) or re.search(DIFFERENT_RARITY_REFUSED, seg):
        if permissive and not re.search(DIFFERENT_RARITY_REFUSED, seg):
            relieved.append("rarity")
        else:
            found.append({"kind": "same_rarity", "value": None, "topic": "rarity", "label": LABEL["same_rarity"],
                          "strength": _strength(seg, clause, "required")})
    elif re.search(RARITY, seg) and permissive:
        relieved.append("rarity")

    if any(re.search(p, seg) for p in SAME_QUANTITY):
        if permissive:
            relieved.append("quantity")
        else:
            found.append({"kind": "same_quantity", "value": None, "topic": "quantity", "label": LABEL["same_quantity"],
                          "strength": _strength(seg, clause, "required")})
    elif re.search(QUANTITY, seg) and permissive:
        relieved.append("quantity")

    if not counting and re.search(WISH, seg):
        if permissive:
            relieved.append("wishlist")
        else:
            # "위시리스트 참고해 주세요" is a pointer, not a ban: only-wording is needed for required.
            strength = _strength(seg, clause, "preferred")
            found.append({"kind": "wishlist_only", "value": None, "topic": "wishlist", "strength": strength,
                          "label": "위시리스트 아이템만 받기" if strength == "required" else "위시리스트 아이템 우선"})

    for label, dimension, value, pattern in GROUPS:
        if not re.search(pattern, seg):
            continue
        group = {"dimension": dimension, "value": value, "topic": dimension, "group": label}
        if re.search(pattern + r".{0,8}끼리", seg) or re.search(pattern + "↔" + pattern, seg):
            found.append({**group, "kind": "group_match", "label": f"{label}끼리 교환",
                          "strength": _strength(seg, clause, "required")})
        elif re.search(pattern + REFUSE, seg):
            found.append({**group, "kind": "forbid_group", "label": f"{label}은(는) 받지 않기", "strength": "required"})
        elif re.search(pattern + ACCEPT_ONLY, seg):
            found.append({**group, "kind": "only_group", "label": f"{label}만 받기",
                          "strength": _strength(seg, clause, "required")})
        elif re.search(pattern + PREFER, seg):
            found.append({**group, "kind": "only_group", "label": f"{label} 우선", "strength": "preferred"})

    if not found and items and re.search(REFUSE, seg):
        named = _named_items(seg, items)
        for item_id, name in named:
            found.append({"kind": "forbid_received_item", "value": item_id, "topic": "item", "strength": "required",
                          "label": f"‘{name}’은(는) 받지 않기"})
    return found, relieved, None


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
    pending = []                                  # recognised rules, in order, before ids are given
    for index, clause in enumerate(split_clauses(text)):
        c = _compact(clause)
        entry = {"index": index, "text": clause, "status": "unparsed", "reason": None, "rule_ids": []}
        result["clauses"].append(entry)
        is_exception = bool(re.search(EXCEPTION_START, c) or "예외" in c
                            or (re.search(WISH_CONDITION, c) and re.search(CONDITIONAL_RELIEF, c)))
        if is_exception:
            _apply_exception(entry, c, pending)
            continue
        found, relieved, vague, leftover = [], [], None, []
        for piece in re.split(r"[,，、]|그리고|이며", re.sub(r"(?<=\d),(?=\d{3})", "", clause)):
            seg = _compact(piece)
            if not seg:
                continue
            rules, lifted, why = _segment_rules(seg, c, items)
            found += rules
            relieved += lifted
            vague = vague or why
            if not rules and not lifted and not why and not _is_filler(seg):
                leftover.append(piece.strip())      # a part of the sentence nobody understood: never dropped
        plain = re.sub(r"1:1|1대1|1=1|(죄송|미안|실례)(하지만|합니다만|이지만)", "", c)
        if found and re.search(COMPLEX, plain):
            entry["reason"] = "조건이 붙은 문장이라 자동으로 확정하지 않았어요."
            found = []
        if found or (relieved and not vague and not entry["reason"]):
            entry["status"] = "parsed" if found else "no_constraint"
            for rule in found:
                pending.append({**rule, "clause": entry})
            if not found:
                entry["relieved"] = list(dict.fromkeys(relieved))
                entry["reason"] = "제한을 두지 않는다는 뜻으로 읽었어요. 규칙을 만들지 않았어요."
            if leftover:
                entry["status"] = "partial"
                entry["reason"] = f"문장의 일부(“{', '.join(leftover)}”)는 해석하지 못해 미확인으로 남겼어요."
                for piece in leftover:
                    seg = _compact(piece)
                    pending.append({"kind": "unresolved", "clause": entry, "text": piece,
                                    "strength": _strength(seg, seg, "required")})
        elif not vague and not entry["reason"] and re.search(NOTE, c) and not re.search(HINT, c):
            entry["status"] = "note"
            entry["reason"] = "인사·소개 문장이라 교환 조건으로 보지 않았어요."
        else:
            entry["reason"] = entry["reason"] or vague or "교환 조건일 수 있지만 확실하게 해석하지 못했어요."
            pending.append({"kind": "unresolved", "clause": entry,
                            "strength": _strength(c, c, "required")})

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
                "reason": rule.get("downgraded") or clause["reason"]})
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
        label = rule["label"] + (" (위시리스트 아이템이면 예외)" if rule.get("unless_wishlist") else "")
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


def _apply_exception(entry, c, pending):
    """Attach "단, 위시템이면 …" to the rules it relaxes; anything else makes them 미확인."""
    previous = [r for r in pending if r["kind"] != "unresolved"]
    last_clause = previous[-1]["clause"] if previous else None
    targets = [r for r in previous if r["clause"] is last_clause]
    topics = [t for t, p in (("rarity", RARITY), ("quantity", QUANTITY)) if re.search(p, c)]
    topics += [dim for _, dim, _, p in GROUPS if re.search(p, c)]
    if topics:
        narrowed = [r for r in previous if r.get("topic") in topics]
        targets = narrowed or targets
    relief = re.search(CONDITIONAL_RELIEF, c) or "예외" in c
    if re.search(WISH_CONDITION, c) and relief and targets and all(r["kind"] != "wishlist_only" for r in targets):
        for rule in targets:
            rule["unless_wishlist"] = True
        entry["status"] = "exception"
        entry["reason"] = "위시리스트 아이템이면 앞 조건을 적용하지 않는 예외로 읽었어요."
        return
    if not targets and re.search(PERMISSIVE, c):
        entry["status"] = "no_constraint"
        entry["reason"] = "제한을 두지 않는다는 뜻으로 읽었어요. 규칙을 만들지 않았어요."
        return
    entry["reason"] = "예외 조건을 확실하게 해석하지 못했어요."
    for rule in targets:        # an unreadable exception makes the rule it modifies uncertain as well
        rule["downgraded"] = "뒤따르는 예외 조건을 해석하지 못해서 이 조건도 확정하지 않았어요."
        rule["clause"]["status"] = "unparsed"
        rule["clause"]["reason"] = rule["downgraded"]
    pending.append({"kind": "unresolved", "clause": entry, "strength": "required"})
