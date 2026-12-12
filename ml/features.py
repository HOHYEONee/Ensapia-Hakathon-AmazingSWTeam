"""Deterministic train/serve features from the counterparty perspective.

No labels, scenario tags, IDs, text-derived teacher reasons, or eligibility
outcomes enter the feature vector. None means unknown, not zero.
"""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import math

from contracts import ContractValidator, ContractError

VERSION = "1.0.0"
PERSONAS = tuple(f"P{i}" for i in range(1, 9))
KST = timezone(timedelta(hours=9))
ROUTES = {"regular_gacha": "gacha", "limited_bazaar_nuts": "limited",
          "yami_shop": "yami", "free_promo": "gift"}
RARITIES = ("SR", "R", "N")
RULE_KINDS = ("same_quantity", "same_rarity", "wishlist_only", "max_wish_gap",
              "received_sale_status", "received_acquisition_route",
              "forbid_received_item", "unparsed")
RESULTS = ("pending", "accepted", "completed", "rejected", "cancelled", "expired")


def _day(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(KST).date()


def _sale(item, day):
    if item["sale_status"] == "non_standard_period":
        return "not_applicable"
    start, end = item["sale_start_date"], item["sale_end_date"]
    if start and end:
        current = day.isoformat()
        return "upcoming" if current < start else "on_sale" if current <= end else "ended"
    if item["reference_date_for_calculations"] == day.isoformat():
        return "on_sale" if item["sale_status"] == "on_sale" else "ended"
    return None


def _available(item, field, day):
    observed = item["wish_observed_date"]
    if not observed or observed > day.isoformat():
        return None
    if field == "wish_count_change_rate":
        previous = item["wish_previous_date"]
        if not previous or previous > day.isoformat():
            return None
    return item[field]


def _bundle(lines, catalog, day):
    counts = Counter()
    for line in lines:
        counts[line["item_id"]] += line["quantity"]
    result = []
    for item_id, qty in sorted(counts.items()):
        item = catalog[item_id]
        if item["source_observed_date"] > day.isoformat():
            raise ContractError(f"evaluated_at: 평가 시각({day.isoformat()})이 아이템 데이터 기준일"
                                f"({item['source_observed_date']})보다 앞서요. 기기의 날짜와 시간을 확인해 주세요.")
        result.append((item, qty))
    return result


def _qty(bundle):
    return sum(q for _, q in bundle)


def _rarity(bundle):
    return Counter({r: sum(q for i, q in bundle if i["rarity"] == r) for r in RARITIES})


def _sum_known(bundle, field, day):
    values = [(_available(i, field, day), q) for i, q in bundle]
    return None if any(v is None for v, _ in values) else sum(v*q for v, q in values)


def _side(bundle, day):
    qty = _qty(bundle)
    result = {"quantity": qty, "distinct": len(bundle), "tree_qty": sum(
        q for i, q in bundle if i["category_key"] == "island_tree")}
    result.update({f"rarity_{k}": v for k, v in _rarity(bundle).items()})
    for route in ROUTES.values():
        result[f"route_{route}"] = sum(q for i, q in bundle if ROUTES[i["acquisition_channel"]] == route)
    for state in ("on_sale", "ended", "not_applicable", "upcoming", None):
        result[f"sale_{state or 'unknown'}"] = sum(q for i, q in bundle if _sale(i, day) == state)
    for state in (True, False, None):
        result[f"limited_{str(state).lower()}"] = sum(q for i, q in bundle if i["is_limited"] is state)
    for name, field in (("wish", "wish_count_current"), ("percentile", "wish_percentile_in_rarity"),
                        ("wish_change", "wish_count_change_rate")):
        pairs = [(_available(i, field, day), q) for i, q in bundle]
        known = [(v, q) for v, q in pairs if v is not None]
        n = sum(q for _, q in known)
        result[f"{name}_known_fraction"] = n / qty
        result[f"{name}_mean"] = sum(v*q for v, q in known)/n if n else None
        result[f"{name}_max"] = max((v for v, _ in known), default=None)
        if name == "wish":
            result["wish_sum"] = sum(v*q for v, q in known) if n == qty else None
    result["high_wish_qty"] = sum(q for i, q in bundle if _available(i, "wish_tier_in_rarity", day) == "high")
    result["wish_tier_unknown_qty"] = sum(q for i, q in bundle if _available(i, "wish_tier_in_rarity", day) is None)
    ended = [(day-date.fromisoformat(i["sale_end_date"])).days for i, _ in bundle
             if i["sale_end_date"] and _sale(i, day) == "ended"]
    result["oldest_sale_end_days"] = max(ended, default=None)
    return result


def _all_match(values, expected):
    if any(v is not None and v != expected for v in values):
        return False
    return None if None in values else True


def rule_predicate(rule, receives, gives, wishlist, day):
    """Personal-rule facts only, aligned with Q1; None means undecidable."""
    kind, value = rule["kind"], rule.get("value")
    if kind == "same_quantity":
        return _qty(receives) == _qty(gives)
    if kind == "same_rarity":
        return _rarity(receives) == _rarity(gives)
    if kind == "wishlist_only":
        return None if wishlist is None else all(i["item_id"] in wishlist for i, _ in receives)
    if kind == "max_wish_gap":
        if _qty(receives) != 1 or _qty(gives) != 1:
            return None
        a, b = receives[0][0], gives[0][0]
        if a["wish_observed_date"] != b["wish_observed_date"]:
            return None
        x, y = (_available(i, "wish_count_current", day) for i in (a, b))
        return None if x is None or y is None else abs(x-y) <= value
    if kind == "received_sale_status":
        return _all_match([_sale(i, day) for i, _ in receives], value)
    if kind == "received_acquisition_route":
        return _all_match([ROUTES[i["acquisition_channel"]] for i, _ in receives], value)
    if kind == "forbid_received_item":
        return all(i["item_id"] != value for i, _ in receives)
    return None


class FeatureExtractor:
    def __init__(self, *, validator=None):
        self.validator = validator or ContractValidator()

    def prepare(self, envelope, *, scenario=False):
        """Return persona-independent features and independently computed mandatory conflicts."""
        self.validator.validate("trade_scenario" if scenario else "trade_request", envelope)
        payload = envelope["engine_request"]
        day = _day(payload["evaluated_at"])
        receives = _bundle(payload["proposal"]["give"], self.validator.items, day)
        gives = _bundle(payload["proposal"]["receive"], self.validator.items, day)
        incoming, outgoing = _side(receives, day), _side(gives, day)
        features = {f"{prefix}_{k}": v for prefix, side in (("receives", incoming), ("gives", outgoing))
                    for k, v in side.items()}
        for k in ("quantity", "distinct", "rarity_SR", "rarity_R", "rarity_N", "wish_sum",
                  "wish_mean", "wish_max", "percentile_mean", "percentile_max", "high_wish_qty",
                  "limited_true", "sale_ended"):
            a, b = incoming[k], outgoing[k]
            features[f"delta_{k}"] = None if a is None or b is None else a-b
        a, b = incoming["wish_sum"], outgoing["wish_sum"]
        features["log_wish_ratio"] = None if a is None or b is None else math.log1p(a)-math.log1p(b)
        profile = payload.get("counterparty") or {}
        wishlist = profile.get("wishlist")
        features["wishlist_known"] = int(wishlist is not None)
        features["wishlist_size"] = None if wishlist is None else len(wishlist)
        for prefix, bundle in (("receives", receives), ("gives", gives)):
            features[f"{prefix}_wishlist_fraction"] = None if wishlist is None else (
                sum(q for i, q in bundle if i["item_id"] in wishlist) / _qty(bundle))
        rules = profile.get("rules")
        features["rules_known"] = int(rules is not None)
        features["rules_text_present"] = int(bool(envelope["counterparty_rules_text"]))
        counts = Counter()
        conflicts = []
        for rule in rules or []:
            outcome = rule_predicate(rule, receives, gives, wishlist, day)
            status = "unknown" if outcome is None else "pass" if outcome else "fail"
            counts[(rule["strength"], status)] += 1
            counts[rule["kind"]] += 1
            if rule["strength"] == "required" and outcome is False:
                conflicts.append(rule["id"])
        for strength in ("required", "preferred"):
            for status in ("pass", "fail", "unknown"):
                features[f"rules_{strength}_{status}"] = None if rules is None else counts[(strength, status)]
        for kind in RULE_KINDS:
            features[f"rule_kind_{kind}"] = None if rules is None else counts[kind]
        history = envelope["counterparty_history"]
        features["history_known"] = int(history is not None)
        features["history_count"] = None if history is None else len(history)
        for status in RESULTS:
            features[f"history_{status}_count"] = None if history is None else sum(h["result"] == status for h in history)
        # History outcomes are contextual observations, not proof of the actor's preferences.
        return features, tuple(sorted(conflicts))

    def extract(self, envelope, persona_id, *, scenario=False):
        if persona_id not in PERSONAS:
            raise ContractError("unknown persona_id")
        features, _ = self.prepare(envelope, scenario=scenario)
        return {"persona_id": persona_id, **features}
