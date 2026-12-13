"""Trade partner profiles: where they come from and how they become a TradeRequest.

The game has no public API, so the bundled provider serves *synthetic demo profiles*
(backend/demo_profiles.json). Nothing here claims to be connected to the game.

To plug in another source later (a real game integration, a team database) no code
change is needed in the pipeline:

    LIVLY_PROFILE_PROVIDER=package.module:callable    # returns an object like DemoProfileProvider

A provider exposes `source` (dict with kind / connected_to_game / description), `notice`,
`viewer_id`, `get(user_id)` and `all()`. A raw profile is

    {"user_id", "nickname", "avatar", "hom_level", "transfer_id_registered", "gp_balance",
     "myrule_text": str | None,              # None = the source has no my-rule field for this user
     "wishlist": [{"item_id": ...} | {"name": ...}] | None,
     "inventory": {item_id: quantity}, "not_tradeable": [item_id], "friends": [user_id]}

`TradeBuilder` reads a raw profile, resolves the wishlist, reads the my-rule text and
builds a contract v1.1 TradeRequest. The user never re-enters a partner's wishlist or rules.
"""
from datetime import datetime
import importlib
import json
import os
from pathlib import Path
import re
import unicodedata
import uuid

from . import myrules
from .catalog import KST, display_name

ENV = "LIVLY_PROFILE_PROVIDER"
DEFAULT_PATH = Path(__file__).with_name("demo_profiles.json")
MIN_PARTIAL = 3           # shortest name fragment that may match a single catalog item


class ProfileError(ValueError):
    """The request names a profile or an item the profile source does not have."""


class DemoProfileProvider:
    """Synthetic profiles bundled with the demo. Not game data."""

    def __init__(self, path=None):
        data = json.loads(Path(path or DEFAULT_PATH).read_text(encoding="utf-8"))
        self.source = {**data["source"], "label": "시연용 합성 프로필"}
        self.notice = data["notice"]
        self.viewer_id = data["viewer_id"]
        self.scenarios = data.get("scenarios", [])
        self._profiles = {p["user_id"]: p for p in data["profiles"]}

    def get(self, user_id):
        return self._profiles.get(user_id)

    def all(self):
        return list(self._profiles.values())


def load_provider(target=None):
    """The configured provider. A broken target fails loudly; it never falls back silently."""
    target = os.environ.get(ENV, "") if target is None else target
    if not target.strip():
        return DemoProfileProvider()
    module_name, _, attr = target.partition(":")
    if not module_name or not attr:
        raise RuntimeError(f"{ENV} must look like 'package.module:callable'")
    obj = getattr(importlib.import_module(module_name), attr)
    return obj() if callable(obj) else obj


def _key(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text)).lower())


def resolve_wishlist(entries, items):
    """Wishlist entries -> catalog item IDs.

    ID first, then an exact name, then a name fragment that fits exactly one item.
    A name that fits several items is *not* chosen: it is reported as ambiguous and its
    candidates are kept apart as `uncertain`. An unknown name is reported, never guessed.
    """
    if entries is None:
        return {"known": False, "item_ids": None, "uncertain": [], "entries": [],
                "summary": {"matched": 0, "ambiguous": 0, "not_found": 0}}
    names = {}
    for item in items.values():
        names.setdefault(_key(display_name(item)), []).append(item["item_id"])
    rows, resolved, uncertain = [], [], []
    for entry in entries:
        entry = {"name": entry} if isinstance(entry, str) else entry
        row = {"input": entry, "status": "not_found", "item_id": None, "candidates": []}
        if entry.get("item_id"):
            if entry["item_id"] in items:
                row.update(status="matched", method="item_id", item_id=entry["item_id"])
            else:
                row.update(method="item_id", note="데이터셋에 없는 아이템 ID예요.")
        elif entry.get("name") and _key(entry["name"]):
            key = _key(entry["name"])
            exact = names.get(key, [])
            partial = sorted({i for name, ids in names.items() if key in name for i in ids}) \
                if len(key) >= MIN_PARTIAL else []
            if len(exact) == 1:
                row.update(status="matched", method="exact_name", item_id=exact[0])
            elif len(exact) > 1:
                row.update(status="ambiguous", method="exact_name", candidates=sorted(exact),
                           note="같은 이름의 아이템이 여러 개라 자동으로 고르지 않았어요.")
            elif len(partial) == 1:
                row.update(status="matched", method="unique_partial_name", item_id=partial[0])
            elif len(partial) > 1:
                row.update(status="ambiguous", method="partial_name", candidates=partial,
                           note="이름이 여러 아이템과 겹쳐서 자동으로 고르지 않았어요.")
            else:
                row.update(method="name", note="데이터셋 100종에서 찾지 못했어요. 추측해서 채우지 않았어요.")
        if row["item_id"] and row["item_id"] not in resolved:
            resolved.append(row["item_id"])
        uncertain += [c for c in row["candidates"] if c not in uncertain]
        row["name"] = display_name(items[row["item_id"]]) if row["item_id"] else entry.get("name") or entry.get("item_id")
        row["candidate_names"] = [display_name(items[c]) for c in row["candidates"]]
        rows.append(row)
    count = lambda status: sum(r["status"] == status for r in rows)
    return {"known": True, "item_ids": resolved, "uncertain": [c for c in uncertain if c not in resolved],
            "entries": rows, "summary": {"matched": count("matched"), "ambiguous": count("ambiguous"),
                                         "not_found": count("not_found")}}


class TradeBuilder:
    """Profile source + catalog -> everything the pipeline needs for one proposal."""

    def __init__(self, items, provider=None):
        self.items = items
        self.provider = provider or load_provider()
        self._cache = {}

    # ---- profiles ---------------------------------------------------------
    @property
    def origin(self):
        return "synthetic" if self.provider.source.get("kind", "").startswith("synthetic") else "unknown"

    def viewer(self):
        return self.loaded(self.provider.viewer_id)

    def partners(self):
        me = self.provider.viewer_id
        return [self.loaded(p["user_id"]) for p in self.provider.all() if p["user_id"] != me]

    def loaded(self, user_id):
        """Raw profile plus what was read from it automatically (wishlist, my-rules)."""
        raw = self.provider.get(user_id)
        if raw is None:
            raise ProfileError("프로필을 찾을 수 없어요.")
        if user_id not in self._cache:
            inventory = {k: v for k, v in (raw.get("inventory") or {}).items() if k in self.items}
            blocked = set(raw.get("not_tradeable") or ())
            self._cache[user_id] = {
                "raw": raw, "user_id": user_id, "nickname": raw["nickname"],
                "wishlist": resolve_wishlist(raw.get("wishlist"), self.items),
                "myrule": myrules.parse(raw.get("myrule_text"), self.items),
                "inventory": inventory,
                "tradeability": {item_id: item_id not in blocked for item_id in inventory}}
        return self._cache[user_id]

    def are_friends(self, a, b):
        fa, fb = a["raw"].get("friends"), b["raw"].get("friends")
        if fa is None or fb is None:
            return None
        return b["user_id"] in fa and a["user_id"] in fb

    # ---- request ----------------------------------------------------------
    def _lines(self, lines, owner, whose):
        if not isinstance(lines, list) or not lines:
            raise ProfileError(f"{whose} 아이템을 한 개 이상 골라 주세요.")
        out = []
        for line in lines:
            item_id, quantity = (line or {}).get("item_id"), (line or {}).get("quantity", 1)
            if item_id not in owner["inventory"]:
                raise ProfileError(f"{whose} 아이템은 가지고 있는 것 중에서 골라 주세요.")
            if type(quantity) is not int or not 1 <= quantity <= 1000:
                raise ProfileError("수량을 다시 확인해 주세요.")
            out.append({"item_id": item_id, "quantity": quantity})
        return out

    def _contract_profile(self, loaded):
        raw = loaded["raw"]
        return {"hom_level": raw.get("hom_level"), "transfer_id_registered": raw.get("transfer_id_registered"),
                "gp_balance": raw.get("gp_balance"), "inventory": dict(loaded["inventory"]),
                "tradeability": dict(loaded["tradeability"]), "wishlist": loaded["wishlist"]["item_ids"]}

    def build(self, partner_id, give, receive, now=None):
        """-> (TradeRequest v1.1, extensions for backend.checks, partner, viewer)."""
        viewer, partner = self.viewer(), self.loaded(partner_id)
        if partner["user_id"] == viewer["user_id"]:
            raise ProfileError("교환 상대를 골라 주세요.")
        give = self._lines(give, viewer, "내가 보낼")
        receive = self._lines(receive, partner, "상대에게 받을")
        if {x["item_id"] for x in give} & {x["item_id"] for x in receive}:
            raise ProfileError("같은 아이템을 서로 주고받을 수는 없어요.")
        parsed, wishlist = partner["myrule"], partner["wishlist"]
        rules = None if parsed["status"] == "not_provided" else [dict(r) for r in parsed["rules"]]
        extensions = {"rules": {k: dict(v) for k, v in parsed["extensions"].items()},
                      "wishlist_uncertain": list(wishlist["uncertain"])}
        offered = {line["item_id"] for line in give}
        known = set(wishlist["item_ids"] or ())
        if rules and any(i in wishlist["uncertain"] and i not in known for i in offered):
            # The offered item is one of several candidates of an ambiguous wishlist name.
            # "Wishlist only" cannot be settled, so the contract rule is sent as unparsed
            # (unknown) and the deterministic check reports it as unknown, not as a violation.
            for rule in rules:
                if rule["kind"] == "wishlist_only":
                    extensions["rules"][rule["id"]] = {
                        "op": "contract", "base": {"kind": "wishlist_only", "value": None},
                        "label": "위시리스트 아이템만 받기" if rule["strength"] == "required" else "위시리스트 아이템 우선"}
                    rule["kind"] = "unparsed"
        counterparty = {**self._contract_profile(partner), "rules": rules}
        moment = (now or datetime.now(KST)).astimezone(KST).replace(microsecond=0)
        engine = {"proposal": {"give": give, "receive": receive}, "user": self._contract_profile(viewer),
                  "counterparty": counterparty, "profile_origin": self.origin,
                  "are_friends": self.are_friends(viewer, partner),
                  "evaluated_at": moment.isoformat(), "request_state": "draft"}
        trade_request = {"trade_id": f"game-{uuid.uuid4().hex[:12]}", "engine_request": engine,
                         "counterparty_rules_text": partner["raw"].get("myrule_text") or None,
                         "counterparty_history": None}
        return trade_request, extensions, partner, viewer
