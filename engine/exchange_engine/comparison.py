"""Directional observations over catalog snapshots."""

from collections import Counter
from .catalog import RARITIES

from .contract import KST
WISH_FLAG_MULTIPLIER = 2


def item_source(item_id):
    return f"item:{item_id}"


def sale_state(item, moment):
    """Sale status on the evaluation day (KST).

    Recomputed from the observed sale period when both dates exist, so the result does not
    depend on running on the snapshot date. Otherwise the snapshot label is used only on its
    own reference date.
    """
    if not item:
        return None
    today = moment.astimezone(KST).date().isoformat()
    if item["sale_status"] == "not_applicable":
        return "not_applicable"
    start, end = item.get("sale_start_on"), item.get("sale_end_on")
    if start and end:
        return "upcoming" if today < start else "on_sale" if today <= end else "ended"
    if item["reference_date"] != today:
        return None
    return item["sale_status"]


def rarity_counts(lines):
    counts = Counter()
    for line in lines:
        item = line["item"]
        if item is None or item["rarity"] is None:
            return None
        counts[item["rarity"]] += line["quantity"]
    return dict(counts)


def wish_delta(give, receive, moment):
    if sum(line["quantity"] for line in give) != 1 or sum(line["quantity"] for line in receive) != 1:
        return None
    left, right = give[0]["item"], receive[0]["item"]
    if not left or not right or left["wish_count"] is None or right["wish_count"] is None:
        return None
    observed = left["wish_observed_on"]
    if observed is None or observed != right["wish_observed_on"] or observed > moment.astimezone(KST).date().isoformat():
        return None
    return left["wish_count"] - right["wish_count"]


def compare(give, receive, moment):
    left_qty = sum(row["quantity"] for row in give)
    right_qty = sum(row["quantity"] for row in receive)
    all_lines = give + receive
    item_ids = list(dict.fromkeys(item_source(line["item_id"]) for line in all_lines
                                  if line["item"] is not None))
    signals = []
    topics = set()

    def add(code, level, message, sources):
        signals.append({"id": f"signal.{code}", "code": code, "level": level,
                        "message": message, "source_ids": sources})

    if left_qty != right_qty:
        add("different_quantities", "context", f"내가 {left_qty}개를 주고 {right_qty}개를 받는 제안입니다.",
            ["input.proposal"])
        topics.add("quantity")

    missing = [line for line in all_lines if not line["item"] or
               any(line["item"][key] is None for key in ("rarity", "acquisition_route", "category_key"))]
    if missing:
        add("missing_item_metadata", "unknown", "일부 아이템의 희귀도나 획득 경로 등 카탈로그 정보가 비어 있습니다.",
            ["input.proposal", *item_ids])

    diff = wish_delta(give, receive, moment)
    if left_qty == right_qty == 1:
        if diff is None:
            add("wish_unverified", "unknown", "위시 수를 비교하려면 양쪽의 수치와 동일한 관측일을 확인해 주세요.", item_ids)
        else:
            a, b = give[0]["item"], receive[0]["item"]
            add("wish_observation", "context",
                f"{a['wish_observed_on']} 관측 위시 수는 내 아이템 {a['wish_count']:,}, 상대 아이템 {b['wish_count']:,}입니다.",
                item_ids)
        topics.add("wish")

    left_rarity, right_rarity = rarity_counts(give), rarity_counts(receive)
    if left_rarity is not None and right_rarity is not None and left_rarity != right_rarity:
        higher = (left_qty == right_qty == 1 and
                  RARITIES.index(next(iter(left_rarity))) > RARITIES.index(next(iter(right_rarity))))
        add("give_higher_rarity" if higher else "rarity_composition_differs",
            "caution" if higher else "context",
            "내가 주는 아이템의 희귀도가 더 높습니다. 위시와 획득 조건도 함께 확인해 보세요." if higher else
            "두 묶음의 희귀도 구성이 다릅니다. 수량과 각 아이템의 획득 조건을 함께 확인해 보세요.",
            item_ids)
        topics.update(("rarity", "rarity_rate"))

    def grouping(item):
        return item["acquisition_subtype"] or item["acquisition_route"]

    left_items = [line["item"] for line in give if line["item"]]
    right_items = [line["item"] for line in receive if line["item"]]
    left_groups = {grouping(item) for item in left_items if grouping(item)}
    right_groups = {grouping(item) for item in right_items if grouping(item)}
    if left_groups and right_groups and left_groups != right_groups:
        add("acquisition_differs", "context", "양쪽 아이템의 획득 경로가 다릅니다. 재판매 여부와 입수 조건을 확인해 보세요.",
            item_ids)
        topics.add("route")
    routes = {item["acquisition_route"] for item in left_items + right_items}
    topics.update(routes & {"limited", "yami"})

    left_sales = {sale_state(line["item"], moment) for line in give}
    right_sales = {sale_state(line["item"], moment) for line in receive}
    if None in left_sales | right_sales:
        add("sale_unverified", "unknown", "평가일 기준으로 일부 아이템의 판매 상태를 확인할 수 없습니다.", item_ids)
    if (left_sales - {None} and right_sales - {None} and
            left_sales - {None} != right_sales - {None}):
        add("sale_status_differs", "context", "두 묶음에 서로 다른 판매 상태의 아이템이 있습니다.", item_ids)
        topics.add("sale")
        if "ended" in left_sales | right_sales and "on_sale" in left_sales | right_sales:
            topics.add("ended_rate")

    if diff is not None and diff > 0 and left_rarity is not None and left_rarity == right_rarity:
        a, b = give[0]["item"], receive[0]["item"]
        if (b["wish_count"] > 0 and a["wish_count"] >= WISH_FLAG_MULTIPLIER * b["wish_count"] and
                grouping(a) is not None and grouping(a) == grouping(b) and
                a["category_key"] is not None and a["category_key"] == b["category_key"] and
                left_sales == right_sales and None not in left_sales):
            add("give_higher_wish", "caution", "비교 가능한 관측치에서 내 아이템의 위시 수 차이가 큽니다. 교환 전에 다시 확인해 보세요.",
                [*item_ids, "policy.comparison"])

    levels = {signal["level"] for signal in signals}
    status = "review" if "caution" in levels else "limited_data" if "unknown" in levels else "no_flag"
    return {"give": give, "receive": receive, "give_quantity": left_qty, "receive_quantity": right_qty,
            "wish_delta_user_minus_counterparty": diff, "review_status": status, "signals": signals}, topics
