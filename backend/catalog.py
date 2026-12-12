"""Read-only view over dataset/items.json. Nothing here invents or estimates values."""
from datetime import timedelta, timezone
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))

# Same projections as the Q1 generator / baseline engine (contract rule values).
ROUTES = {"regular_gacha": "gacha", "limited_bazaar_nuts": "limited",
          "yami_shop": "yami", "free_promo": "gift"}
ROUTE_LABEL = {"gacha": "일반 가챠", "limited": "한정 판매", "yami": "야미 상점", "gift": "배포·특전"}
SALE = {"on_sale": "on_sale", "ended_under_1y": "ended",
        "ended_over_1y": "ended", "non_standard_period": "not_applicable"}
SALE_LABEL = {"on_sale": "판매 중", "ended": "판매 종료", "upcoming": "판매 예정",
              "not_applicable": "판매 기간 없음", None: "판매 상태 미확인"}
RARITY_ORDER = ("N", "R", "SR")
TIER_LABEL = {"high": "상위", "mid": "중간", "low": "하위", None: "미확인"}
TREND_LABEL = {"rising": "상승", "falling": "하락", "stable": "유지", None: "미확인"}


def load_items(path=None):
    rows = json.loads(Path(path or ROOT / "dataset/items.json").read_text(encoding="utf-8"))
    return {row["item_id"]: row for row in rows}


def display_name(item):
    return item.get("name_ko") or item.get("name_ja") or item["item_id"]


def sale_state(item, moment):
    """Sale status on the evaluation day (KST), recomputed from observed dates.

    Returns None when the dates are missing and the snapshot is from another day:
    an old snapshot label is not treated as today's fact.
    """
    day = moment.astimezone(KST).date().isoformat()
    status = SALE.get(item["sale_status"])
    if status == "not_applicable":
        return "not_applicable"
    start, end = item.get("sale_start_date"), item.get("sale_end_date")
    if start and end:
        return "upcoming" if day < start else "on_sale" if day <= end else "ended"
    return status if item.get("reference_date_for_calculations") == day else None


def item_source_id(item_id):
    return f"item:{item_id}"


def item_view(item, moment=None):
    """Display projection. No official image is redistributed; detail_url links to the source."""
    route = ROUTES.get(item["acquisition_channel"])
    view = {
        "item_id": item["item_id"],
        "name": display_name(item),
        "name_ja": item.get("name_ja"),
        "name_is_translated": item.get("name_ko_source") == "translated",
        "rarity": item.get("rarity"),
        "category": item.get("normalized_category"),
        "category_key": item.get("category_key"),
        "wish_count": item.get("wish_count_current"),
        "wish_delta": item.get("wish_count_delta"),
        "wish_trend": item.get("wish_count_trend"),
        "wish_trend_label": TREND_LABEL.get(item.get("wish_count_trend"), "미확인"),
        "wish_percentile_in_rarity": item.get("wish_percentile_in_rarity"),
        "wish_tier": item.get("wish_tier_in_rarity"),
        "wish_tier_label": TIER_LABEL.get(item.get("wish_tier_in_rarity"), "미확인"),
        "wish_observed_date": item.get("wish_observed_date"),
        "route": route,
        "route_label": item.get("acquisition_channel_ko") or ROUTE_LABEL.get(route, "미확인"),
        "source_name": item.get("gacha_or_source_name"),
        "sale_start_date": item.get("sale_start_date"),
        "sale_end_date": item.get("sale_end_date"),
        "snapshot_sale_status": SALE.get(item["sale_status"]),
        "is_limited": item.get("is_limited"),
        "detail_url": item.get("detail_url"),
        "source_id": item_source_id(item["item_id"]),
    }
    if moment is not None:
        state = sale_state(item, moment)
        view["sale_state"] = state
        view["sale_label"] = SALE_LABEL[state]
    return view


def item_source(item):
    return {
        "kind": "dataset",
        "title": f"Orca Games 위시 도감 · {display_name(item)}",
        "url": item.get("detail_url"),
        "summary": (f"희귀도 {item.get('rarity')}, 위시 {item.get('wish_count_current'):,} "
                    f"({item.get('wish_observed_date')} 관측), 획득 경로 "
                    f"{item.get('acquisition_channel_ko')}. 비공식 팬 도감의 공개 관측치입니다."),
        "verified_on": item.get("source_observed_date"),
    }
