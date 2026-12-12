"""Q3/Q6 web service tests. Run from the repository root:

    python -m unittest discover -s backend/tests -t . -v
"""
import copy
from datetime import datetime, timedelta
import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from backend import character
from backend.analyzers import ENV, MockAnalyzer, ModelAnalyzer, load_analyzer
from backend.app import create_app
from backend.catalog import KST, load_items, sale_state
from backend.presets import PRESETS, build_request
from backend.results import ResultRecorder
from backend.tests import fake_model
from contracts import ContractValidator

VALIDATOR = ContractValidator()
BY_ID = {p["id"]: p for p in PRESETS}


def request_for(preset_id):
    return build_request(BY_ID[preset_id])


def statuses(view, group, code):
    return {c["scope"]: c["status"] for c in view[group]["checks"] if c["code"] == code}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sink_events = []
        cls.client = TestClient(create_app(recorder=ResultRecorder(sink=cls.sink_events.append)))
        cls.model_client = TestClient(create_app(analyzer=ModelAnalyzer("fake", fake_model.analyze)))

    def analyze(self, request, client=None, expect=200):
        response = (client or self.client).post("/api/analyze", json=request)
        self.assertEqual(response.status_code, expect, response.text)
        return response.json()


class Endpoints(Base):
    def test_meta_reports_mock_mode_honestly(self):
        meta = self.client.get("/api/meta").json()
        self.assertEqual(meta["mode"]["kind"], "mock")
        self.assertIn("Mock", meta["mode"]["notice"])
        self.assertEqual(meta["item_count"], 100)
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ok", "mode": "mock"})

    def test_items_are_the_real_catalog_without_invented_fields(self):
        items = self.client.get("/api/items").json()["items"]
        self.assertEqual(len(items), 100)
        catalog = load_items()
        for item in items:
            raw = catalog[item["item_id"]]
            self.assertEqual(item["wish_count"], raw["wish_count_current"])
            self.assertEqual(item["name"], raw["name_ko"] or raw["name_ja"])
            self.assertNotIn("price", item)
            self.assertNotIn("image_url", item)  # no official artwork is redistributed

    def test_frontend_is_served(self):
        self.assertIn("교환 도우미", self.client.get("/").text)
        self.assertEqual(self.client.get("/app.js").status_code, 200)
        self.assertEqual(self.client.get("/mascot/assets/frames/neutral.png").status_code, 200)


class Presets(Base):
    def test_every_preset_passes_the_contract_and_reaches_its_state(self):
        presets = self.client.get("/api/presets").json()["presets"]
        self.assertGreaterEqual(len(presets), 5)
        for preset, spec in zip(presets, PRESETS):
            with self.subTest(preset=spec["id"]):
                VALIDATOR.validate("trade_request", preset["trade_request"])
                self.assertEqual(preset["trade_request"]["engine_request"]["profile_origin"], "synthetic")
                view = self.analyze(preset["trade_request"])
                VALIDATOR.validate("trade_analysis", view["analysis"])
                self.assertEqual(view["character"]["state"], spec["expect"])
                self.assertLessEqual(len(view["cautions"]), 3)
                self.assertEqual(view["analysis"]["trade_id"], preset["trade_request"]["trade_id"])

    def test_presets_work_unchanged_with_a_model(self):
        for spec in PRESETS:
            with self.subTest(preset=spec["id"]):
                view = self.analyze(build_request(spec), self.model_client)
                self.assertEqual(view["mode"]["kind"], "model")
                VALIDATOR.validate("trade_analysis", view["analysis"])


class MockBoundary(Base):
    def test_mock_never_scores_or_invents_persona_results(self):
        view = self.analyze(request_for("similar"))
        analysis = view["analysis"]
        self.assertIsNone(analysis["suitability_score"])
        self.assertEqual(analysis["assessment"], "unknown")
        self.assertNotIn("agent_results", analysis)
        self.assertIn("ml_model", analysis["missing_information"])
        self.assertFalse(view["perspectives"]["has_model_results"])
        self.assertTrue(all(p["leaning"] is None and p["reason"] is None for p in view["perspectives"]["personas"]))
        self.assertIsNone(view["model_view"])

    def test_env_swaps_in_a_model_without_code_changes(self):
        self.assertIsInstance(load_analyzer(""), MockAnalyzer)
        for target in ("backend.tests.fake_model:analyze", "backend.tests.fake_model:Model"):
            with mock.patch.dict(os.environ, {ENV: target}):
                analyzer = load_analyzer()
            self.assertEqual(analyzer.kind, "model")
            self.assertEqual(analyzer.analyze(request_for("similar"))["suitability_score"], 90)
        with self.assertRaises(RuntimeError):
            load_analyzer("no_colon")

    def test_model_results_are_shown_as_given(self):
        view = self.analyze(request_for("similar"), self.model_client)
        self.assertEqual(view["analysis"]["suitability_score"], 90)
        personas = {p["persona_id"]: p for p in view["perspectives"]["personas"]}
        self.assertEqual(personas["P1"]["reason"], "테스트용 판단 이유 P1")
        self.assertEqual(personas["P8"]["leaning"], "사양하는 쪽")
        self.assertIsNone(personas["P8"]["reason"])  # probabilities carry no reason: none is invented

    def test_confirmed_violation_overrides_a_positive_model(self):
        for preset_id, state in (("official", "blocked"), ("rule_conflict", "caution")):
            with self.subTest(preset=preset_id):
                view = self.analyze(request_for(preset_id), self.model_client)
                self.assertEqual(view["analysis"]["suitability_score"], 0)
                self.assertEqual(view["analysis"]["assessment"], "unfavorable")
                self.assertTrue(view["analysis"]["rule_conflicts"])
                self.assertEqual(view["character"]["state"], state)

    def test_broken_model_is_reported_not_papered_over(self):
        def raises(_):
            raise ValueError("boom")
        bad_output = lambda r: {**fake_model.analyze(r), "assessment": "unfavorable"}  # 90 must be favorable
        wrong_trade = lambda r: {**fake_model.analyze(r), "trade_id": "other"}
        for analyzer in (raises, bad_output, wrong_trade, lambda r: {"trade_id": r["trade_id"]}):
            client = TestClient(create_app(analyzer=ModelAnalyzer("broken", analyzer)))
            body = self.analyze(request_for("similar"), client, expect=502)
            self.assertEqual(body["error"], "analysis")


class OfficialChecks(Base):
    def test_unknown_inputs_stay_unknown(self):
        view = self.analyze(request_for("unknown"))
        self.assertEqual(view["official"]["status"], "unknown")
        for code in ("hom_level", "transfer_registered", "postage", "duplicate_inventory", "item_tradeability"):
            self.assertEqual(set(statuses(view, "official", code).values()), {"unknown"}, code)
        self.assertEqual(statuses(view, "official", "friends"), {"trade": "unknown"})
        self.assertEqual(view["personal"]["status"], "unknown")
        ids = {t["id"] for t in view["to_check"]}
        self.assertIn("input.counterparty.wishlist", ids)
        self.assertIn("personal.counterparty.rules_not_reported", ids)
        self.assertEqual(view["analysis"]["rule_conflicts"], [])

    def test_each_official_condition_can_fail(self):
        base = request_for("similar")
        give = base["engine_request"]["proposal"]["give"][0]["item_id"]
        cases = {
            "hom_level": lambda e: e["user"].update(hom_level=9),
            "transfer_registered": lambda e: e["counterparty"].update(transfer_id_registered=False),
            "postage": lambda e: e["user"].update(gp_balance=29),
            "duplicate_inventory": lambda e: e["user"]["inventory"].update({give: 1}),
            "item_tradeability": lambda e: e["user"]["tradeability"].update({give: False}),
            "friends": lambda e: e.update(are_friends=False),
        }
        for code, mutate in cases.items():
            with self.subTest(code=code):
                request = copy.deepcopy(base)
                mutate(request["engine_request"])
                view = self.analyze(request)
                self.assertEqual(view["official"]["status"], "blocked")
                self.assertIn("fail", statuses(view, "official", code).values())
                self.assertEqual(view["character"]["state"], "blocked")
                self.assertEqual(view["analysis"]["suitability_score"], 0)
                self.assertEqual(view["cautions"][0]["kind"], "official")

    def test_quantity_limit_does_not_assert_the_unclear_rule(self):
        request = request_for("similar")
        engine = request["engine_request"]
        engine["proposal"]["give"][0]["quantity"] = 5
        engine["proposal"]["receive"][0]["quantity"] = 5
        self.assertEqual(statuses(self.analyze(request), "official", "quantity_limit"), {"trade": "unknown"})
        engine["proposal"]["give"][0]["quantity"] = 9
        self.assertEqual(statuses(self.analyze(request), "official", "quantity_limit"), {"trade": "fail"})

    def test_request_expiry_only_applies_to_a_sent_request(self):
        request = request_for("similar")
        engine = request["engine_request"]
        self.assertEqual(statuses(self.analyze(request), "official", "request_expiry"), {"trade": "not_applicable"})
        now = datetime.fromisoformat(engine["evaluated_at"])
        engine["request_state"] = "awaiting_recipient"
        engine["requested_at"] = (now - timedelta(hours=25)).isoformat()
        self.assertEqual(statuses(self.analyze(request), "official", "request_expiry"), {"trade": "fail"})
        engine["requested_at"] = (now - timedelta(hours=2)).isoformat()
        self.assertEqual(statuses(self.analyze(request), "official", "request_expiry"), {"trade": "pass"})
        del engine["requested_at"]
        self.assertEqual(statuses(self.analyze(request), "official", "request_expiry"), {"trade": "unknown"})

    def test_invalid_request_is_rejected_by_the_contract(self):
        request = request_for("similar")
        request["engine_request"]["proposal"]["give"][0]["item_id"] = "not/a-real-item"
        self.assertEqual(self.analyze(request, expect=422)["error"], "contract")
        self.assertEqual(self.client.post("/api/analyze", json={"trade_id": "x"}).status_code, 422)


class MyRules(Base):
    def rules(self, rules, wishlist=None, preset="similar"):
        request = request_for(preset)
        request["engine_request"]["counterparty"].update(rules=rules, wishlist=wishlist)
        return self.analyze(request)

    def test_required_and_preferred_are_kept_apart(self):
        rule = {"id": "r1", "kind": "same_rarity", "strength": "preferred"}
        view = self.rules([rule], preset="rule_conflict")
        self.assertEqual(view["personal"]["status"], "preference_mismatch")
        self.assertEqual(view["analysis"]["rule_conflicts"], [])
        self.assertIsNone(view["analysis"]["suitability_score"])
        self.assertEqual(view["cautions"][0]["kind"], "myrule_preferred")

    def test_wishlist_only_distinguishes_unknown_from_empty(self):
        rule = [{"id": "r1", "kind": "wishlist_only", "strength": "required"}]
        self.assertEqual(self.rules(rule, wishlist=None)["personal"]["checks"][0]["status"], "unknown")
        self.assertEqual(self.rules(rule, wishlist=[])["personal"]["checks"][0]["status"], "fail")
        self.assertEqual(self.rules(rule, wishlist=["island_tree/00304"])["personal"]["checks"][0]["status"], "pass")

    def test_free_text_is_never_interpreted(self):
        view = self.rules([{"id": "r1", "kind": "unparsed", "strength": "required",
                            "profile_text": "나무는 나무끼리만 교환해요"}])
        check = view["personal"]["checks"][0]
        self.assertEqual(check["status"], "unknown")
        self.assertEqual(view["analysis"]["rule_conflicts"], [])
        self.assertEqual(view["character"]["state"], "need_info")

    def test_forbidden_item_and_empty_rules(self):
        view = self.rules([{"id": "r1", "kind": "forbid_received_item", "strength": "required",
                            "value": "island_tree/00304"}])
        self.assertEqual(view["personal"]["status"], "required_mismatch")
        self.assertEqual(self.rules([])["personal"]["status"], "none_provided")


class Evidence(Base):
    def test_every_shown_fact_links_to_a_known_source(self):
        for spec in PRESETS:
            view = self.analyze(build_request(spec))
            rows = (view["cautions"] + view["official"]["checks"] + view["personal"]["checks"]
                    + view["comparison"]["signals"] + view["to_check"] + view["perspectives"]["viewpoints"])
            for row in rows:
                with self.subTest(preset=spec["id"], row=row["id"]):
                    self.assertTrue(row["source_ids"])
                    self.assertFalse(set(row["source_ids"]) - set(view["sources"]))
            kinds = {s["kind"] for s in view["sources"].values()}
            self.assertTrue({"official", "community", "opinion", "dataset", "input", "policy"} <= kinds)

    def test_wish_gap_is_flagged_only_for_comparable_items(self):
        codes = lambda v: {s["code"] for s in v["comparison"]["signals"]}
        self.assertIn("give_higher_wish", codes(self.analyze(request_for("wish_gap"))))
        self.assertNotIn("give_higher_wish", codes(self.analyze(request_for("rule_conflict"))))

    def test_sale_state_is_recomputed_for_the_evaluation_day(self):
        item = load_items()["island_tree/00291"]  # sold 2026-06-04 ~ 2026-12-02
        at = lambda day: datetime.fromisoformat(day + "T12:00:00+09:00").astimezone(KST)
        self.assertEqual(sale_state(item, at("2026-11-08")), "on_sale")
        self.assertEqual(sale_state(item, at("2026-12-13")), "ended")
        self.assertEqual(sale_state(load_items()["hom_acc_body/00196"], at("2026-12-13")), "not_applicable")


class CharacterVoice(Base):
    def test_no_verdict_score_or_recommendation_wording(self):
        lines = character.all_template_lines()
        for client in (self.client, self.model_client):
            for spec in PRESETS:
                persona = self.analyze(build_request(spec), client)["character"]
                lines += persona["lines"] + [l for r in persona["replies"].values() for l in r["lines"]]
        for line in lines:
            for word in character.FORBIDDEN:
                self.assertNotIn(word, line)
        self.assertFalse([l for l in lines if "90" in l], "the internal score must never be spoken")

    def test_every_required_state_exists_with_a_kit_animation(self):
        clips = {"idle", "greet", "jump", "surprise", "waiting", "thinking", "working", "success", "error", "sleep"}
        for state in ("greeting", "guide", "analyzing", "clear", "caution", "need_info", "blocked", "error", "result"):
            self.assertIn(character.STATES[state]["base"], clips)
            self.assertIn(character.STATES[state]["play"], clips | {None})
        replies = self.analyze(request_for("wish_gap"))["character"]
        self.assertEqual([q["id"] for q in replies["quick_replies"]],
                         ["why", "perspectives", "remove", "swap", "checklist"])


class Results(Base):
    def post(self, view, result, simulated=False, expect=200, **override):
        trade_result = {"trade_id": view["analysis"]["trade_id"], "result": result, "is_simulated": simulated,
                        "previous_suitability_score": view["analysis"]["suitability_score"], **override}
        response = self.client.post("/api/results", json={
            "trade_result": trade_result, "trade_analysis": view["analysis"],
            "trade_request": view["trade_request"]})
        self.assertEqual(response.status_code, expect, response.text)
        return response.json()

    def test_all_six_outcomes_are_recorded_and_linked(self):
        view = self.analyze(request_for("similar"))
        for index, result in enumerate(("pending", "accepted", "completed", "rejected", "cancelled", "expired"), 1):
            body = self.post(view, result)
            VALIDATOR.validate("trade_result", body["trade_result"])
            self.assertEqual(len(body["history"]), index)
            self.assertEqual(body["character"]["state"], "result")
        event = self.sink_events[-1]
        self.assertEqual(event["trade_result"]["trade_id"], view["analysis"]["trade_id"])
        self.assertEqual(event["trade_analysis"], view["analysis"])
        self.assertTrue(body["receipt"]["forwarded_to_personalization"])

    def test_simulated_and_user_reported_are_separated(self):
        view = self.analyze(request_for("similar"))
        self.assertEqual(self.post(view, "completed", simulated=True)["receipt"]["origin"], "demo_simulated")
        self.assertEqual(self.post(view, "completed", simulated=False)["receipt"]["origin"], "user_reported")

    def test_result_must_match_its_analysis(self):
        view = self.analyze(request_for("rule_conflict"))  # score 0
        self.post(view, "rejected", expect=422, previous_suitability_score=75)
        self.post(view, "rejected", expect=422, trade_id="another-trade")
        self.post(view, "done", expect=422)


if __name__ == "__main__":
    unittest.main()
