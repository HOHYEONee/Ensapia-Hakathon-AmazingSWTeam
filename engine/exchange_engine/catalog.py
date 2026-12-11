"""Catalog projection and provenance for Orca snapshots."""

import hashlib
import json
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RARITIES = ("N", "R", "SR")
ROUTES = ("gacha", "limited", "yami", "gift")
SALE_STATES = ("on_sale", "ended", "not_applicable", "upcoming")

FIELDS = (
    "item_id", "name_ja", "name_ko", "rarity", "wish_count", "wish_observed_on",
    "acquisition_route", "acquisition_subtype", "category_key", "sale_start_on",
    "sale_end_on", "sale_status", "reference_date", "source_url",
    "source_observed_on", "retrieved_at",
)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def fingerprint(data):
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


V2_ROUTES = {"regular_gacha": "gacha", "limited_bazaar_nuts": "limited", "yami_shop": "yami", "free_promo": "gift"}
V2_SALE = {"on_sale": "on_sale", "ended_under_1y": "ended", "ended_over_1y": "ended",
           "non_standard_period": "not_applicable"}


def from_dataset_v2(raw):
    """Map a livly_dataset v2 record (items.json) onto the engine catalog fields."""
    return {
        "item_id": raw.get("item_id"), "name_ja": raw.get("name_ja"), "name_ko": raw.get("name_ko"),
        "rarity": raw.get("rarity"), "wish_count": raw.get("wish_count_current"),
        "wish_observed_on": raw.get("wish_observed_date"),
        "acquisition_route": V2_ROUTES.get(raw.get("acquisition_channel")),
        "acquisition_subtype": raw.get("acquisition_subchannel"), "category_key": raw.get("category_key"),
        "sale_start_on": raw.get("sale_start_date"), "sale_end_on": raw.get("sale_end_date"),
        "sale_status": V2_SALE.get(raw.get("sale_status")),
        "reference_date": raw.get("reference_date_for_calculations"), "source_url": raw.get("detail_url"),
        "source_observed_on": raw.get("source_observed_date"), "retrieved_at": raw.get("crawled_at"),
        "origin": "orca_games",
    }


def normalize_item(raw):
    if "wish_count_current" in raw and "acquisition_channel" in raw:
        raw = from_dataset_v2(raw)
    item = {field: raw.get(field) for field in FIELDS}
    origin = raw.get("origin")
    if origin is None and raw.get("data_source") == "Orca Games":
        origin = "orca_games"
    if origin not in ("orca_games", "synthetic"):
        raise ValueError("catalog item origin must be Orca Games or synthetic")
    item["origin"] = origin
    if not all(isinstance(item[key], str) and item[key].strip() for key in ("item_id", "name_ja")):
        raise ValueError("catalog item requires item_id and name_ja")
    if origin == "orca_games":
        url = urlsplit(item["source_url"] or "")
        if url.scheme != "https" or url.netloc != "orca-games.net" or not url.path.startswith("/livly/item/"):
            raise ValueError(f"missing Orca item URL for {item['item_id']}")
    item["rarity"] = item["rarity"] if item["rarity"] in RARITIES else None
    item["acquisition_route"] = item["acquisition_route"] if item["acquisition_route"] in ROUTES else None
    state = item["sale_status"]
    if state in ("ended_ge_1y", "ended_lt_1y"):
        state = "ended"
    item["sale_status"] = state if state in SALE_STATES else None
    count = item["wish_count"]
    if count is not None and (type(count) is not int or count < 0):
        raise ValueError(f"invalid wish_count for {item['item_id']}")
    for key in ("wish_observed_on", "reference_date", "sale_start_on", "sale_end_on", "source_observed_on"):
        if item[key] is not None and date.fromisoformat(item[key]).isoformat() != item[key]:
            raise ValueError(f"invalid date for {item['item_id']}: {key}")
    if item["sale_start_on"] and item["sale_end_on"] and item["sale_start_on"] > item["sale_end_on"]:
        raise ValueError(f"invalid sale period for {item['item_id']}")
    # Orca snapshot labels do not certify an in-game permission.
    verified = raw.get("tradeable") if origin == "synthetic" else None
    if verified is not None and type(verified) is not bool:
        raise ValueError("synthetic tradeable must be boolean or null")
    item["tradeable"] = verified
    return item


def load_catalog(path=DATA / "orca_items.json"):
    rows = read_json(path)
    if not isinstance(rows, list) or not rows:
        raise ValueError("catalog must be a non-empty JSON array")
    catalog = {}
    for raw in rows:
        item = normalize_item(raw)
        item_id = item["item_id"]
        if item_id in catalog:
            raise ValueError(f"duplicate catalog item_id: {item_id}")
        catalog[item_id] = item
    return catalog
