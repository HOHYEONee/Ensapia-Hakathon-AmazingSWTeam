"""Deterministic validation of published requirements and reported preferences."""

from datetime import timedelta

from .comparison import item_source, rarity_counts, sale_state, wish_delta
from .contract import timestamp

VERSION = "1.0.0"
MIN_LEVEL = 10
POSTAGE_GP = 30
ITEM_LIMIT = 8
REQUEST_HOURS = 24


def outcome(predicate):
    return "unknown" if predicate is None else "pass" if predicate else "fail"


def check(code, group, status, scope, message, source_ids, suffix="", **details):
    return {"id": f"{group}.{scope}.{code}{suffix}", "code": code, "group": group,
            "status": status, "scope": scope, "message": message, "source_ids": source_ids,
            "details": details}


def official_checks(payload, give, receive, moment):
    requirements = "official.eligibility"
    profiles = {"user": payload.get("user") or {}, "counterparty": payload.get("counterparty") or {}}

    def rule(code, scope, test, message, source=requirements, suffix="", more=(), **details):
        return check(code, "official", outcome(test), scope, message,
                     [source, *more, f"input.{scope}" if scope != "trade" else "input.proposal"],
                     suffix=suffix, **details)

    friend = payload.get("are_friends")
    findings = [rule("friends", "trade", friend, "일반 교환에서는 두 사람이 친구여야 합니다.", reported=friend)]
    qty = [sum(line["quantity"] for line in side) for side in (give, receive)]
    limit_result = False if max(qty) > ITEM_LIMIT else True if sum(qty) <= ITEM_LIMIT else None
    findings.append(rule("quantity_limit", "trade", limit_result,
                         "공식 안내에는 1회 최대 8개가 명시돼 있습니다. 두 쪽 합계만 8개를 넘으면 게임에서 확인해 주세요.",
                         source="official.limit", give_quantity=qty[0], receive_quantity=qty[1], max_items=ITEM_LIMIT,
                         more=("policy.quantity",)))

    state = payload.get("request_state", "draft")
    sent = payload.get("requested_at")
    if state in ("draft", "responded"):
        findings.append(check("request_expiry", "official", "not_applicable", "trade",
                              "24시간 조건은 상대의 응답을 기다리는 요청에 적용됩니다.",
                              ["official.expiry", "input.proposal"], state=state))
    else:
        active = None
        if state == "awaiting_recipient" and sent is not None:
            active = moment - timestamp(sent) < timedelta(hours=REQUEST_HOURS)
        findings.append(rule("request_expiry", "trade", active, "상대 응답 없이 24시간이 지나면 교환 요청이 취소됩니다.",
                             source="official.expiry", state=state, requested_at=sent, valid_hours=REQUEST_HOURS))

    for scope, lines, side_qty in (("user", give, qty[0]), ("counterparty", receive, qty[1])):
        profile = profiles[scope]
        level, registered, gp = (profile.get(key) for key in ("hom_level", "transfer_id_registered", "gp_balance"))
        findings.extend((
            rule("hom_level", scope, None if level is None else level >= MIN_LEVEL,
                 "일반 교환에는 호무 레벨 10 이상이 필요합니다.", reported=level, minimum=MIN_LEVEL),
            rule("transfer_registered", scope, registered, "인계 ID 설정 여부를 확인합니다.", reported=registered),
            rule("postage", scope, None if gp is None else gp >= side_qty * POSTAGE_GP,
                 f"이쪽이 아이템을 보내려면 {side_qty * POSTAGE_GP} GP가 필요합니다.",
                 reported_gp=gp, required_gp=side_qty * POSTAGE_GP),
        ))
        inventory = profile.get("inventory") or {}
        tradeability = profile.get("tradeability") or {}
        for index, line in enumerate(lines, 1):
            item_id, amount, item = line["item_id"], line["quantity"], line["item"]
            held = inventory.get(item_id)
            can_send = tradeability.get(item_id)
            metadata = (item_source(item_id),) if item else ()
            findings.append(rule("duplicate_inventory", scope, None if held is None else held >= amount + 1,
                                 "교환 후 한 개를 남길 수 있는 보유 수량인지 확인합니다.",
                                 suffix=f".{index}", more=("policy.inventory", *metadata),
                                 item_id=item_id, supplied=held, required=amount + 1))
            origin = "reported" if can_send is not None else "unknown"
            if can_send is None and item and item["tradeable"] is not None:
                can_send, origin = item["tradeable"], "synthetic_catalog"
            message = ("게임 내 교환 가능 표시를 확인해 주세요." if can_send is None
                       else "입력에 기록된 아이템별 교환 가능 여부를 확인했습니다.")
            findings.append(check("item_tradeability", "official", outcome(can_send), scope, message,
                                  [f"input.{scope}", *metadata], suffix=f".{index}",
                                  item_id=item_id, reported=can_send, value_origin=origin))
    return findings


def all_match(values, wanted):
    if any(value is not None and value != wanted for value in values):
        return False
    return None if None in values else True


def personal_predicate(rule, profile, give, receive, moment):
    kind, value = rule["kind"], rule.get("value")
    match kind:
        case "same_quantity":
            return sum(x["quantity"] for x in give) == sum(x["quantity"] for x in receive)
        case "same_rarity":
            lhs, rhs = rarity_counts(give), rarity_counts(receive)
            return None if lhs is None or rhs is None else lhs == rhs
        case "wishlist_only":
            wishlist = profile.get("wishlist")
            return None if wishlist is None else all(x["item_id"] in wishlist for x in give)
        case "max_wish_gap":
            delta = wish_delta(give, receive, moment)
            return None if delta is None else abs(delta) <= value
        case "received_sale_status":
            return all_match([sale_state(x["item"], moment) for x in give], value)
        case "received_acquisition_route":
            return all_match([x["item"]["acquisition_route"] if x["item"] else None for x in give], value)
        case "forbid_received_item":
            return all(x["item_id"] != value for x in give)
        case "unparsed":
            return None


RULE_LABELS = {
    "same_quantity": "같은 개수", "same_rarity": "같은 희귀도 구성", "wishlist_only": "위시리스트에 있는 아이템",
    "max_wish_gap": "위시 차이 상한", "received_sale_status": "받는 아이템의 판매 상태",
    "received_acquisition_route": "받는 아이템의 획득 경로", "forbid_received_item": "받지 않는 아이템",
    "unparsed": "추가 확인이 필요한 마이룰",
}


def personal_checks(payload, give, receive, moment):
    profile = payload.get("counterparty") or {}
    rules = profile.get("rules")
    if rules is None:
        return [check("rules_not_reported", "personal", "unknown", "counterparty",
                      "상대 마이룰을 아직 확인하지 못했습니다.", ["input.counterparty"])], "unknown"
    if not rules:
        return [], "none_provided"
    item_sources = list(dict.fromkeys(item_source(x["item_id"]) for x in give + receive if x["item"]))
    findings = []
    from_catalog = {
        "same_rarity": set(item_sources),
        "max_wish_gap": set(item_sources),
        "received_sale_status": {item_source(x["item_id"]) for x in give if x["item"]},
        "received_acquisition_route": {item_source(x["item_id"]) for x in give if x["item"]},
    }
    for rule in rules:
        status = outcome(personal_predicate(rule, profile, give, receive, moment))
        if status == "fail" and rule["strength"] == "preferred":
            status = "preference_mismatch"
        label = RULE_LABELS[rule["kind"]]
        message = f"상대의 ‘{label}’ {'필수 조건' if rule['strength'] == 'required' else '선호'}을 확인합니다."
        findings.append(check(rule["kind"], "personal", status, "counterparty", message,
                              ["input.counterparty", *sorted(from_catalog.get(rule["kind"], ()))],
                              suffix=f".{rule['id']}", rule_id=rule["id"], strength=rule["strength"],
                              value=rule.get("value"), profile_text=rule.get("profile_text")))
    statuses = {x["status"] for x in findings}
    for test, summary in (("fail", "required_mismatch"), ("unknown", "unknown"),
                          ("preference_mismatch", "preference_mismatch")):
        if test in statuses:
            return findings, summary
    return findings, "matched"


def validate_trade(payload, give, receive, moment):
    official = official_checks(payload, give, receive, moment)
    personal, preference = personal_checks(payload, give, receive, moment)
    status = {finding["status"] for finding in official}
    summary = "blocked" if "fail" in status else "unknown" if "unknown" in status else "passed_on_inputs"
    return {"official_status": summary, "preference_status": preference, "checks": official + personal}
