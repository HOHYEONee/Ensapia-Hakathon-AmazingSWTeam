import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from contracts import ContractError, canonical_group_id
from features import BaselineAdapter

ROOT = Path(__file__).resolve().parent.parent

def mock(name):
    return json.loads((ROOT / "mocks" / (name + ".json")).read_text(encoding="utf-8"))


class BaselineAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.adapter = BaselineAdapter()

    def test_direction_and_neutral_context(self):
        result = self.adapter.analyze(mock("trade_scenario"))
        f = result.agent_context()
        self.assertEqual(f["perspective"], "counterparty")
        self.assertEqual(f["receives"][0]["item_id"], "island_tree/00229")
        self.assertEqual(f["gives"][0]["item_id"], "hom_hair_set/00853")
        self.assertEqual(f["wish_delta_received_minus_given"], 24161 - 1102)
        for key in ("scenario_id", "group_id", "tags", "signals", "review_status", "explanation"):
            self.assertNotIn(key, f)
        self.assertIn("explanation", result.baseline_response)
        self.assertEqual(result.metadata["scenario_id"], "S001")

    def test_request_envelope_and_template_only(self):
        request = mock("trade_request")
        request["engine_request"]["explanation_mode"] = "ai"
        before = copy.deepcopy(request)
        with patch("engine.exchange_engine.explain.select_with_openai", side_effect=AssertionError("network")):
            result = self.adapter.analyze(request)
        self.assertEqual(result.baseline_response["explanation"]["mode"], "template")
        self.assertEqual(request, before)
        self.assertEqual(result.metadata["trade_id"], request["trade_id"])

    def test_real_snapshot_and_recomputed_sale_state(self):
        f = self.adapter.analyze(mock("trade_scenario")).facts
        tree = f["receives"][0]["item"]
        hair = f["gives"][0]["item"]
        self.assertAlmostEqual(tree["wish_percentile_in_rarity"], 89.8316)
        self.assertTrue(tree["is_tree"])
        self.assertIsNone(tree["tradeable"])
        self.assertTrue(f["requester_profile"]["tradeability"][tree["item_id"]])
        self.assertEqual(hair["sale_status_at_snapshot"], "on_sale")
        self.assertEqual(hair["sale_state_at_evaluation"], "ended")
        self.assertEqual(hair["days_since_sale_end_at_evaluation"], 24)

    def test_gate_states(self):
        for name, gate in (("trade_scenario", "eligible_on_inputs"),
                           ("scenario_blocked", "blocked"), ("scenario_unknown", "needs_review")):
            with self.subTest(name=name):
                f = self.adapter.analyze(mock(name)).facts
                self.assertEqual(f["decision_gate"]["state"], gate)
        self.assertEqual(self.adapter.analyze(mock("trade_scenario")).facts["preference_status"],
                         "preference_mismatch")

    def test_required_preference_blocked(self):
        case = mock("trade_scenario")
        case["engine_request"]["counterparty"]["rules"][0]["strength"] = "required"
        f = self.adapter.analyze(case).facts
        self.assertEqual(f["preference_status"], "required_mismatch")
        self.assertEqual(f["decision_gate"]["state"], "blocked")
        self.assertTrue(f["decision_gate"]["blocking_check_ids"])

    def test_unknown_required_not_automatic_rejection(self):
        case = mock("trade_scenario")
        case["engine_request"]["counterparty"]["rules"] = [
            {"id": "u", "kind": "unparsed", "strength": "required"}]
        f = self.adapter.analyze(case).facts
        self.assertEqual(f["decision_gate"]["state"], "needs_review")
        self.assertFalse(f["decision_gate"]["blocking_check_ids"])

    def test_bundle_aggregation_and_no_fake_wish_delta(self):
        case = mock("trade_scenario")
        p = case["engine_request"]["proposal"]
        p["give"].append(copy.deepcopy(p["give"][0]))
        case["group_id"] = canonical_group_id(p)
        case["engine_request"]["user"]["inventory"]["island_tree/00229"] = 3
        f = self.adapter.analyze(case).facts
        self.assertEqual(f["receives_quantity"], 2)
        self.assertEqual(len(f["receives"]), 1)
        self.assertEqual(f["receives"][0]["quantity"], 2)
        self.assertIsNone(f["wish_delta_received_minus_given"])

    def test_reject_before_snapshot(self):
        case = mock("trade_scenario")
        case["engine_request"]["evaluated_at"] = "2026-11-07T23:59:00+09:00"
        with self.assertRaisesRegex(ContractError, "predates"):
            self.adapter.analyze(case)

    def test_validation_and_detached_context(self):
        case = mock("trade_scenario")
        case["group_id"] = "0" * 64
        with self.assertRaises(ContractError):
            self.adapter.analyze(case)
        result = self.adapter.analyze(mock("trade_scenario"))
        f = result.agent_context()
        f["receives"][0]["item"]["rarity"] = "N"
        self.assertEqual(result.facts["receives"][0]["item"]["rarity"], "SR")
        self.assertEqual(self.adapter.analyze(mock("trade_scenario")).facts["receives"][0]["item"]["rarity"], "SR")

    def test_evidence_and_hashes(self):
        result = self.adapter.analyze(mock("trade_scenario"))
        evidence = result.facts["evidence"]
        ids = {s["id"] for s in evidence["sources"]}
        self.assertTrue(set(evidence["retrieved_ids"]) <= ids)
        self.assertTrue(all(s["kind"] in ("community_practice", "personal_opinion")
                            for s in evidence["community_context"]))
        self.assertEqual(len(result.metadata["dataset_sha256"]), 64)
        self.assertEqual(len(result.metadata["baseline"]["catalog_sha256"]), 64)

if __name__ == "__main__":
    unittest.main()
