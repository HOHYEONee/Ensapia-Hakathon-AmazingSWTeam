"""Q1 balanced scenario generator; adapted from upstream commit 3c05a238fb68e161313cd9f41402774827d38f0f.

Produces the shared v1.1 envelope; no baseline engine or duplicate schema.
See README for the original data migration and generation commands.
"""

import argparse
import copy
import hashlib
import json
import random
import sys
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone, timedelta

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from contracts import ContractValidator, ContractError, canonical_group_id
from contracts.validation import read_jsonl

KST = timezone(timedelta(hours=9))
ROUTES = {"regular_gacha": "gacha", "limited_bazaar_nuts": "limited",
          "yami_shop": "yami", "free_promo": "gift"}
SALE = {"on_sale": "on_sale", "ended_under_1y": "ended",
        "ended_over_1y": "ended", "non_standard_period": "not_applicable"}


def timestamp(value):
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError("evaluation timestamp needs a timezone")
    return moment


def sale_state(item, moment):
    day = moment.astimezone(KST).date().isoformat()
    if item["sale_status"] == "not_applicable":
        return "not_applicable"
    start, end = item["sale_start_on"], item["sale_end_on"]
    if start and end:
        return "upcoming" if day < start else "on_sale" if day <= end else "ended"
    return item["sale_status"] if item["reference_date"] == day else None


def load_catalog(path):
    """Small sampling-only projection; the real catalog stays in dataset/items.json."""
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    return {r["item_id"]: {
        "item_id": r["item_id"], "rarity": r["rarity"], "category_key": r["category_key"],
        "wish_count": r["wish_count_current"], "wish_observed_on": r["wish_observed_date"],
        "acquisition_route": ROUTES[r["acquisition_channel"]], "sale_status": SALE[r["sale_status"]],
        "sale_start_on": r["sale_start_date"], "sale_end_on": r["sale_end_date"],
        "reference_date": r["reference_date_for_calculations"],
    } for r in rows}


def personal_predicate(rule, profile, give, receive, moment):
    """Q1 sampling classification only; not a Q2 judgment or a label."""
    kind, value = rule["kind"], rule.get("value")
    qty = lambda side: sum(x["quantity"] for x in side)
    if kind == "same_quantity":
        return qty(give) == qty(receive)
    if kind == "same_rarity":
        def rarity(side):
            counts = Counter()
            for line in side:
                if line["item"]["rarity"] is None:
                    return None
                counts[line["item"]["rarity"]] += line["quantity"]
            return counts
        a, b = rarity(give), rarity(receive)
        return None if a is None or b is None else a == b
    if kind == "wishlist_only":
        wl = profile.get("wishlist")
        return None if wl is None else all(x["item_id"] in wl for x in give)
    if kind == "max_wish_gap":
        if qty(give) != 1 or qty(receive) != 1:
            return None
        a, b = give[0]["item"], receive[0]["item"]
        if (a["wish_count"] is None or b["wish_count"] is None
                or not a["wish_observed_on"] or a["wish_observed_on"] != b["wish_observed_on"]
                or a["wish_observed_on"] > moment.astimezone(KST).date().isoformat()):
            return None
        return abs(a["wish_count"] - b["wish_count"]) <= value
    if kind in ("received_sale_status", "received_acquisition_route"):
        vals = [sale_state(x["item"], moment) if kind == "received_sale_status"
                else x["item"]["acquisition_route"] for x in give]
        return False if any(v is not None and v != value for v in vals) else None if None in vals else True
    if kind == "forbid_received_item":
        return all(x["item_id"] != value for x in give)
    return None


GENERATOR_VERSION = "2.1.0"
DEFAULT_DATASET = ROOT / "dataset" / "items.json"
DEFAULT_EVALUATED_AT = "2026-11-08T12:00:00+09:00"  # = wish observation date of items.json
DEFAULT_SEED = 20261108
PILOT = 20
POOL_COMPOSITIONS = 1600     # fixed, independent of --count (prefix stability)
CONTEXTS_PER_COMPOSITION = 3
REVERSE_EVERY = 10           # every 10th normal slot is a direction-swapped twin of an earlier one

ITEM_LIMIT, POSTAGE_GP, MIN_LEVEL = 8, 30, 10   # official trade help

SHAPES = ("1:1", "1:N", "N:1", "N:M")
WISHLIST_STATES = ("match", "partial", "none", "unknown")
RULE_STATES = ("none", "satisfied", "violated", "unknown")
WISH_RELATIONS = ("similar", "moderate_gap", "large_gap")
VIOLATIONS = ("level_below_10", "gp_insufficient", "no_duplicate_left", "not_friends",
              "transfer_not_registered", "over_8_one_side", "item_not_tradeable")
UNKNOWNS = ("gp_missing", "inventory_missing", "tradeability_missing", "friendship_missing",
            "level_missing", "combined_over_8")
BOUNDARY_TAGS = ("rarity_and_wish_point_opposite_ways", "same_rarity_large_wish_gap",
                 "ended_vs_on_sale_with_wish_gap", "matched_except_route", "quantity_vs_popularity",
                 "yami_on_one_side", "only_preference_rule_broken", "tree_local_rule_unparsed")
RULE_KINDS = ("same_rarity", "same_quantity", "wishlist_only", "max_wish_gap", "received_sale_status",
              "received_acquisition_route", "forbid_received_item", "unparsed")

RULE_TEXT = {
    "same_rarity": "같은 레어도끼리 교환해요",
    "same_quantity": "같은 개수로만 교환해요",
    "wishlist_only": "위시리스트에 있는 아이템만 받아요",
    "max_wish_gap": "위시 수 차이가 {value} 이하일 때만 교환해요",
    "received_sale_status": "{label} 아이템만 받아요",
    "received_acquisition_route": "{label} 아이템만 받아요",
    "forbid_received_item": "이 아이템은 받지 않아요",
}
SALE_LABEL = {"on_sale": "판매 중인", "ended": "판매 종료된", "not_applicable": "가챠 외"}
ROUTE_LABEL = {"gacha": "일반 가챠", "limited": "한정 판매", "yami": "야미 상점", "gift": "배포·특전"}
# Free-text local rules seen in the community. Chosen to fit the items in the trade.
UNPARSED = {
    "tree": "나무는 나무끼리만 교환해요",
    "yami": "야미는 dd 기준으로 봐요",
    "limited": "바자 아이템은 바자끼리 우선",
    "ended": "폐반 우대해요",
    "general": ("구성 보고 판단할게요", "같은 테마끼리 우선이에요", "위시 차이가 크면 사양할게요"),
}


UNPARSED_TEXTS = (UNPARSED["tree"], UNPARSED["yami"], UNPARSED["limited"], UNPARSED["ended"], *UNPARSED["general"])


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------------ items

class Items:
    def __init__(self, dataset_path, moment):
        self.path = Path(dataset_path)
        self.raw_bytes = self.path.read_bytes()
        self.catalog = load_catalog(self.path)
        self.moment = moment
        self.ids = sorted(self.catalog)
        raw = {r["item_id"]: r for r in json.loads(self.raw_bytes.decode("utf-8"))}
        self.tier = {i: raw[i].get("wish_tier_in_rarity") for i in self.ids}
        self.sale = {i: sale_state(self.catalog[i], moment) for i in self.ids}

    def __getitem__(self, item_id):
        return self.catalog[item_id]

    def where(self, pred):
        return [i for i in self.ids if pred(i, self.catalog[i])]


# ------------------------------------------------------------ composition

def pick_side(rng, pool, units, min_lines=1):
    pool = sorted(set(pool))
    if units == 1 or not pool:
        return [[rng.choice(pool), 1]] if pool else None
    lines = max(min_lines, rng.choice((1, 2, 2, 3)))
    lines = min(lines, units, len(pool), 3)
    if lines < min_lines:
        return None
    chosen = rng.sample(pool, lines)
    qty = [1] * lines
    for _ in range(units - lines):
        qty[rng.randrange(lines)] += 1
    return [[i, q] for i, q in zip(chosen, qty)]


def compose(rng, items):
    """One composition from a randomly chosen design strategy. Returns (give, receive) or None."""
    shape = rng.choice(SHAPES)
    strategy = rng.choice(("random", "same_rarity", "same_route", "tree_only", "tree_mixed",
                           "similar_wish", "low_bundle_vs_high_single", "ended_vs_on_sale",
                           "rarity_up_wish_down", "yami_vs_other"))
    c = items.catalog
    lu = 1 if shape[0] == "1" else rng.choice((2, 2, 3, 3, 4))
    ru = 1 if shape[2] == "1" else rng.choice((2, 2, 3, 3, 4))
    lp = rp = items.ids
    if strategy == "same_rarity":
        r = rng.choice(("N", "R", "SR"))
        lp = rp = items.where(lambda i, x: x["rarity"] == r)
    elif strategy == "same_route":
        r = rng.choice(("gacha", "limited", "yami", "gift"))
        lp = rp = items.where(lambda i, x: x["acquisition_route"] == r)
    elif strategy == "tree_only":
        lp = rp = items.where(lambda i, x: x["category_key"] == "island_tree")
    elif strategy == "tree_mixed":
        trees = items.where(lambda i, x: x["category_key"] == "island_tree")
        others = items.where(lambda i, x: x["category_key"] != "island_tree")
        lp, rp = (trees, others) if rng.random() < 0.5 else (others, trees)
    elif strategy == "similar_wish":
        w = c[rng.choice(items.ids)]["wish_count"]
        lp = rp = items.where(lambda i, x: w and 0.75 <= x["wish_count"] / w <= 1.33)
    elif strategy == "low_bundle_vs_high_single":
        high = items.where(lambda i, x: items.tier[i] == "high")
        low = items.where(lambda i, x: items.tier[i] == "low")
        if rng.random() < 0.5:
            give, receive = [[rng.choice(high), 1]], pick_side(rng, low, rng.choice((2, 3, 4)))
        else:
            give, receive = pick_side(rng, low, rng.choice((2, 3, 4))), [[rng.choice(high), 1]]
        return give, receive
    elif strategy == "ended_vs_on_sale":
        ended = items.where(lambda i, x: items.sale[i] == "ended")
        on = items.where(lambda i, x: items.sale[i] == "on_sale")
        lp, rp = (ended, on) if rng.random() < 0.5 else (on, ended)
    elif strategy == "rarity_up_wish_down":
        order = {"N": 0, "R": 1, "SR": 2}
        for _ in range(40):
            a, b = rng.sample(items.ids, 2)
            if order[c[a]["rarity"]] > order[c[b]["rarity"]] and c[a]["wish_count"] < c[b]["wish_count"]:
                return ([[a, 1]], [[b, 1]]) if rng.random() < 0.5 else ([[b, 1]], [[a, 1]])
        return None
    elif strategy == "yami_vs_other":
        yami = items.where(lambda i, x: x["acquisition_route"] == "yami")
        other = items.where(lambda i, x: x["acquisition_route"] != "yami")
        lp, rp = (yami, other) if rng.random() < 0.5 else (other, yami)
    # Give side with several distinct items now and then, so that "partial" wishlists are possible.
    give = pick_side(rng, lp, lu, min_lines=2 if lu > 1 and rng.random() < 0.6 else 1)
    if not give:
        return None
    rp = [i for i in rp if i not in {g for g, _ in give}]
    receive = pick_side(rng, rp, ru) if rp else None
    if not receive:
        return None
    return give, receive


def units(side):
    return sum(q for _, q in side)


def shape_of(give, receive):
    a, b = units(give), units(receive)
    return "1:1" if a == b == 1 else "1:N" if a == 1 else "N:1" if b == 1 else "N:M"


def group_key(give, receive):
    return canonical_group_id({key: [{"item_id": i, "quantity": q} for i, q in side]
                               for key, side in (("give", give), ("receive", receive))})


def composition_tags(items, give, receive):
    c = items.catalog
    g_ids, r_ids = [i for i, _ in give], [i for i, _ in receive]
    both = g_ids + r_ids
    g_rar, r_rar = Counter(), Counter()
    for i, q in give:
        g_rar[c[i]["rarity"]] += q
    for i, q in receive:
        r_rar[c[i]["rarity"]] += q
    rarities = {c[i]["rarity"] for i in both}
    rarity_relation = ("same_composition" if g_rar == r_rar else
                       "same_rarity_diff_quantity" if len(rarities) == 1 else "different")
    gw = sum(c[i]["wish_count"] * q for i, q in give)
    rw = sum(c[i]["wish_count"] * q for i, q in receive)
    ratio = max(gw, rw) / max(1, min(gw, rw))
    wish_relation = "similar" if ratio < 1.5 else "moderate_gap" if ratio < 3 else "large_gap"
    wish_direction = "even" if wish_relation == "similar" else "give_higher" if gw > rw else "receive_higher"
    g_routes, r_routes = {c[i]["acquisition_route"] for i in g_ids}, {c[i]["acquisition_route"] for i in r_ids}
    route_relation = ("same" if len(g_routes | r_routes) == 1 else
                      "different" if not g_routes & r_routes else "mixed")
    sales = {items.sale[i] or "unknown" for i in both}
    sale_relation = ("both_on_sale" if sales == {"on_sale"} else "both_ended" if sales == {"ended"} else
                     "on_sale_vs_ended" if sales == {"ended", "on_sale"} else
                     "non_period_only" if sales == {"not_applicable"} else "with_non_period")
    trees = [c[i]["category_key"] == "island_tree" for i in both]
    tree_mix = "tree_only" if all(trees) else "general_only" if not any(trees) else "tree_and_general"
    bundle = "none"
    for single, many in ((give, receive), (receive, give)):
        if (units(single) == 1 and units(many) >= 2 and items.tier[single[0][0]] == "high"
                and all(items.tier[i] == "low" for i, _ in many)):
            bundle = "low_bundle_vs_high_single"
    boundary = set()
    order = {"N": 0, "R": 1, "SR": 2}
    if shape_of(give, receive) == "1:1":
        a, b = c[g_ids[0]], c[r_ids[0]]
        if a["rarity"] != b["rarity"] and (order[a["rarity"]] > order[b["rarity"]]) != (a["wish_count"] > b["wish_count"]):
            boundary.add("rarity_and_wish_point_opposite_ways")
        if a["rarity"] == b["rarity"] and wish_relation == "large_gap":
            boundary.add("same_rarity_large_wish_gap")
    if sale_relation == "on_sale_vs_ended" and wish_relation != "similar":
        boundary.add("ended_vs_on_sale_with_wish_gap")
    if route_relation != "same" and wish_relation == "similar" and rarity_relation == "same_composition":
        boundary.add("matched_except_route")
    if bundle != "none":
        boundary.add("quantity_vs_popularity")
    if "yami" in g_routes ^ r_routes:
        boundary.add("yami_on_one_side")
    return {"shape": shape_of(give, receive), "give_units": units(give), "receive_units": units(receive),
            "rarity_relation": rarity_relation, "wish_relation": wish_relation, "wish_direction": wish_direction,
            "route_relation": route_relation, "sale_relation": sale_relation, "tree_mix": tree_mix,
            "bundle_pattern": bundle, "boundary": sorted(boundary)}


# ---------------------------------------------------------------- context

def engine_lines(items, side):
    return [{"item_id": i, "quantity": q, "item": dict(items[i])} for i, q in sorted(side)]


def make_wishlist(rng, items, give, receive, state):
    """Counterparty wishlist, judged on what the counterparty receives (= give)."""
    if state == "unknown":
        return None
    g_ids = sorted({i for i, _ in give})
    if state == "partial" and len(g_ids) < 2:
        return "infeasible"
    exclude = set(g_ids) | {i for i, _ in receive}
    decoys = [i for i in items.ids if i not in exclude]
    wl = set(rng.sample(decoys, rng.randint(2, 6)))
    if state == "match":
        wl |= set(g_ids)
    elif state == "partial":
        wl |= set(rng.sample(g_ids, rng.randint(1, len(g_ids) - 1)))
    return sorted(wl)


def unparsed_text(rng, items, give, receive):
    ids = [i for i, _ in give + receive]
    fits = []
    if any(items[i]["category_key"] == "island_tree" for i in ids):
        fits.append(UNPARSED["tree"])
    if any(items[i]["acquisition_route"] == "yami" for i in ids):
        fits.append(UNPARSED["yami"])
    if any(items[i]["acquisition_route"] == "limited" for i in ids):
        fits.append(UNPARSED["limited"])
    if any(items.sale[i] == "ended" for i in ids):
        fits.append(UNPARSED["ended"])
    fits += list(UNPARSED["general"])
    return rng.choice(fits)


def rule_text(rule):
    kind, value = rule["kind"], rule.get("value")
    if kind == "received_sale_status":
        return RULE_TEXT[kind].format(label=SALE_LABEL[value])
    if kind == "received_acquisition_route":
        return RULE_TEXT[kind].format(label=ROUTE_LABEL[value])
    return RULE_TEXT[kind].format(value=value)


def candidate_rules(rng, items, give, receive, wishlist):
    c = items.catalog
    g_ids = sorted({i for i, _ in give})
    rules = [{"kind": "same_rarity"}, {"kind": "same_quantity"}]
    if wishlist is not None:
        rules.append({"kind": "wishlist_only"})
    if shape_of(give, receive) == "1:1":
        gap = abs(c[give[0][0]]["wish_count"] - c[receive[0][0]]["wish_count"])
        rules.append({"kind": "max_wish_gap", "value": gap + rng.choice((500, 1000, 3000))})
        if gap > 1:
            rules.append({"kind": "max_wish_gap", "value": gap // 2})
    for state in ("on_sale", "ended", "not_applicable"):
        rules.append({"kind": "received_sale_status", "value": state})
    for route in ("gacha", "limited", "yami", "gift"):
        rules.append({"kind": "received_acquisition_route", "value": route})
    offered_not_wanted = [i for i in g_ids if i not in (wishlist or [])]
    if offered_not_wanted:  # banning an item the counterparty also wishes for would be self-contradictory
        rules.append({"kind": "forbid_received_item", "value": rng.choice(offered_not_wanted)})
    # A banned item the counterparty does not list as wanted (no self-contradiction).
    banned_pool = [i for i in items.ids if i not in g_ids and i not in (wishlist or [])
                   and i not in {r for r, _ in receive}]
    rules.append({"kind": "forbid_received_item", "value": rng.choice(banned_pool)})
    return rules


def finish_rules(rng, chosen):
    out, seen = [], set()
    for rule, strength in chosen:
        key = (rule["kind"], rule.get("value"))
        if key in seen:
            continue
        seen.add(key)
        entry = {"id": f"r{len(out) + 1}", "kind": rule["kind"], "strength": strength}
        if "value" in rule:
            entry["value"] = rule["value"]
        entry["profile_text"] = rule.get("profile_text") or rule_text(rule)
        out.append(entry)
    return out


def make_rules(rng, items, give, receive, wishlist, state, counterparty, moment, strength_hint):
    """0-2 local rules whose combined status equals `state` under sampling predicates."""
    if state == "none":
        return []
    gl, rl = engine_lines(items, give), engine_lines(items, receive)
    profile = dict(counterparty, wishlist=wishlist)
    scored = [(r, personal_predicate(dict(r, strength="required"), profile, gl, rl, moment))
              for r in candidate_rules(rng, items, give, receive, wishlist)]
    true_rules = [r for r, v in scored if v is True]
    false_rules = [r for r, v in scored if v is False]
    pick = lambda: rng.choice(("required", "preferred"))  # noqa: E731
    if state == "unknown":
        if rng.random() < 0.25:
            return None  # counterparty rules not reported
        chosen = [({"kind": "unparsed", "profile_text": unparsed_text(rng, items, give, receive)}, pick())]
        if true_rules and rng.random() < 0.4:
            chosen.append((rng.choice(true_rules), pick()))
        return finish_rules(rng, chosen)
    if state == "satisfied":
        if not true_rules:
            return "infeasible"
        return finish_rules(rng, [(r, pick()) for r in rng.sample(true_rules, min(len(true_rules), rng.choice((1, 2))))])
    if not false_rules:  # violated
        return "infeasible"
    chosen = [(rng.choice(false_rules), strength_hint)]
    if true_rules and rng.random() < 0.5:
        chosen.append((rng.choice(true_rules), pick()))
    return finish_rules(rng, chosen)


def make_profile(rng, items, side, wishlist, extra_pool):
    """Official conditions hold: level >= 10, transfer ID set, GP >= 30 x units, holding >= quantity + 1."""
    inventory = {i: q + rng.randint(1, 3) for i, q in side}
    for i in rng.sample(extra_pool, min(len(extra_pool), rng.randint(0, 4))):
        inventory.setdefault(i, rng.randint(1, 4))
    return {
        "hom_level": rng.randint(MIN_LEVEL, 80),
        "transfer_id_registered": True,
        "gp_balance": units(side) * POSTAGE_GP + rng.choice((0, 30, 120, 500, 2000)),
        "inventory": dict(sorted(inventory.items())),
        "tradeability": {i: True for i, _ in sorted(side)},
        "wishlist": wishlist,
    }


def build(rng, items, moment, evaluated_at, give, receive, wishlist_state, rule_state, strength_hint):
    """A normal (officially valid) scenario for a composition and a context target."""
    wishlist = make_wishlist(rng, items, give, receive, wishlist_state)
    if wishlist == "infeasible":
        return None
    in_trade = {i for i, _ in give + receive}
    user_wl = sorted({i for i, _ in receive} |
                     set(rng.sample([i for i in items.ids if i not in in_trade], rng.randint(0, 3))))
    user = make_profile(rng, items, give, user_wl,
                        [i for i in items.ids if i not in in_trade and i not in user_wl])
    cp = make_profile(rng, items, receive, wishlist,
                      [i for i in items.ids if i not in in_trade and i not in (wishlist or [])])
    rules = make_rules(rng, items, give, receive, wishlist, rule_state, cp, moment, strength_hint)
    if rules == "infeasible":
        return None
    cp["rules"] = rules
    request = {
        "proposal": {"give": [{"item_id": i, "quantity": q} for i, q in sorted(give)],
                     "receive": [{"item_id": i, "quantity": q} for i, q in sorted(receive)]},
        "profile_origin": "synthetic", "user": user, "counterparty": cp, "are_friends": True,
        "evaluated_at": evaluated_at, "requested_at": None, "request_state": "draft",
        "explanation_mode": "template",
    }
    tags = composition_tags(items, give, receive)
    boundary = set(tags["boundary"])
    if rule_state == "violated" and rules and all(r["strength"] == "preferred" for r in rules):
        boundary.add("only_preference_rule_broken")
    if rules and any(r["kind"] == "unparsed" and r["profile_text"] == UNPARSED["tree"] for r in rules):
        boundary.add("tree_local_rule_unparsed")
    tags.update({"boundary": sorted(boundary), "wishlist_state": wishlist_state, "rule_status": rule_state,
                 "rule_kinds": sorted({r["kind"] for r in rules or []}),
                 "rule_strengths": sorted({r["strength"] for r in rules or []})})
    return {"give": give, "receive": receive, "request": request, "tags": tags}


# ------------------------------------------------------- balanced ordering

def targets():
    """Target shares per key. Multi-valued dimensions are uniform over feasible values."""
    t, w = {}, {}

    def dim(name, values, weight, shares=None):
        for v in values:
            t[(name, v)] = (shares or {}).get(v, 1 / len(values))
            w[(name, v)] = weight

    dim("shape", SHAPES, 4)
    dim("wishlist_state", WISHLIST_STATES, 4)
    dim("rule_status", RULE_STATES, 4)
    dim("wish_relation", WISH_RELATIONS, 4)
    # Crosses among the four primary dimensions; partial wishlists need 2+ distinct offered items,
    # which 1:1 and 1:N never have, so those cells get no target.
    primary = {"shape": SHAPES, "wishlist_state": WISHLIST_STATES, "rule_status": RULE_STATES,
               "wish_relation": WISH_RELATIONS}
    names = list(primary)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            cells = [(x, y) for x in primary[a] for y in primary[b]
                     if not (a == "shape" and b == "wishlist_state" and y == "partial" and x in ("1:1", "1:N"))]
            for cell in cells:
                t[(f"{a}x{b}", cell)] = 1 / len(cells)
                w[(f"{a}x{b}", cell)] = 1.5
    dim("rarity_relation", ("same_composition", "same_rarity_diff_quantity", "different"), 1)
    dim("route_relation", ("same", "different", "mixed"), 1)
    dim("tree_mix", ("tree_only", "general_only", "tree_and_general"), 1, {"tree_only": 0.2, "general_only": 0.5, "tree_and_general": 0.3})
    dim("bundle_pattern", ("none", "low_bundle_vs_high_single"), 1, {"none": 0.8, "low_bundle_vs_high_single": 0.2})
    dim("sale_relation", ("both_on_sale", "both_ended", "on_sale_vs_ended", "non_period_only", "with_non_period"), 0.7,
        {"both_on_sale": 0.12, "both_ended": 0.2, "on_sale_vs_ended": 0.22, "non_period_only": 0.2, "with_non_period": 0.26})
    for tag in BOUNDARY_TAGS:
        dim(f"b:{tag}", (True, False), 0.6, {True: 0.15, False: 0.85})
    for kind in RULE_KINDS:
        dim(f"k:{kind}", (True, False), 0.6, {True: 0.13, False: 0.87})
    for text in UNPARSED_TEXTS:
        dim(f"p:{text}", (True, False), 0.8, {True: 0.025, False: 0.975})
    dim("violation_strength", ("required", "preferred", "n/a"), 1, {"required": 0.125, "preferred": 0.125, "n/a": 0.75})
    return t, w


def keys_of(tags):
    k = [(d, tags[d]) for d in ("shape", "wishlist_state", "rule_status", "wish_relation", "rarity_relation",
                                "route_relation", "tree_mix", "bundle_pattern", "sale_relation")]
    names = ("shape", "wishlist_state", "rule_status", "wish_relation")
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            k.append((f"{a}x{b}", (tags[a], tags[b])))
    k += [(f"b:{t}", t in tags["boundary"]) for t in BOUNDARY_TAGS]
    k += [(f"k:{t}", t in tags["rule_kinds"]) for t in RULE_KINDS]
    k += [(f"p:{t}", t in tags["_phrases"]) for t in UNPARSED_TEXTS]
    if tags["rule_status"] == "violated":
        k.append(("violation_strength", "required" if "required" in tags["_violated_strength"] else "preferred"))
    else:
        k.append(("violation_strength", "n/a"))
    return k


class Balancer:
    """Cumulative-deviation greedy: each step takes the candidate that brings the running counts
    closest to target shares. Depends only on the prefix, so outputs are prefix-stable."""

    def __init__(self, n_items):
        self.t, self.w = targets()
        self.count = Counter()
        self.item_use = Counter()
        self.n = 0
        self.n_items = n_items

    def cost(self, keys, item_ids):
        n1 = self.n + 1
        delta = 0.0
        for key in keys:
            share = self.t.get(key)
            if share is None:
                delta += 50.0  # infeasible / untargeted cell
                continue
            delta += self.w[key] * (2 * (self.count[key] - n1 * share) + 1)
        unused = sum(1 for i in set(item_ids) if self.item_use[i] == 0)
        delta -= 6.0 * unused + 1.5 * sum(1 / (1 + self.item_use[i]) for i in sorted(set(item_ids))) / len(set(item_ids))
        return delta

    def add(self, keys, item_ids):
        self.n += 1
        self.count.update(keys)
        self.item_use.update(set(item_ids))


def annotate(items, moment, cand):
    """Record which rules are violated (for strength balancing); never written to output."""
    gl, rl = engine_lines(items, cand["give"]), engine_lines(items, cand["receive"])
    cp = cand["request"]["counterparty"]
    strengths = set()
    for r in cp["rules"] or []:
        if personal_predicate(r, cp, gl, rl, moment) is False:
            strengths.add(r["strength"])
    cand["tags"]["_violated_strength"] = sorted(strengths)
    cand["tags"]["_phrases"] = sorted(r["profile_text"] for r in cp["rules"] or [] if r["kind"] == "unparsed")
    return cand


def candidate_pool(seed, items, moment, evaluated_at):
    rng = random.Random(f"{seed}:pool")
    pool, seen = [], set()
    tries = 0
    while len(seen) < POOL_COMPOSITIONS and tries < POOL_COMPOSITIONS * 30:
        tries += 1
        got = compose(rng, items)
        if not got:
            continue
        give, receive = got
        if {i for i, _ in give} & {i for i, _ in receive} or units(give) + units(receive) > ITEM_LIMIT:
            continue
        gk = group_key(give, receive)
        if gk in seen:
            continue
        seen.add(gk)
        for _ in range(CONTEXTS_PER_COMPOSITION):
            cand = build(rng, items, moment, evaluated_at, give, receive, rng.choice(WISHLIST_STATES),
                         rng.choice(RULE_STATES), rng.choice(("required", "preferred")))
            if cand:
                cand["group_id"] = gk
                pool.append(annotate(items, moment, cand))
    return pool


def reversed_options(rng, items, moment, evaluated_at, base, n=12):
    out = []
    for _ in range(n):
        cand = build(rng, items, moment, evaluated_at, base["receive"], base["give"], rng.choice(WISHLIST_STATES),
                     rng.choice(RULE_STATES), rng.choice(("required", "preferred")))
        if cand:
            cand["group_id"] = base["group_id"]
            out.append(annotate(items, moment, cand))
    return out


def order_normal(count, seed, items, moment, evaluated_at):
    pool = candidate_pool(seed, items, moment, evaluated_at)
    bal = Balancer(len(items.ids))
    rng = random.Random(f"{seed}:reverse")
    used_groups, chosen = set(), []
    for slot in range(1, count + 1):
        if slot % REVERSE_EVERY == 0:
            bases = [c for c in chosen if c["orientation"] == "base" and not c.get("_reversed")]
            bases = rng.sample(bases, min(len(bases), 24))
            options = []
            for base in bases:
                for cand in reversed_options(rng, items, moment, evaluated_at, base, n=4):
                    options.append((base, cand))
            if options:
                base, best = min(options, key=lambda bc: (bal.cost(keys_of(bc[1]["tags"]), _ids(bc[1])), bc[0]["scenario_no"]))
                base["_reversed"] = True
                best.update(orientation="reversed", pair_of=base["scenario_no"])
                _place(chosen, bal, best)
                continue
        best, best_cost = None, None
        for cand in pool:
            if cand["group_id"] in used_groups:
                continue
            cost = bal.cost(keys_of(cand["tags"]), _ids(cand))
            if best_cost is None or cost < best_cost:
                best, best_cost = cand, cost
        if best is None:
            raise SystemExit("candidate pool exhausted; raise POOL_COMPOSITIONS")
        used_groups.add(best["group_id"])
        best = copy.deepcopy(best)
        best.update(orientation="base", pair_of=None)
        _place(chosen, bal, best)
    return chosen


def _ids(cand):
    return [i for i, _ in cand["give"] + cand["receive"]]


def _place(chosen, bal, cand):
    cand["scenario_no"] = len(chosen) + 1
    bal.add(keys_of(cand["tags"]), _ids(cand))
    chosen.append(cand)


# ------------------------------------------------------------------- edges

def edge_set(seed, items, moment, evaluated_at, n_violation=30, n_unknown=30):
    """Each edge case breaks exactly one official condition (violation) or leaves one input null."""
    rng = random.Random(f"{seed}:edge")
    plan = [("official_violation", VIOLATIONS[i % len(VIOLATIONS)]) for i in range(n_violation)]
    plan += [("official_unknown", UNKNOWNS[i % len(UNKNOWNS)]) for i in range(n_unknown)]
    out = []
    for track, detail in plan:
        for _ in range(200):
            if detail == "over_8_one_side":
                give = pick_side(rng, items.ids, rng.randint(ITEM_LIMIT + 1, ITEM_LIMIT + 3))
                receive = pick_side(rng, [i for i in items.ids if i not in {g for g, _ in give}], rng.randint(1, 3))
            elif detail == "combined_over_8":
                give = pick_side(rng, items.ids, rng.randint(4, ITEM_LIMIT))
                rest = ITEM_LIMIT + 1 - units(give)
                receive = pick_side(rng, [i for i in items.ids if i not in {g for g, _ in give}],
                                    rng.randint(max(1, rest), ITEM_LIMIT))
            else:
                got = compose(rng, items)
                if not got:
                    continue
                give, receive = got
                if units(give) + units(receive) > ITEM_LIMIT:
                    continue
            if not give or not receive or {i for i, _ in give} & {i for i, _ in receive}:
                continue
            cand = build(rng, items, moment, evaluated_at, give, receive, rng.choice(WISHLIST_STATES),
                         rng.choice(RULE_STATES), rng.choice(("required", "preferred")))
            if cand:
                break
        else:
            raise SystemExit(f"could not build edge case {detail}")
        req = cand["request"]
        who = rng.choice(("user", "counterparty"))
        prof = req[who]
        lines = req["proposal"]["give" if who == "user" else "receive"]
        if detail == "level_below_10":
            prof["hom_level"] = rng.randint(1, MIN_LEVEL - 1)
        elif detail == "gp_insufficient":
            prof["gp_balance"] = max(0, POSTAGE_GP * sum(x["quantity"] for x in lines) - rng.choice((10, 30)))
        elif detail == "no_duplicate_left":
            prof["inventory"][lines[0]["item_id"]] = lines[0]["quantity"]
        elif detail == "not_friends":
            req["are_friends"] = False
        elif detail == "transfer_not_registered":
            prof["transfer_id_registered"] = False
        elif detail == "item_not_tradeable":
            prof["tradeability"][lines[0]["item_id"]] = False
        elif detail == "gp_missing":
            prof["gp_balance"] = None
        elif detail == "inventory_missing":
            prof["inventory"] = None
        elif detail == "tradeability_missing":
            prof["tradeability"] = None
        elif detail == "friendship_missing":
            req["are_friends"] = None
        elif detail == "level_missing":
            prof["hom_level"] = None
        cand.update(track=track, track_detail=detail, group_id=group_key(give, receive),
                    orientation="base", pair_of=None)
        out.append(cand)
    return out


# ------------------------------------------------------------------ output

def record(cand, scenario_id, track="valid", detail=None, pair_of=None):
    """One canonical v1.1 scenario; tags are for sampling/reporting only."""
    tags = {k: v for k, v in cand["tags"].items() if not k.startswith("_")}
    tags.update(track=track, track_detail=detail, orientation=cand["orientation"], pair_of=pair_of)
    flat = sorted(f"{k}={x}" for k, v in tags.items() if v is not None
                  for x in (v if isinstance(v, list) else [v]))
    request = cand["request"]
    rules = request["counterparty"]["rules"]
    text = None if rules is None else "\n".join(r["profile_text"] for r in rules if r.get("profile_text"))
    return {"scenario_id": scenario_id, "group_id": group_key(cand["give"], cand["receive"]),
            "is_synthetic": True, "engine_request": request, "tags": flat,
            "counterparty_rules_text": text, "counterparty_history": None}


def generate(count=300, seed=DEFAULT_SEED, dataset=DEFAULT_DATASET, evaluated_at=DEFAULT_EVALUATED_AT,
             n_violation=30, n_unknown=30):
    moment = timestamp(evaluated_at)
    items = Items(dataset, moment)
    normal = [record(c, f"S{c['scenario_no']:04d}",
                     pair_of=f"S{c['pair_of']:04d}" if c["pair_of"] else None)
              for c in order_normal(count, seed, items, moment, evaluated_at)]
    edges = [record(c, f"E{n:04d}", c["track"], c["track_detail"])
             for n, c in enumerate(edge_set(seed, items, moment, evaluated_at, n_violation, n_unknown), 1)]
    return normal, edges, items


def tag_value(record, key):
    prefix = key + "="
    return next((v[len(prefix):] for v in record["tags"] if v.startswith(prefix)), None)


def official_status(request):
    """Q1-only eligibility classification; official rules never run in Q2."""
    checks = [request.get("are_friends")]
    proposal = request["proposal"]
    totals = [sum(l["quantity"] for l in proposal[k]) for k in ("give", "receive")]
    checks.append(False if max(totals) > ITEM_LIMIT else True if sum(totals) <= ITEM_LIMIT else None)
    for scope, side, total in (("user", "give", totals[0]), ("counterparty", "receive", totals[1])):
        profile = request.get(scope) or {}
        level, gp = profile.get("hom_level"), profile.get("gp_balance")
        checks.extend([None if level is None else level >= MIN_LEVEL,
                       profile.get("transfer_id_registered"),
                       None if gp is None else gp >= POSTAGE_GP * total])
        counts = Counter()
        for line in proposal[side]:
            counts[line["item_id"]] += line["quantity"]
        for item, quantity in counts.items():
            held = (profile.get("inventory") or {}).get(item)
            checks.extend([None if held is None else held >= quantity + 1,
                           (profile.get("tradeability") or {}).get(item)])
    state = request.get("request_state", "draft")
    if state == "awaiting_recipient":
        sent = request.get("requested_at")
        checks.append(None if sent is None else timestamp(request["evaluated_at"]) - timestamp(sent) < timedelta(hours=24))
    elif state == "unknown":
        checks.append(None)
    return "official_violation" if False in checks else "official_unknown" if None in checks else "valid"


def check(records, items):
    """Validate all records against the one shared contract, then Q1 tracks and tags."""
    validator = ContractValidator(catalog_path=items.path)
    problems = []
    seen = set()
    for rec in records:
        sid = rec.get("scenario_id", "?")
        try:
            validator.validate("trade_scenario", rec)
            if sid in seen:
                raise ContractError("duplicate scenario_id")
            seen.add(sid)
        except ContractError as exc:
            problems.append(f"{sid}: {exc}")
            continue
        req = rec["engine_request"]
        track = tag_value(rec, "track")
        if official_status(req) != track:
            problems.append(f"{sid}: official track mismatch")
        if track != "valid":
            continue
        cp = req["counterparty"]
        rules = cp["rules"]
        banned = {r["value"] for r in rules or [] if r["kind"] == "forbid_received_item"}
        if banned & set(cp["wishlist"] or []):
            problems.append(f"{sid}: forbidden item also in wishlist")
        if len(rules or []) > 2:
            problems.append(f"{sid}: too many local rules")
        if not isinstance(req["user"]["wishlist"], list):
            problems.append(f"{sid}: user wishlist missing")
        p = req["proposal"]
        gl, rl = (engine_lines(items, [[x["item_id"], x["quantity"]] for x in p[k]])
                  for k in ("give", "receive"))
        states = [personal_predicate(rule, cp, gl, rl, items.moment) for rule in rules or []]
        actual = ("unknown" if rules is None else "none" if not rules else
                  "violated" if False in states else "unknown" if None in states else "satisfied")
        if actual != tag_value(rec, "rule_status"):
            problems.append(f"{sid}: sampling rule tag mismatch")
    return problems


def make_report(normal, edges, items, seed, evaluated_at, digests):
    dimensions = ("shape", "wishlist_state", "rule_status", "wish_relation",
                  "wish_direction", "rarity_relation", "route_relation", "sale_relation",
                  "tree_mix", "bundle_pattern")
    prefixes = sorted(set(n for n in (20, 100, len(normal)) if n <= len(normal)))
    ids = lambda records: {x["item_id"] for r in records for key in ("give", "receive")
                            for x in r["engine_request"]["proposal"][key]}
    return {
        "generator_version": GENERATOR_VERSION, "seed": seed, "evaluated_at": evaluated_at,
        "item_dataset_sha256": sha256_bytes(items.raw_bytes),
        "files": {name: {"records": n, "sha256": digests[name]} for name, n in
                  (("scenarios.jsonl", len(normal)), ("sample_scenarios.jsonl", min(PILOT, len(normal))),
                   ("edge_scenarios.jsonl", len(edges)))},
        "distribution_by_prefix": {key: {str(n): dict(Counter(tag_value(r, key) for r in normal[:n]))
                                         for n in prefixes} for key in dimensions},
        "items": {"catalog": len(items.ids), "used": len(ids(normal)),
                  "used_in_first_100": len(ids(normal[:100]))},
        "groups": len({r["group_id"] for r in normal}),
        "reversed_pairs": sum(tag_value(r, "orientation") == "reversed" for r in normal),
        "edge_track_detail": dict(Counter(tag_value(r, "track_detail") for r in edges)),
        "labels_included": False,
    }


def write_jsonl(records, path):
    data = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n" for r in records)
    Path(path).write_text(data, encoding="utf-8", newline="\n")
    return sha256_bytes(data.encode("utf-8"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--count", type=int, default=300, help="normal scenarios (pilot 20 -> 100 -> 300)")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    ap.add_argument("--evaluated-at", default=DEFAULT_EVALUATED_AT)
    ap.add_argument("--violations", type=int, default=30, help="edge cases that break one official condition")
    ap.add_argument("--unknowns", type=int, default=30, help="edge cases with one unresolved (null) input")
    ap.add_argument("--out", type=Path, default=HERE, help="output directory")
    args = ap.parse_args(argv)

    normal, edges, items = generate(args.count, args.seed, args.dataset, args.evaluated_at,
                                    args.violations, args.unknowns)
    problems = check(normal + edges, items)
    if problems:
        print("\n".join(problems[:30]), file=sys.stderr)
        raise SystemExit(f"{len(problems)} invalid records")
    args.out.mkdir(parents=True, exist_ok=True)
    digests = {
        "scenarios.jsonl": write_jsonl(normal, args.out / "scenarios.jsonl"),
        "sample_scenarios.jsonl": write_jsonl(normal[:PILOT], args.out / "sample_scenarios.jsonl"),
        "edge_scenarios.jsonl": write_jsonl(edges, args.out / "edge_scenarios.jsonl"),
    }
    report = make_report(normal, edges, items, args.seed, args.evaluated_at, digests)
    (args.out / "scenario_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for name, digest in digests.items():
        print(f"{name}: sha256 {digest}")
    print(f"{len(normal)} normal, {len(edges)} edge scenarios -> {args.out}")


if __name__ == "__main__":
    main()
