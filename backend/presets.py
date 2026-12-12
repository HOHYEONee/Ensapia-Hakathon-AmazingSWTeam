"""Demo presets. Real catalog items, synthetic profiles (profile_origin = "synthetic").

Each preset is a complete TradeRequest v1.1, so the same presets work unchanged once
the real model is connected. Expected character states are asserted in the tests.
"""
from copy import deepcopy
from datetime import datetime
import uuid

from .catalog import KST


def _line(item_id, quantity=1):
    return {"item_id": item_id, "quantity": quantity}


def _profile(lines, *, level, gp, held=2, wishlist=None, rules="omit"):
    profile = {"hom_level": level, "transfer_id_registered": True, "gp_balance": gp,
               "inventory": {x["item_id"]: x["quantity"] + held - 1 for x in lines},
               "tradeability": {x["item_id"]: True for x in lines}, "wishlist": wishlist}
    if rules != "omit":
        profile["rules"] = rules
    return profile


def _known(give, receive, *, wishlist, rules, rules_text):
    return {"proposal": {"give": give, "receive": receive},
            "user": _profile(give, level=24, gp=600),
            "counterparty": _profile(receive, level=18, gp=450, wishlist=wishlist, rules=rules),
            "are_friends": True, "rules_text": rules_text}


PRESETS = [
    {"id": "similar", "title": "비슷한 조건의 교환", "expect": "clear",
     "summary": "같은 희귀도·같은 가챠·판매 중인 나무 1:1",
     **_known([_line("island_tree/00304")], [_line("island_tree/00299")],
              wishlist=["island_tree/00304"], rules=[], rules_text=None)},
    {"id": "wish_gap", "title": "위시 차이가 큰 교환", "expect": "caution",
     "summary": "조건이 같은 야미 SR끼리, 위시 수가 2배 이상",
     **_known([_line("island_rumble/00036")], [_line("island_rumble/00044")],
              wishlist=["island_rumble/00036"], rules=[], rules_text=None)},
    {"id": "tree_rule", "title": "나무 교환과 자유 문구 마이룰", "expect": "need_info",
     "summary": "“나무는 나무끼리만” — 자동 해석하지 않는 자유 문구",
     **_known([_line("island_tree/00229")], [_line("island_tree/00209")], wishlist=None,
              rules=[{"id": "r1", "kind": "unparsed", "strength": "required",
                      "profile_text": "나무는 나무끼리만 교환해요"},
                     {"id": "r2", "kind": "same_rarity", "strength": "preferred",
                      "profile_text": "같은 레어도끼리 교환해요"}],
              rules_text="나무는 나무끼리만 교환해요 / 같은 레어도끼리 교환해요")},
    {"id": "rule_conflict", "title": "필수 마이룰과 어긋나는 교환", "expect": "caution",
     "summary": "상대의 ‘같은 희귀도’ 필수 조건에 R ↔ SR 제안",
     **_known([_line("hom_makeup_eye/00679")], [_line("island_tree/00316")],
              wishlist=[], rules=[{"id": "r1", "kind": "same_rarity", "strength": "required",
                                   "profile_text": "같은 레어도끼리 교환해요"}],
              rules_text="같은 레어도끼리 교환해요")},
    {"id": "unknown", "title": "정보가 부족한 교환", "expect": "need_info",
     "summary": "상대 정보와 내 정보를 거의 모르는 상태",
     "proposal": {"give": [_line("hom_hair_set/00849")], "receive": [_line("hom_onepiece/00871")]},
     "user": None, "counterparty": None, "are_friends": None, "rules_text": None},
    {"id": "official", "title": "공식 조건에 걸리는 교환", "expect": "blocked",
     "summary": "보내려는 아이템을 한 개만 가진 경우",
     "proposal": {"give": [_line("island_background/00918")], "receive": [_line("island_background/00882")]},
     "user": {**_profile([_line("island_background/00918")], level=24, gp=600, held=1)},
     "counterparty": _profile([_line("island_background/00882")], level=18, gp=450,
                              wishlist=["island_background/00918"], rules=[]),
     "are_friends": True, "rules_text": None},
]


def build_request(preset, now=None):
    now = now or datetime.now(KST)
    engine = {"proposal": deepcopy(preset["proposal"]), "user": deepcopy(preset["user"]),
              "counterparty": deepcopy(preset["counterparty"]), "profile_origin": "synthetic",
              "are_friends": preset["are_friends"],
              "evaluated_at": now.astimezone(KST).replace(microsecond=0).isoformat(),
              "request_state": "draft"}
    return {"trade_id": f"demo-{preset['id']}-{uuid.uuid4().hex[:8]}", "engine_request": engine,
            "counterparty_rules_text": preset["rules_text"], "counterparty_history": None}


def preset_list(now=None):
    return [{"id": p["id"], "title": p["title"], "summary": p["summary"],
             "trade_request": build_request(p, now)} for p in PRESETS]
