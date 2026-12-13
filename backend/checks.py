"""Deterministic checks: official eligibility and the counterparty's my-rules.

Adapted from the baseline engine (engine/exchange_engine/rules.py @ 3c05a23) and
contracts/eligibility.md. This is not a trade judgment and not ML: each check is
pass / fail / unknown / not_applicable with its evidence. Unknown input stays unknown.
"""
from collections import Counter
from datetime import datetime, timedelta

from .catalog import KST, ROUTES, ROUTE_LABEL, SALE_LABEL, display_name, item_source_id, sale_state

MIN_LEVEL = 10
POSTAGE_GP = 30
ITEM_LIMIT = 8
REQUEST_HOURS = 24
SCOPE_LABEL = {"user": "나", "counterparty": "상대", "trade": "교환"}


def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def outcome(predicate):
    return "unknown" if predicate is None else "pass" if predicate else "fail"


def resolve(lines, items):
    """Merge duplicate lines and attach catalog rows."""
    totals = Counter()
    for line in lines:
        totals[line["item_id"]] += line["quantity"]
    return [{"item_id": key, "quantity": qty, "item": items[key]} for key, qty in totals.items()]


def _check(code, group, status, scope, title, message, source_ids, suffix="", **details):
    return {"id": f"{group}.{scope}.{code}{suffix}", "code": code, "group": group, "status": status,
            "scope": scope, "scope_label": SCOPE_LABEL[scope], "title": title, "message": message,
            "source_ids": list(dict.fromkeys(source_ids)), "details": details}


def official_checks(request, give, receive, moment):
    profiles = {"user": request.get("user") or {}, "counterparty": request.get("counterparty") or {}}
    findings = []

    def add(code, scope, test, title, messages, sources, suffix="", **details):
        status = outcome(test)
        findings.append(_check(code, "official", status, scope, title, messages[status], sources,
                               suffix=suffix, **details))

    friends = request.get("are_friends")
    add("friends", "trade", friends, "친구 관계", {
        "pass": "두 사람이 친구라고 입력했어요.",
        "fail": "친구가 아니라고 입력했어요. 공식 안내에서는 친구 관계가 필요해요.",
        "unknown": "친구 관계를 입력하지 않았어요. 게임에서 확인해 주세요."},
        ["official.eligibility", "input.proposal"], reported=friends)

    qty = [sum(x["quantity"] for x in side) for side in (give, receive)]
    limit = False if max(qty) > ITEM_LIMIT else True if sum(qty) <= ITEM_LIMIT else None
    add("quantity_limit", "trade", limit, "한 번에 교환하는 수량", {
        "pass": f"내가 {qty[0]}개를 보내고 {qty[1]}개를 받아요. 양쪽 합계가 8개 이하예요.",
        "fail": f"한쪽이 보내는 수량이 8개를 넘어요(내 쪽 {qty[0]}개, 상대 쪽 {qty[1]}개).",
        "unknown": f"각 쪽은 8개 이하지만 합계가 {sum(qty)}개예요. 공식 안내는 ‘최대 8개’의 집계 방식을 "
                   "설명하지 않아서 게임에서 확인이 필요해요."},
        ["official.limit", "policy.quantity", "input.proposal"],
        give_quantity=qty[0], receive_quantity=qty[1], max_items=ITEM_LIMIT)

    state = request.get("request_state", "draft")
    sent = request.get("requested_at")
    if state in ("draft", "responded"):
        findings.append(_check("request_expiry", "official", "not_applicable", "trade", "요청 유효 시간",
                               "아직 보내지 않았거나 이미 응답을 받은 제안이라 24시간 조건은 해당하지 않아요.",
                               ["official.expiry", "input.proposal"], state=state))
    else:
        active = None
        if state == "awaiting_recipient" and sent is not None:
            active = moment - timestamp(sent) < timedelta(hours=REQUEST_HOURS)
        add("request_expiry", "trade", active, "요청 유효 시간", {
            "pass": "요청을 보낸 지 24시간이 지나지 않았어요.",
            "fail": "요청을 보낸 지 24시간이 지났어요. 공식 안내상 자동으로 취소되는 시간이에요.",
            "unknown": "요청 상태나 보낸 시각을 알 수 없어요. 게임에서 확인해 주세요."},
            ["official.expiry", "input.proposal"], state=state, requested_at=sent, valid_hours=REQUEST_HOURS)

    for scope, lines, side_qty in (("user", give, qty[0]), ("counterparty", receive, qty[1])):
        who = "내" if scope == "user" else "상대"
        profile = profiles[scope]
        src = ["official.eligibility", f"input.{scope}"]
        level, registered, gp = (profile.get(k) for k in ("hom_level", "transfer_id_registered", "gp_balance"))
        add("hom_level", scope, None if level is None else level >= MIN_LEVEL, f"{who} 호무 레벨", {
            "pass": f"입력한 {who} 호무 레벨: {level}. 공식 안내 기준인 10 이상이에요.",
            "fail": f"입력한 {who} 호무 레벨: {level}. 공식 안내에서는 10 이상이 필요해요.",
            "unknown": f"{who} 호무 레벨을 알 수 없어요."}, src, reported=level, minimum=MIN_LEVEL)
        add("transfer_registered", scope, registered, f"{who} 인계 ID 등록", {
            "pass": f"{who} 인계 ID가 등록되어 있다고 입력했어요.",
            "fail": f"{who} 인계 ID가 등록되지 않았다고 입력했어요. 공식 안내에서는 등록이 필요해요.",
            "unknown": f"{who} 인계 ID 등록 여부를 알 수 없어요."}, src, reported=registered)
        need = side_qty * POSTAGE_GP
        add("postage", scope, None if gp is None else gp >= need, f"{who} 발송 GP", {
            "pass": f"{side_qty}개를 보내는 데 {need} GP가 필요해요. 입력한 {who} GP: {gp}.",
            "fail": f"{side_qty}개를 보내는 데 {need} GP가 필요해요. 입력한 {who} GP: {gp}(부족).",
            "unknown": f"{side_qty}개를 보내려면 {need} GP가 필요해요. {who} GP는 알 수 없어요."},
            src, reported_gp=gp, required_gp=need)
        inventory = profile.get("inventory") or {}
        tradeability = profile.get("tradeability") or {}
        for index, line in enumerate(lines, 1):
            item_id, amount = line["item_id"], line["quantity"]
            name = display_name(line["item"])
            held, can_send = inventory.get(item_id), tradeability.get(item_id)
            add("duplicate_inventory", scope, None if held is None else held >= amount + 1,
                f"{who} 보유 수량 · {name}", {
                    "pass": f"{amount}개를 보내고도 한 개가 남는 수량({held}개)을 입력했어요.",
                    "fail": f"{amount}개를 보내려면 {amount + 1}개 이상 가지고 있어야 해요. 입력한 보유 수량: {held}개.",
                    "unknown": f"{who} 보유 수량을 알 수 없어요. {amount}개를 보내려면 {amount + 1}개 이상 필요해요."},
                ["official.eligibility", "policy.inventory", f"input.{scope}"], suffix=f".{index}",
                item_id=item_id, supplied=held, required=amount + 1)
            # dataset `tradeable` is null for every item: only the reported profile counts.
            add("item_tradeability", scope, can_send, f"{who} 교환 가능 표시 · {name}", {
                "pass": "게임에서 교환 가능 표시를 확인했다고 입력했어요.",
                "fail": "게임에서 교환할 수 없는 아이템이라고 입력했어요.",
                "unknown": "게임 화면의 교환 가능 표시를 확인해 주세요. 데이터셋에는 이 정보가 없어요."},
                [f"input.{scope}", item_source_id(item_id)], suffix=f".{index}",
                item_id=item_id, reported=can_send)
    return findings


def rarity_counts(lines):
    counts = Counter()
    for line in lines:
        if line["item"]["rarity"] is None:
            return None
        counts[line["item"]["rarity"]] += line["quantity"]
    return dict(counts)


def wish_delta(give, receive, moment):
    """Give minus receive wish count; only for 1:1 with the same valid observation day."""
    if sum(x["quantity"] for x in give) != 1 or sum(x["quantity"] for x in receive) != 1:
        return None
    a, b = give[0]["item"], receive[0]["item"]
    if a["wish_count_current"] is None or b["wish_count_current"] is None:
        return None
    observed = a["wish_observed_date"]
    if (not observed or observed != b["wish_observed_date"]
            or observed > moment.astimezone(KST).date().isoformat()):
        return None
    return a["wish_count_current"] - b["wish_count_current"]


def _all_match(values, wanted):
    if any(v is not None and v != wanted for v in values):
        return False
    return None if None in values else True


def personal_predicate(rule, profile, give, receive, moment):
    """The counterparty receives `give`. Same semantics as the Q1 generator."""
    kind, value = rule["kind"], rule.get("value")
    if kind == "same_quantity":
        return sum(x["quantity"] for x in give) == sum(x["quantity"] for x in receive)
    if kind == "same_rarity":
        a, b = rarity_counts(give), rarity_counts(receive)
        return None if a is None or b is None else a == b
    if kind == "wishlist_only":
        wishlist = profile.get("wishlist")
        return None if wishlist is None else all(x["item_id"] in wishlist for x in give)
    if kind == "max_wish_gap":
        delta = wish_delta(give, receive, moment)
        return None if delta is None else abs(delta) <= value
    if kind == "received_sale_status":
        return _all_match([sale_state(x["item"], moment) for x in give], value)
    if kind == "received_acquisition_route":
        return _all_match([ROUTES.get(x["item"]["acquisition_channel"]) for x in give], value)
    if kind == "forbid_received_item":
        return all(x["item_id"] != value for x in give)
    return None  # unparsed free text is never interpreted automatically


NOT_APPLICABLE = "not_applicable"


def in_group(item, dimension, value, moment):
    """Whether a catalog item belongs to a group named in a my-rule. None means unknown."""
    if dimension == "category":
        return value in (item.get("category_key"), item.get("normalized_category"))
    if dimension == "route":
        return ROUTES.get(item["acquisition_channel"]) == value
    if dimension == "rarity":
        return None if item["rarity"] is None else item["rarity"] == value
    if dimension == "sale":
        state = sale_state(item, moment)
        return None if state is None else state == value
    return None


def extended_predicate(extension, rule, profile, give, receive, moment):
    """Rules the contract cannot express (read by backend/myrules.py). The counterparty
    receives `give`. Returns (True | False | None | NOT_APPLICABLE, exception applied)."""
    op = extension["op"]
    if op == "contract":            # a contract rule that carries an exception
        base = {**rule, "kind": extension["base"]["kind"], "value": extension["base"].get("value")}
        result = personal_predicate(base, profile, give, receive, moment)
    else:
        marks = [[in_group(x["item"], extension["dimension"], extension["value"], moment) for x in side]
                 for side in (give, receive)]
        got, sent = marks
        if op == "group_match":     # "나무는 나무끼리"
            if None in got + sent:
                result = None
            elif not any(got) and not any(sent):
                result = NOT_APPLICABLE
            elif all(got) and all(sent):
                result = True
            elif any(got) != any(sent):
                result = False
            else:
                result = None       # mixed bundles: the wording does not settle it
        elif op == "only_group":    # "나무만 받아요"
            result = _all_match(got, True)
        elif op == "forbid_group":  # "야미템은 안 받아요"
            result = False if True in got else None if None in got else True
        else:
            result = None
    if result is False and extension.get("unless_wishlist"):
        wishlist = profile.get("wishlist")
        if wishlist is None:
            return None, False
        if all(x["item_id"] in wishlist for x in give):
            return True, True
    return result, False


def rule_label(rule, items, extension=None):
    if extension:
        return extension.get("label") or "확장 해석 규칙"
    kind, value = rule["kind"], rule.get("value")
    if kind == "same_rarity":
        return "같은 희귀도 구성끼리 교환"
    if kind == "same_quantity":
        return "같은 수량끼리 교환"
    if kind == "wishlist_only":
        return "위시리스트에 있는 아이템만 받기"
    if kind == "max_wish_gap":
        return f"위시 수 차이 {value:,} 이하"
    if kind == "received_sale_status":
        return f"‘{SALE_LABEL.get(value, value)}’ 아이템만 받기"
    if kind == "received_acquisition_route":
        return f"‘{ROUTE_LABEL.get(value, value)}’ 아이템만 받기"
    if kind == "forbid_received_item":
        name = display_name(items[value]) if value in items else value
        return f"‘{name}’은(는) 받지 않기"
    return f"자유 문구: “{rule.get('profile_text') or '내용 없음'}”"


def personal_checks(request, give, receive, moment, items, extensions=None):
    """`extensions` (optional, from the profile layer) = {"rules": {rule_id: extension},
    "wishlist_uncertain": [item_id]}. Without it the behaviour is the contract-only one."""
    extensions = extensions or {}
    extended = extensions.get("rules") or {}
    uncertain = set(extensions.get("wishlist_uncertain") or ())
    profile = request.get("counterparty") or {}
    rules = profile.get("rules")
    if rules is None:
        return [_check("rules_not_reported", "personal", "unknown", "counterparty", "상대 마이룰",
                       "상대 마이룰을 입력하지 않았어요. 상대 프로필이나 모집 글에서 확인해 주세요.",
                       ["input.counterparty", "note.rules"])], "unknown"
    if not rules:
        return [], "none_provided"
    all_items = [item_source_id(x["item_id"]) for x in give + receive]
    received = [item_source_id(x["item_id"]) for x in give]
    catalog_evidence = {"same_rarity": all_items, "max_wish_gap": all_items,
                        "received_sale_status": received, "received_acquisition_route": received}
    findings = []
    for rule in rules:
        extension, excepted = extended.get(rule["id"]), False
        if extension:
            result, excepted = extended_predicate(extension, rule, profile, give, receive, moment)
        else:
            result = personal_predicate(rule, profile, give, receive, moment)
        wishlist = profile.get("wishlist")
        base_kind = extension["base"]["kind"] if extension and extension["op"] == "contract" else rule["kind"]
        ambiguous = False
        if result is False and uncertain and wishlist is not None and (
                base_kind == "wishlist_only" or (extension or {}).get("unless_wishlist")):
            # A wishlist entry that matched several catalog items may be one of the offered
            # items: that is unknown, not a confirmed mismatch.
            outside = [x["item_id"] for x in give if x["item_id"] not in wishlist]
            if outside and all(item_id in uncertain for item_id in outside):
                result, ambiguous = None, True
        status = NOT_APPLICABLE if result == NOT_APPLICABLE else outcome(result)
        required = rule["strength"] == "required"
        if status == "fail" and not required:
            status = "preference_mismatch"
        label = rule_label(rule, items, extension)
        tone = "필수 조건" if required else "선호"
        if rule["kind"] == "unparsed" and not extension:
            message = "자유 문구는 자동으로 해석하지 않아요. 이번 제안이 해당하는지 직접 확인해 주세요."
        elif ambiguous:
            message = ("상대 위시리스트에 적힌 이름이 여러 아이템과 겹쳐서, 이 아이템이 위시리스트에 있는지 "
                       "하나로 정하지 않았어요. 상대에게 확인해 주세요.")
        elif base_kind == "wishlist_only" and status == "unknown":
            message = "상대 위시리스트를 몰라서 확인할 수 없어요."
        elif excepted:
            message = "위시리스트에 있는 아이템이라 상대가 적어 둔 예외에 해당해요."
        elif status == NOT_APPLICABLE:
            message = "이번 제안에는 해당하는 아이템이 없어서 이 조건은 적용되지 않아요."
        else:
            message = {"pass": f"이번 제안은 상대의 {tone}과 어긋나지 않아요.",
                       "fail": f"이번 제안은 상대의 {tone}과 어긋나요.",
                       "preference_mismatch": "이번 제안은 상대의 선호와 달라요. 필수 조건은 아니에요.",
                       "unknown": "지금 정보로는 확인할 수 없어요."}[status]
        evidence = all_items if extension else catalog_evidence.get(rule["kind"], [])
        details = dict(rule_id=rule["id"], strength=rule["strength"], strength_label=tone,
                       value=rule.get("value"), profile_text=rule.get("profile_text"))
        if extension:               # how the natural-language reader understood this sentence
            details.update(interpreted_as=extension["op"], extension=extension, exception_applied=excepted,
                           base_kind=base_kind, wishlist_ambiguous=ambiguous)
        findings.append(_check(rule["kind"], "personal", status, "counterparty", label, message,
                               ["input.counterparty", *evidence], suffix=f".{rule['id']}", **details))
    statuses = {f["status"] for f in findings}
    for test, summary in (("fail", "required_mismatch"), ("unknown", "unknown"),
                          ("preference_mismatch", "preference_mismatch")):
        if test in statuses:
            return findings, summary
    return findings, "matched"


def run_checks(request, items, extensions=None):
    moment = timestamp(request["evaluated_at"])
    give = resolve(request["proposal"]["give"], items)
    receive = resolve(request["proposal"]["receive"], items)
    official = official_checks(request, give, receive, moment)
    personal, preference = personal_checks(request, give, receive, moment, items, extensions)
    status = {f["status"] for f in official}
    summary = "blocked" if "fail" in status else "unknown" if "unknown" in status else "passed_on_inputs"
    return {"moment": moment, "give": give, "receive": receive,
            "official": {"status": summary, "checks": official},
            "personal": {"status": preference, "checks": personal}}
