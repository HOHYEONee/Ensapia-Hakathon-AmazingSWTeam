"""Game-native trade experience: profile auto-load, my-rule reading, the buddy's voice and
the general / technical mode split. Run from the repository root:

    python -m unittest discover -s backend/tests -t . -v
"""
import copy
import importlib.util
import json
from pathlib import Path
import re
import unittest

from fastapi.testclient import TestClient

from backend import companion, myrules
from backend.analyzers import ModelAnalyzer
from backend.app import create_app
from backend.catalog import load_items
from backend.profiles import DemoProfileProvider, ProfileError, TradeBuilder, resolve_wishlist
from backend.service import TradeService
from backend.tests.test_final_hardening import Personalizer
from contracts import ContractValidator

ROOT = Path(__file__).resolve().parent.parent.parent
V2 = ROOT / "models/model_v2_interaction.joblib"
HAS_ML = V2.exists() and all(importlib.util.find_spec(m) is not None for m in ("numpy", "sklearn", "joblib"))
VALIDATOR = ContractValidator()
ITEMS = load_items()
PROVIDER = DemoProfileProvider()
SCENARIOS = {s["id"]: s for s in PROVIDER.scenarios}
UNIFORM = {f"P{i}": 0.125 for i in range(1, 9)}
# Nothing with these names may leave through /api/game/*.
HIDDEN_KEYS = {"suitability_score", "assessment", "confidence", "risk_level", "weights", "observations", "token",
               "agent_results", "probabilities", "persona_id", "personalization", "analysis", "trade_request",
               "perspectives", "model_view", "official", "personal", "trace", "candidates"}
PERSONA_NAMES = ("희귀도 우선형", "위시 카운트 우선형", "고위시 아이템 보존형", "획득 난이도 중시형", "한정판 수집형",
                 "단일 아이템 가치 중시형", "개인 만족 우선형", "복합 조건 중시형")


def kinds(text):
    return [(i["kind"], i["strength"], i["via"]) for i in myrules.parse(text, ITEMS)["interpretations"]]


def walk(value, path=""):
    """Every (path, key-or-string) inside a JSON value."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield path, key
            yield from walk(inner, f"{path}/{key}")
    elif isinstance(value, list):
        for inner in value:
            yield from walk(inner, path)
    elif isinstance(value, str):
        yield path, value


def payload(scenario_id):
    scenario = SCENARIOS[scenario_id]
    return {"partner_id": scenario["partner_id"], "give": scenario["give"], "receive": scenario["receive"]}


class Flow(unittest.TestCase):
    """One browser session against an app whose model is the small test stand-in."""

    def setUp(self):
        self.app = create_app(analyzer=ModelAnalyzer("fake", Personalizer().analyze))
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def post(self, path, body, expect=200, client=None):
        response = (client or self.client).post(path, json=body)
        self.assertEqual(response.status_code, expect, response.text)
        return response.json()

    def advice(self, scenario_id, **kwargs):
        return self.post("/api/game/advice", payload(scenario_id), **kwargs)

    def trace(self, client=None):
        return (client or self.client).get("/api/tech/trace").json()

    def send_and_answer(self, scenario_id, answer):
        advice = self.advice(scenario_id)
        sent = self.post("/api/game/send", {"trade_id": advice["trade_id"]})
        self.assertIsNotNone(sent["ask"], "this request was expected to be followed by the preference question")
        return advice, self.post("/api/game/preference", {"trade_id": advice["trade_id"], "answer": answer})


class MyRuleReading(unittest.TestCase):
    def test_examples_from_the_brief(self):
        self.assertEqual(kinds("같은 레어도끼리 교환해요!"), [("same_rarity", "required", "contract")])
        self.assertEqual(kinds("위시템 우선이에요~"), [("wishlist_only", "preferred", "contract")])
        self.assertEqual(kinds("위시템만 받아요"), [("wishlist_only", "required", "contract")])
        self.assertEqual(kinds("나무는 나무끼리 부탁드려요"), [("group_match", "required", "extension")])
        self.assertEqual(kinds("1:1 교환만 해요"), [("same_quantity", "required", "contract")])

    def test_required_and_preferred_are_read_from_the_wording(self):
        self.assertEqual(kinds("가급적 같은 레어도로 부탁드려요")[0][1], "preferred")
        self.assertEqual(kinds("위시템이면 좋아요")[0][1], "preferred")
        self.assertEqual(kinds("반드시 같은 레어도로!")[0][1], "required")
        self.assertEqual(kinds("같은 레어도만 받아요")[0][1], "required")

    def test_negation_makes_no_rule(self):
        for text in ("레어도는 상관없어요", "같은 레어도 아니어도 돼요"):
            parsed = myrules.parse(text, ITEMS)
            self.assertEqual(parsed["rules"], [], text)
            self.assertEqual([c["status"] for c in parsed["clauses"]], ["no_constraint"], text)

    def test_several_rules_in_one_sentence_and_several_sentences(self):
        self.assertEqual([k[0] for k in kinds("같은 레어도끼리, 1:1 교환만 해요")], ["same_rarity", "same_quantity"])
        parsed = myrules.parse("같은 레어도끼리 교환해요!\n위시템 우선이에요~", ITEMS)
        self.assertEqual([(r["id"], r["kind"], r["strength"]) for r in parsed["rules"]],
                         [("r1", "same_rarity", "required"), ("r2", "wishlist_only", "preferred")])
        self.assertEqual([c["rule_ids"] for c in parsed["clauses"]], [["r1"], ["r2"]])

    def test_exception_is_kept_with_its_rule(self):
        parsed = myrules.parse("같은 레어도끼리 교환해요. 단, 위시템이면 레어도 상관없어요!", ITEMS)
        self.assertEqual([c["status"] for c in parsed["clauses"]], ["parsed", "exception"])
        self.assertEqual(len(parsed["rules"]), 1)
        # The contract cannot say "unless": the rule travels as unparsed and the checker gets the rest.
        self.assertEqual(parsed["rules"][0]["kind"], "unparsed")
        extension = parsed["extensions"]["r1"]
        self.assertEqual((extension["op"], extension["base"]["kind"], extension["unless_wishlist"]),
                         ("contract", "same_rarity", True))

    def test_what_cannot_be_read_stays_unknown(self):
        parsed = myrules.parse("분위기 맞는 아이템이면 환영이에요", ITEMS)
        self.assertEqual([(r["kind"], r["id"] in parsed["extensions"]) for r in parsed["rules"]], [("unparsed", False)])
        self.assertEqual(parsed["summary"]["unresolved_rules"], 1)
        # Half-understood sentences keep the half that was not understood.
        parsed = myrules.parse("나무는 나무끼리, 빠른 진행 원해요", ITEMS)
        self.assertEqual(parsed["clauses"][0]["status"], "partial")
        self.assertEqual([i["via"] for i in parsed["interpretations"]], ["extension", "unresolved"])
        self.assertEqual(parsed["rules"][1]["profile_text"], "빠른 진행 원해요")
        # A relaxing sentence followed by something unread is not "no rule".
        parsed = myrules.parse("레어도는 상관없어요, 분위기 맞는 것만요", ITEMS)
        self.assertEqual([r["kind"] for r in parsed["rules"]], ["unparsed"])
        # A polite tail is not a condition.
        self.assertEqual(kinds("같은 레어도끼리 교환해요, 잘 부탁드려요"), [("same_rarity", "required", "contract")])

    def test_wish_count_wording_is_not_a_wishlist_rule(self):
        parsed = myrules.parse("위시 차이는 5천 이내로 부탁드려요", ITEMS)
        self.assertEqual([(r["kind"], r.get("value")) for r in parsed["rules"]], [("max_wish_gap", 5000)])
        self.assertEqual(myrules.parse("위시 차이 1,000 이하만", ITEMS)["rules"][0]["value"], 1000)

    def test_missing_text_is_unknown_and_empty_text_is_empty(self):
        self.assertEqual(myrules.parse(None, ITEMS)["status"], "not_provided")
        self.assertEqual((myrules.parse("", ITEMS)["status"], myrules.parse("", ITEMS)["rules"]), ("parsed", []))
        builder = TradeBuilder(ITEMS, PROVIDER)
        for scenario in PROVIDER.scenarios:
            request, _, partner, _ = builder.build(scenario["partner_id"], scenario["give"], scenario["receive"])
            VALIDATOR.validate("trade_request", request)
            rules = request["engine_request"]["counterparty"]["rules"]
            self.assertEqual(rules is None, partner["raw"].get("myrule_text") is None, scenario["id"])

    def test_reading_is_deterministic(self):
        text = "같은 레어도끼리 교환해요. 단, 위시템이면 레어도 상관없어요!\n야미템은 안 받아요"
        self.assertEqual(myrules.parse(text, ITEMS), myrules.parse(text, ITEMS))


class WishlistMatching(unittest.TestCase):
    def test_id_then_exact_name_then_single_fragment(self):
        name = ITEMS["island_tree/00304"]["name_ko"]
        resolved = resolve_wishlist([{"item_id": "island_tree/00229"}, {"name": name}, name[:-2]], ITEMS)
        self.assertEqual([e["method"] for e in resolved["entries"]][:2], ["item_id", "exact_name"])
        self.assertEqual(resolved["item_ids"][:2], ["island_tree/00229", "island_tree/00304"])

    def test_ambiguous_and_unknown_names_are_never_chosen(self):
        partner = TradeBuilder(ITEMS, PROVIDER).loaded("demo-u03")["wishlist"]
        ambiguous = [e for e in partner["entries"] if e["status"] == "ambiguous"]
        self.assertEqual(len(ambiguous), 1)
        self.assertGreater(len(ambiguous[0]["candidates"]), 1)
        self.assertIsNone(ambiguous[0]["item_id"])
        self.assertFalse(set(ambiguous[0]["candidates"]) & set(partner["item_ids"]))
        self.assertEqual(set(partner["uncertain"]), set(ambiguous[0]["candidates"]))
        missing = resolve_wishlist([{"name": "무지개 솜사탕 나무"}, {"item_id": "nope/0"}], ITEMS)
        self.assertEqual((missing["item_ids"], missing["summary"]["not_found"]), ([], 2))

    def test_no_wishlist_is_unknown_not_empty(self):
        self.assertEqual((resolve_wishlist(None, ITEMS)["known"], resolve_wishlist(None, ITEMS)["item_ids"]), (False, None))
        self.assertEqual(resolve_wishlist([], ITEMS)["item_ids"], [])


class CustomProvider:
    """A tiny profile source, to reach cases the bundled demo profiles do not contain."""
    source = {"kind": "synthetic_test", "connected_to_game": False}
    notice = "test"
    viewer_id = "me"

    def __init__(self, partner):
        base = {"hom_level": 20, "transfer_id_registered": True, "gp_balance": 500, "not_tradeable": []}
        self.profiles = {
            "me": {**base, "user_id": "me", "nickname": "나", "friends": ["you"], "myrule_text": "", "wishlist": [],
                   "inventory": {"hom_acc_lefthand/00151": 2, "island_background/00918": 2, "island_tree/00304": 2}},
            "you": {**base, "user_id": "you", "nickname": "너", "friends": ["me"],
                    "inventory": {"island_background/00930": 2, "island_tree/00313": 2}, **partner}}

    def get(self, user_id):
        return self.profiles.get(user_id)

    def all(self):
        return list(self.profiles.values())


class ExtendedChecks(unittest.TestCase):
    """Rules the contract cannot express are decided by the existing rule checker."""

    service = TradeService()

    def check(self, partner, give, receive, extensions=True):
        builder = TradeBuilder(ITEMS, CustomProvider(partner))
        request, ext, _, _ = builder.build("you", [{"item_id": give, "quantity": 1}], [{"item_id": receive, "quantity": 1}])
        view = self.service.analyze(request, ext if extensions else None)
        return view, view["personal"]["checks"][0]

    def test_tree_for_tree(self):
        rule = {"myrule_text": "나무는 나무끼리 부탁드려요", "wishlist": []}
        view, check = self.check(rule, "island_tree/00304", "island_tree/00313")
        self.assertEqual(check["status"], "pass")
        view, check = self.check(rule, "island_background/00918", "island_tree/00313")
        self.assertEqual((check["status"], view["personal"]["status"]), ("fail", "required_mismatch"))
        self.assertTrue(view["analysis"]["rule_conflicts"])          # same road as any required my-rule
        view, check = self.check(rule, "island_background/00918", "island_background/00930")
        self.assertEqual(check["status"], "not_applicable")           # no tree on either side
        self.assertEqual(view["analysis"]["rule_conflicts"], [])

    def test_without_extensions_the_existing_behaviour_is_unchanged(self):
        rule = {"myrule_text": "나무는 나무끼리 부탁드려요", "wishlist": []}
        view, check = self.check(rule, "island_background/00918", "island_tree/00313", extensions=False)
        self.assertEqual((check["status"], check["code"]), ("unknown", "unparsed"))
        self.assertEqual(view["analysis"]["rule_conflicts"], [])

    def test_exception_relaxes_only_wishlist_items(self):
        text = "같은 레어도끼리 교환해요. 단, 위시템이면 레어도 상관없어요!"
        tree, back = ITEMS["island_tree/00313"], ITEMS["island_background/00918"]
        self.assertNotEqual(tree["rarity"], back["rarity"], "fixture must differ in rarity")
        _, check = self.check({"myrule_text": text, "wishlist": [{"item_id": "island_background/00918"}]},
                              "island_background/00918", "island_tree/00313")
        self.assertEqual((check["status"], check["details"]["exception_applied"]), ("pass", True))
        view, check = self.check({"myrule_text": text, "wishlist": []}, "island_background/00918", "island_tree/00313")
        self.assertEqual((check["status"], view["personal"]["status"]), ("fail", "required_mismatch"))

    def test_ambiguous_wishlist_name_is_unknown_not_a_violation(self):
        partner = {"myrule_text": "위시템만 받아요", "wishlist": [{"name": "티켓 레플리카"}]}
        view, check = self.check(partner, "hom_acc_lefthand/00151", "island_tree/00313")
        self.assertEqual(check["status"], "unknown")
        self.assertTrue(check["details"]["wishlist_ambiguous"])
        self.assertEqual(view["analysis"]["rule_conflicts"], [])
        view, check = self.check(partner, "island_background/00918", "island_tree/00313")   # not a candidate at all
        self.assertEqual((check["status"], view["personal"]["status"]), ("fail", "required_mismatch"))

    def test_items_must_come_from_the_owners_bag(self):
        builder = TradeBuilder(ITEMS, PROVIDER)
        line = lambda item_id: [{"item_id": item_id, "quantity": 1}]
        with self.assertRaises(ProfileError):
            builder.build("demo-u01", line("island_tree/00229"), line("island_tree/00229"))      # not mine
        with self.assertRaises(ProfileError):
            builder.build("demo-me", line("island_tree/00304"), line("island_tree/00299"))       # myself
        with self.assertRaises(ProfileError):
            builder.build("nobody", line("island_tree/00304"), line("island_tree/00229"))


class GeneralMode(Flow):
    def test_pages(self):
        home = self.client.get("/").text
        self.assertIn("교환 도우미", home)
        self.assertIn("play.js", home)
        self.assertIn("기술 데모 모드", self.client.get("/tech").text)
        self.assertIn("mode-badge", self.client.get("/classic").text)          # the earlier dashboard is kept
        for path in ("/play.js", "/play.css", "/tech.js", "/tech.css", "/app.js"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        # The general screen has no place for scores, weights or persona reports.
        for path in ("/", "/play.js"):
            text = self.client.get(path).text
            for word in ("적합도", "가중치", "페르소나", "수락 확률", "성사 가능성", "suitability", "weights"):
                self.assertNotIn(word, text, f"{word} in {path}")

    def test_profiles_are_marked_as_synthetic(self):
        boot = self.client.get("/api/game/bootstrap").json()
        self.assertIn("합성", boot["notice"])
        self.assertIn("실제 게임 이용자", boot["notice"])
        self.assertEqual((boot["source"]["kind"], boot["source"]["connected_to_game"]), ("synthetic_demo", False))
        self.assertEqual(len(boot["partners"]), 9)
        self.assertNotIn(boot["me"]["user_id"], [p["user_id"] for p in boot["partners"]])
        detail = self.client.get("/api/game/partners/demo-u01").json()
        self.assertEqual(detail["partner"]["myrule"]["text"], "같은 레어도끼리 교환해요!\n위시템 우선이에요~")
        self.assertTrue(all(i["item_id"] in ITEMS for i in detail["partner"]["inventory"]))
        self.assertEqual(self.client.get("/api/game/partners/nobody").status_code, 404)

    def test_partner_and_items_are_all_the_user_gives(self):
        advice = self.advice("mutual_wish")
        self.assertEqual(set(payload("mutual_wish")), {"partner_id", "give", "receive"})
        trade = self.trace()["trade"]
        request, raw = trade["trade_request"], trade["profile"]["partner_raw"]
        VALIDATOR.validate("trade_request", request)
        self.assertEqual(request["trade_id"], advice["trade_id"])
        counterparty = request["engine_request"]["counterparty"]
        self.assertEqual(request["counterparty_rules_text"], raw["myrule_text"])
        self.assertEqual([(r["kind"], r["strength"]) for r in counterparty["rules"]],
                         [("same_rarity", "required"), ("wishlist_only", "preferred")])
        self.assertEqual(counterparty["wishlist"], trade["wishlist"]["partner"]["item_ids"])
        self.assertEqual(len(counterparty["wishlist"]), len(raw["wishlist"]))      # every entry was matched
        self.assertEqual(counterparty["inventory"], raw["inventory"])
        self.assertEqual(counterparty["hom_level"], raw["hom_level"])
        self.assertEqual(request["engine_request"]["profile_origin"], "synthetic")
        self.assertEqual(request["engine_request"]["are_friends"], True)

    def test_another_partner_gives_another_result(self):
        give = [{"item_id": "hom_makeup_eye/00679", "quantity": 1}]
        seen = {}
        for partner, receive in (("demo-u01", "island_tree/00316"), ("demo-u07", "island_tree/00296"),
                                 ("demo-u05", "island_background/00915")):
            advice = self.post("/api/game/advice", {"partner_id": partner, "give": give,
                                                    "receive": [{"item_id": receive, "quantity": 1}]})
            trade = self.trace()["trade"]
            seen[partner] = (advice["companion"]["topic"], tuple(advice["companion"]["lines"]),
                             json.dumps(trade["trade_request"]["engine_request"]["counterparty"]["rules"], sort_keys=True),
                             tuple(trade["trade_request"]["engine_request"]["counterparty"]["wishlist"]))
        self.assertEqual(seen["demo-u01"][0], "required_conflict")
        self.assertEqual(seen["demo-u07"][0], "partner_wish")           # the exception applies to a wishlist item
        self.assertEqual(len({v[1] for v in seen.values()}), 3)
        self.assertEqual(len({v[2] for v in seen.values()}), 3)
        self.assertEqual(len({v[3] for v in seen.values()}), 3)

    def test_required_and_preferred_are_told_apart(self):
        required = self.advice("rarity_conflict")
        trade = self.trace()["trade"]
        self.assertEqual((required["companion"]["topic"], required["companion"]["tone"]), ("required_conflict", "care"))
        self.assertEqual(trade["personal"]["status"], "required_mismatch")
        self.assertEqual(trade["analysis"]["suitability_score"], 0)
        self.assertTrue(required["can_send"])                             # the player still decides
        self.assertEqual(required["companion"]["highlight_rules"], ["r1"])
        preferred = self.advice("preferred_mismatch")
        trade = self.trace()["trade"]
        self.assertEqual(preferred["companion"]["topic"], "preferred_mismatch")
        self.assertEqual(trade["personal"]["status"], "preference_mismatch")
        self.assertEqual(trade["analysis"]["rule_conflicts"], [])
        self.assertNotEqual(trade["analysis"]["suitability_score"], 0)

    def test_unreadable_myrule_is_not_applied(self):
        self.advice("unparsed_rule")
        trade = self.trace()["trade"]
        unknown = [c for c in trade["personal"]["checks"] if c["code"] == "unparsed" and not c["details"].get("extension")]
        self.assertTrue(unknown)
        self.assertEqual({c["status"] for c in unknown}, {"unknown"})
        self.assertEqual(trade["analysis"]["rule_conflicts"], [])
        self.assertGreater(trade["myrule"]["summary"]["unresolved_rules"], 0)
        detail = self.client.get("/api/game/partners/demo-u06").json()["partner"]
        self.assertIn(False, [c["understood"] for c in detail["myrule"]["clauses"]])

    def test_official_violation_blocks_the_request(self):
        for scenario in ("single_copy", "low_level", "not_friends"):
            with self.subTest(scenario=scenario):
                advice = self.advice(scenario)
                trade = self.trace()["trade"]
                self.assertEqual((advice["companion"]["topic"], advice["can_send"]), ("official_fail", False))
                self.assertEqual(trade["official"]["status"], "blocked")
                self.assertEqual(trade["analysis"]["suitability_score"], 0)
                self.post("/api/game/send", {"trade_id": advice["trade_id"]}, expect=409)
                self.assertEqual(trade["results"], [])

    def test_nothing_numeric_or_technical_reaches_the_general_screen(self):
        bodies = [self.client.get("/api/game/bootstrap").json(), self.client.get("/api/game/partners/demo-u03").json()]
        spoken = []
        for scenario, answer in (("wish_gap", "like"), ("info_scarce", None), ("tree_for_tree", "dislike"),
                                 ("rarity_conflict", None), ("low_level", None)):
            advice = self.advice(scenario)
            bodies.append(advice)
            spoken += advice["companion"]["lines"] + advice["companion"]["more"]
            if not advice["can_send"]:
                continue
            sent = self.post("/api/game/send", {"trade_id": advice["trade_id"]})
            bodies.append(sent)
            if sent["ask"] and answer:
                bodies.append(self.post("/api/game/preference", {"trade_id": advice["trade_id"], "answer": answer}))
            bodies.append(self.post("/api/game/result", {"trade_id": advice["trade_id"], "result": "completed"}))
        for body in bodies:
            keys = {key for _, key in walk(body)}
            self.assertFalse(keys & HIDDEN_KEYS, keys & HIDDEN_KEYS)
            for part in ("companion", "ask"):
                spoken += (body.get(part) or {}).get("lines", [])
        self.assertGreater(len(spoken), 12)
        for line in spoken:
            for word in companion.FORBIDDEN + PERSONA_NAMES:
                self.assertNotIn(word, line)
            self.assertIsNone(re.search(r"\d+\s*(점|퍼센트)|0\.\d", line), line)

    def test_both_modes_show_one_analysis(self):
        for scenario in ("mutual_wish", "tree_conflict", "exception_applies", "info_scarce"):
            with self.subTest(scenario=scenario):
                advice = self.advice(scenario)
                trace = self.trace()
                trade = trace["trade"]
                self.assertEqual(trade["trade_id"], advice["trade_id"])
                spoken = trade["companion"]["spoken"]
                self.assertEqual({k: spoken[k] for k in advice["companion"]}, advice["companion"])
                self.assertEqual(trade["companion"]["trace"]["can_send"], advice["can_send"])
                # Running the pipeline again on what the technical mode shows gives the same analysis.
                again = self.app.state.service.analyze(copy.deepcopy(trade["trade_request"]), trade["extensions"])
                self.assertEqual(again["analysis"], trade["analysis"])
                self.assertEqual(again["personal"], trade["personal"])
                self.assertEqual(again["official"], trade["official"])
                self.assertTrue(any(c["spoken"] for c in trade["companion"]["trace"]["candidates"]))
        self.assertEqual(len(trace["trades"]), 4)
        self.assertEqual(len(trace["limits"]), 4)

    def test_explicit_answers_are_learned_and_unsure_is_not(self):
        advice, answered = self.send_and_answer("wish_gap", "like")
        self.assertTrue(answered["learned"])
        personal = self.trace()["trade"]["personalization"]
        self.assertEqual(personal["at_analysis"]["weights"], UNIFORM)
        self.assertEqual(personal["current"]["observations"], 1)
        self.assertNotEqual(personal["current"]["weights"], UNIFORM)
        self.assertEqual((personal["history"][0]["decision"], personal["history"][0]["updated"]), ("accept", True))
        learned = personal["current"]["weights"]
        self.post("/api/game/preference", {"trade_id": advice["trade_id"], "answer": "like"}, expect=409)   # once
        # the next request is not followed by a question, the one after is
        skipped = self.advice("info_scarce")
        self.assertIsNone(self.post("/api/game/send", {"trade_id": skipped["trade_id"]})["ask"])
        _, unsure = self.send_and_answer("tree_for_tree", "unsure")
        self.assertFalse(unsure["learned"])
        personal = self.trace()["trade"]["personalization"]
        self.assertEqual(personal["current"]["observations"], 1)
        self.assertEqual(personal["current"]["weights"], learned)
        self.assertEqual((personal["history"][-1]["decision"], personal["history"][-1]["updated"]), (None, False))

    def test_dislike_is_learned_as_reject(self):
        _, answered = self.send_and_answer("wish_gap", "dislike")
        self.assertTrue(answered["learned"])
        history = self.trace()["trade"]["personalization"]["history"]
        self.assertEqual(history[0]["decision"], "reject")
        self.assertNotEqual(history[0]["weights_after"], history[0]["weights_before"])
        self.post("/api/game/preference", {"trade_id": "game-unknown", "answer": "like"}, expect=409)

    def test_violating_proposals_are_never_asked_about(self):
        advice = self.advice("rarity_conflict")
        sent = self.post("/api/game/send", {"trade_id": advice["trade_id"]})
        self.assertIsNone(sent["ask"])
        personal = self.trace()["trade"]["personalization"]
        self.assertFalse(personal["at_analysis"]["eligible"])
        self.assertIn("취향 학습에서 제외", personal["ask"]["reason"])
        self.post("/api/game/preference", {"trade_id": advice["trade_id"], "answer": "like"}, expect=409)
        self.assertEqual(personal["current"]["observations"], 0)

    def test_result_is_recorded_and_kept_apart_from_preference(self):
        advice = self.advice("tree_for_tree")
        self.post("/api/game/result", {"trade_id": advice["trade_id"], "result": "completed"}, expect=409)   # not sent yet
        self.post("/api/game/send", {"trade_id": advice["trade_id"]})
        self.post("/api/game/send", {"trade_id": advice["trade_id"]}, expect=409)                           # only once
        done = self.post("/api/game/result", {"trade_id": advice["trade_id"], "result": "rejected"})
        self.assertEqual(done["status"], "rejected")
        trade = self.trace()["trade"]
        results = [r["trade_result"] for r in trade["results"]]
        self.assertEqual([r["result"] for r in results], ["pending", "rejected"])
        for result in results:
            VALIDATOR.validate("trade_result", result)
            self.assertTrue(result["is_simulated"])
            self.assertEqual(result["previous_suitability_score"], trade["analysis"]["suitability_score"])
        self.assertEqual(trade["personalization"]["current"]["observations"], 0)     # the outcome teaches nothing
        self.post("/api/game/result", {"trade_id": advice["trade_id"], "result": "done"}, expect=422)

    def test_bad_requests_are_refused(self):
        line = lambda item_id, quantity=1: [{"item_id": item_id, "quantity": quantity}]
        bad = [{"partner_id": "nobody", "give": line("island_tree/00304"), "receive": line("island_tree/00229")},
               {"partner_id": "demo-u01", "give": line("island_tree/00229"), "receive": line("island_tree/00229")},
               {"partner_id": "demo-u01", "give": [], "receive": line("island_tree/00229")},
               {"partner_id": "demo-u01", "give": line("island_tree/00304", 0), "receive": line("island_tree/00229")},
               {"partner_id": "demo-u01", "give": line("island_tree/00304"), "receive": line("not/real")}]
        for body in bad:
            self.post("/api/game/advice", body, expect=422)
        self.assertFalse(self.trace()["available"])
        self.post("/api/game/send", {"trade_id": "game-000000000000"}, expect=409)

    def test_sessions_do_not_see_each_other(self):
        self.advice("mutual_wish")
        with TestClient(self.app) as other:
            self.assertFalse(self.trace(other)["available"])
        self.assertTrue(self.trace()["available"])

    def test_an_older_draft_cannot_be_sent(self):
        first = self.advice("mutual_wish")
        self.advice("tree_for_tree")
        self.post("/api/game/send", {"trade_id": first["trade_id"]}, expect=409)


class BuddyVoice(Flow):
    def test_templates_never_judge_score_or_decide(self):
        lines = companion.all_templates()
        self.assertGreater(len(lines), 80)
        for line in lines:
            for word in companion.FORBIDDEN + PERSONA_NAMES:
                self.assertNotIn(word, line)

    def test_advice_is_at_most_two_sentences_and_fits_the_situation(self):
        topics = {}
        for scenario in SCENARIOS:
            advice = self.advice(scenario)["companion"]
            topics[scenario] = advice["topic"]
            self.assertTrue(1 <= len(advice["lines"]) <= 2, advice["lines"])
            for line in advice["lines"]:
                self.assertIsNone(re.search(r"[.!?~]\s+\S", line), f"more than one sentence: {line}")
            self.assertIn(advice["base"], {"idle", "thinking", "waiting", "working", "error", "sleep"})
            self.assertIn(advice["play"], {None, "greet", "jump", "success", "surprise"})
        for scenario in ("rarity_conflict", "tree_conflict", "wishlist_only_conflict", "gap_rule_conflict", "exception_not_met"):
            self.assertEqual(topics[scenario], "required_conflict", scenario)
        for scenario in ("single_copy", "low_level", "not_friends"):
            self.assertEqual(topics[scenario], "official_fail", scenario)
        self.assertEqual(topics["mutual_wish"], "mutual_wish")
        self.assertEqual(topics["preferred_mismatch"], "preferred_mismatch")
        self.assertEqual(topics["exception_applies"], "partner_wish")
        self.assertGreaterEqual(len(set(topics.values())), 6)

    def test_result_reaction_depends_on_outcome_and_situation(self):
        seen = {}
        for scenario in ("tree_for_tree", "rarity_conflict"):
            for outcome in ("completed", "rejected", "expired", "cancelled"):
                advice = self.advice(scenario)
                self.post("/api/game/send", {"trade_id": advice["trade_id"]})
                seen[scenario, outcome] = tuple(self.post(
                    "/api/game/result", {"trade_id": advice["trade_id"], "result": outcome})["companion"]["lines"])
        for scenario in ("tree_for_tree", "rarity_conflict"):
            self.assertEqual(len({seen[scenario, o] for o in ("completed", "rejected", "expired", "cancelled")}), 4)
        for outcome in ("completed", "rejected"):       # the same outcome reads differently after a my-rule conflict
            self.assertNotEqual(seen["tree_for_tree", outcome], seen["rarity_conflict", outcome])

    def test_question_cadence(self):
        ask = lambda **kw: companion.ask_policy(**{"eligible": True, "enabled": True, "already_answered": False,
                                                   "answers": 0, "sends_since_ask": 0, "asked_before": False, **kw})[0]
        self.assertTrue(ask())
        self.assertFalse(ask(asked_before=True, sends_since_ask=0))
        self.assertTrue(ask(asked_before=True, sends_since_ask=1))
        self.assertFalse(ask(asked_before=True, sends_since_ask=1, answers=3))     # less often once it knows more
        self.assertTrue(ask(asked_before=True, sends_since_ask=2, answers=3))
        self.assertFalse(ask(eligible=False))
        self.assertFalse(ask(enabled=False))
        self.assertFalse(ask(already_answered=True))
        self.assertEqual([label for _, label in companion.ASK_OPTIONS],
                         ["마음에 들어요!", "제 취향은 아니에요.", "아직 잘 모르겠어요."])

    def test_taste_is_only_mentioned_with_enough_answers(self):
        feedback = lambda *answers: [{"answer": a, "updated": a != "unsure"} for a in answers]
        personal = {"observations": 3, "eligible": True, "assessment": "favorable"}
        self.assertIsNone(companion.taste_hint(personal, feedback("like", "like"))["hint"])
        self.assertIsNone(companion.taste_hint(personal, feedback("like", "unsure", "unsure", "unsure"))["hint"])
        self.assertIsNone(companion.taste_hint(None, feedback("like", "like", "like"))["hint"])
        self.assertIsNone(companion.taste_hint(personal, feedback("dislike", "dislike", "like"))["hint"])   # mixed signals
        self.assertIsNone(companion.taste_hint({**personal, "eligible": False}, feedback("like", "like", "like"))["hint"])
        self.assertEqual(companion.taste_hint(personal, feedback("like", "like", "like"))["hint"], "like")
        # Even then it is a question back to the player, never a statement about their taste.
        for line in companion.TASTE_ASIDES.values():
            self.assertTrue(line.rstrip().endswith("?"), line)

    def test_every_second_sentence_is_one_sentence(self):
        asides = (companion.REQUIRED_ASIDES + list(companion.PREFERRED_ASIDES.values())
                  + list(companion.TASTE_ASIDES.values()) + [companion.UNPARSED_ASIDE, companion.HESITANT_ASIDE])
        for line in asides:
            self.assertIsNone(re.search(r"[.!?~]\s+\S", line), line)

    def test_taste_line_appears_after_three_matching_answers(self):
        for scenario in ("wish_gap", "tree_for_tree", "info_scarce", "exception_applies", "mutual_wish"):
            advice = self.advice(scenario)
            sent = self.post("/api/game/send", {"trade_id": advice["trade_id"]})
            if sent["ask"]:
                self.post("/api/game/preference", {"trade_id": advice["trade_id"], "answer": "like"})
        trade = self.trace()["trade"]
        self.assertEqual(trade["personalization"]["current"]["observations"], 3)
        advice = self.advice("unparsed_rule")
        taste = self.trace()["trade"]["companion"]["trace"]["taste"]
        self.assertEqual((taste["answers"], taste["likes"]), (3, 3))
        self.assertLessEqual(len(advice["companion"]["lines"]), 2)


class MockMode(Flow):
    def setUp(self):
        self.app = create_app()
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def test_works_without_a_model_and_says_so_in_the_technical_mode(self):
        advice = self.advice("rarity_conflict")
        self.assertEqual(advice["companion"]["topic"], "required_conflict")        # deterministic checks still speak
        clear = self.advice("mutual_wish")
        self.assertEqual(clear["companion"]["topic"], "mutual_wish")
        sent = self.post("/api/game/send", {"trade_id": clear["trade_id"]})
        self.assertIsNone(sent["ask"])                                             # nothing to learn into
        trace = self.trace()
        self.assertEqual(trace["mode"]["kind"], "mock")
        self.assertFalse(trace["personalization_enabled"])
        self.assertIsNone(trace["trade"]["analysis"]["suitability_score"])
        self.assertNotIn("agent_results", trace["trade"]["analysis"])
        topics = [c["topic"] for c in trace["trade"]["companion"]["trace"]["candidates"]]
        self.assertFalse([t for t in topics if t.startswith("styles_")])           # no model, no model talk

    def test_myrule_playground(self):
        parsed = self.post("/api/tech/myrule", {"text": "나무는 나무끼리 부탁드려요\n1:1 교환만 해요"})
        self.assertEqual([r["kind"] for r in parsed["rules"]], ["unparsed", "same_quantity"])
        self.assertEqual(parsed["extensions"]["r1"]["op"], "group_match")
        self.assertEqual(self.post("/api/tech/myrule", {"text": None})["status"], "not_provided")
        self.post("/api/tech/myrule", {"text": 3}, expect=422)
        profiles = self.client.get("/api/tech/profiles").json()
        self.assertEqual(len(profiles["profiles"]), 10)
        self.assertEqual(len(profiles["scenarios"]), 15)
        self.assertFalse(profiles["source"]["connected_to_game"])


@unittest.skipUnless(HAS_ML, "frozen v2 model or ML runtime missing")
class WithTheReleasedModel(Flow):
    """The same flow on the frozen v2 model (not a fixture). Nothing here retrains or rewrites it."""

    @classmethod
    def setUpClass(cls):
        from ml.inference import Analyzer
        cls.analyzer = Analyzer(V2)

    def setUp(self):
        self.app = create_app(analyzer=ModelAnalyzer("v2", self.analyzer.analyze))
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def test_every_demo_scenario_reaches_its_situation(self):
        for scenario in PROVIDER.scenarios:
            with self.subTest(scenario=scenario["id"]):
                advice = self.advice(scenario["id"])
                self.assertEqual(advice["companion"]["topic"], scenario["expect"])
                trade = self.trace()["trade"]
                VALIDATOR.validate("trade_analysis", trade["analysis"])
                self.assertEqual(len(trade["analysis"]["agent_results"]), 8)

    def test_model_output_is_passed_through_untouched(self):
        self.advice("tree_for_tree")
        trade = self.trace()["trade"]
        direct = self.analyzer.analyze(copy.deepcopy(trade["trade_request"]))
        self.assertEqual(direct["agent_results"], trade["analysis"]["agent_results"])
        self.assertEqual(direct["suitability_score"], trade["analysis"]["suitability_score"])
        self.advice("tree_conflict")                       # an extension-only violation still zeroes the score
        trade = self.trace()["trade"]
        self.assertEqual((trade["analysis"]["suitability_score"], trade["analysis"]["assessment"]), (0, "unfavorable"))
        self.assertTrue(trade["analysis"]["rule_conflicts"])

    def test_real_answers_move_the_real_weights(self):
        _, answered = self.send_and_answer("wish_gap", "like")
        self.assertTrue(answered["learned"])
        current = self.trace()["trade"]["personalization"]["current"]
        self.assertEqual(current["observations"], 1)
        self.assertNotEqual(current["weights"], UNIFORM)
        self.assertAlmostEqual(sum(current["weights"].values()), 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
