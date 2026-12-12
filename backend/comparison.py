"""Factual observations about the two bundles. Adapted from the baseline engine's
comparison.py @ 3c05a23. Observations are not a verdict: wish counts are demand hints,
not prices, and no exchange ratio or weight is applied.
"""
from .catalog import ROUTES, RARITY_ORDER, SALE_LABEL, display_name, item_source_id, item_view, sale_state
from .checks import rarity_counts, wish_delta

WISH_FLAG_MULTIPLIER = 2

# signal topic -> domain_knowledge.json "disagreements"/"guidance" topics
TOPIC_LINKS = {"rarity": ("rarity_rate", "rarity"), "wish": ("wish_weight", "demand"),
               "sale": ("ended_rate", "supply"), "route": ("route",), "personal": ("personal",)}


def _group(item):
    return item.get("acquisition_subchannel") or item.get("acquisition_channel")


def _rarity_text(counts):
    return ", ".join(f"{r} {counts[r]}개" for r in reversed(RARITY_ORDER) if r in counts)


def compare(give, receive, moment):
    left_qty = sum(x["quantity"] for x in give)
    right_qty = sum(x["quantity"] for x in receive)
    item_ids = list(dict.fromkeys(item_source_id(x["item_id"]) for x in give + receive))
    signals, topics = [], set()

    def add(code, level, title, message, sources, topic=None):
        signals.append({"id": f"signal.{code}", "code": code, "level": level, "title": title,
                        "message": message, "source_ids": sources, "topic": topic})
        if topic:
            topics.add(topic)

    if left_qty != right_qty:
        add("different_quantities", "context", "주고받는 수량이 달라요",
            f"내가 {left_qty}개를 주고 {right_qty}개를 받는 제안이에요.", ["input.proposal"], "rarity")

    diff = wish_delta(give, receive, moment)
    if left_qty == right_qty == 1:
        a, b = give[0]["item"], receive[0]["item"]
        if diff is None:
            add("wish_unverified", "unknown", "위시 수를 나란히 비교할 수 없어요",
                "두 아이템의 위시 수가 같은 날짜에 관측되지 않았거나 비어 있어요.", item_ids, "wish")
        else:
            add("wish_observation", "context", "위시 수 관측값",
                f"{a['wish_observed_date']} 관측 기준으로 내가 주는 ‘{display_name(a)}’은 "
                f"{a['wish_count_current']:,}, 받는 ‘{display_name(b)}’은 {b['wish_count_current']:,}이에요. "
                "위시 수는 인기를 살피는 단서이고 가격이 아니에요.", item_ids, "wish")
    else:
        add("wish_bundle", "context", "묶음의 위시 수는 합산해서 비교하지 않아요",
            "여러 개를 주고받는 제안이라 위시 수 합계로 우열을 가리지 않았어요. 아래 표에서 아이템별 관측값을 확인해 주세요.",
            item_ids, "wish")

    left_rarity, right_rarity = rarity_counts(give), rarity_counts(receive)
    if left_rarity is not None and right_rarity is not None and left_rarity != right_rarity:
        higher = (left_qty == right_qty == 1 and RARITY_ORDER.index(next(iter(left_rarity)))
                  > RARITY_ORDER.index(next(iter(right_rarity))))
        if higher:
            add("give_higher_rarity", "caution", "내가 주는 아이템의 희귀도가 더 높아요",
                f"내가 주는 쪽은 {_rarity_text(left_rarity)}, 받는 쪽은 {_rarity_text(right_rarity)}예요. "
                "희귀도 순서는 고정 교환비가 아니니 위시와 획득 조건도 함께 봐 주세요.", item_ids, "rarity")
        else:
            add("rarity_composition_differs", "context", "희귀도 구성이 달라요",
                f"내가 주는 쪽은 {_rarity_text(left_rarity)}, 받는 쪽은 {_rarity_text(right_rarity)}예요.",
                item_ids, "rarity")

    left_groups = {_group(x["item"]) for x in give}
    right_groups = {_group(x["item"]) for x in receive}
    if left_groups != right_groups:
        add("acquisition_differs", "context", "획득 경로가 달라요",
            "양쪽 아이템을 얻는 방법이 달라요. 원래 가격·dd·구매 제한·복각 여부는 데이터에 없어서 추정하지 않았어요.",
            item_ids, "route")

    left_sales = {sale_state(x["item"], moment) for x in give}
    right_sales = {sale_state(x["item"], moment) for x in receive}
    if None in left_sales | right_sales:
        add("sale_unverified", "unknown", "판매 상태를 확인할 수 없는 아이템이 있어요",
            "평가일 기준으로 판매 기간 정보가 없는 아이템이 있어요.", item_ids, "sale")
    known_left, known_right = left_sales - {None}, right_sales - {None}
    if known_left and known_right and known_left != known_right:
        text = lambda states: "·".join(SALE_LABEL[s] for s in sorted(states))
        add("sale_status_differs", "context", "판매 상태가 달라요",
            f"평가일 기준으로 내가 주는 쪽은 {text(known_left)}, 받는 쪽은 {text(known_right)}이에요. "
            "판매 종료가 다시 판매되지 않는다는 뜻은 아니에요.", item_ids, "sale")

    if diff is not None and diff > 0 and left_rarity is not None and left_rarity == right_rarity:
        a, b = give[0]["item"], receive[0]["item"]
        if (b["wish_count_current"] > 0
                and a["wish_count_current"] >= WISH_FLAG_MULTIPLIER * b["wish_count_current"]
                and _group(a) == _group(b) and a["category_key"] == b["category_key"]
                and left_sales == right_sales and None not in left_sales):
            add("give_higher_wish", "caution", "내가 주는 아이템의 위시 수가 훨씬 많아요",
                f"희귀도·카테고리·획득 경로·판매 상태가 같은 두 아이템인데, 내가 주는 쪽 위시가 "
                f"{a['wish_count_current']:,}, 받는 쪽이 {b['wish_count_current']:,}이에요. "
                "위시 차이를 얼마나 볼지는 사람마다 달라요.", [*item_ids, "policy.comparison"], "wish")

    def rows(lines):
        return [{**item_view(x["item"], moment), "quantity": x["quantity"]} for x in lines]

    return {"give": rows(give), "receive": rows(receive),
            "give_quantity": left_qty, "receive_quantity": right_qty,
            "wish_delta_give_minus_receive": diff, "signals": signals,
            "topics": sorted(topics | {ROUTES.get(x["item"]["acquisition_channel"]) for x in give + receive}
                             & {"limited", "yami"})}
