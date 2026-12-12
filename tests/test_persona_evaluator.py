import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from contracts import ContractError
from agents import PersonaEvaluator

ROOT = Path(__file__).resolve().parents[1]

def scenario():
    return json.loads((ROOT / "mocks/trade_scenario.json").read_text(encoding="utf-8"))

def result():
    return {"evaluations": [
        {"persona_id": f"P{i}", "decision": "accept" if i % 2 else "reject",
         "reason": "테스트용 합성 판단", "positive_factors": [], "negative_factors": [],
         "rule_conflicts": [], "missing_information": []} for i in range(1, 9)]}

class PersonaEvaluatorTests(unittest.TestCase):
    def test_single_call_eight_labels_no_engine(self):
        complete = Mock(return_value=result())
        with patch("engine.exchange_engine.engine.TradeEngine.analyze", side_effect=AssertionError("unused")):
            evaluator = PersonaEvaluator(complete)
            labels = evaluator.evaluate(scenario())
        self.assertEqual(complete.call_count, 1)
        self.assertEqual(len(labels), 8)
        self.assertEqual({x["persona_id"] for x in labels}, {f"P{i}" for i in range(1, 9)})
        self.assertTrue(all(x["scenario_id"] == "S001" and x["is_synthetic"] for x in labels))

    def test_context_direction_and_scope(self):
        ev = PersonaEvaluator(Mock())
        ctx = ev.build_context(scenario())
        self.assertEqual(ctx["receives"][0]["item"]["item_id"], "island_tree/00229")
        self.assertEqual(ctx["gives"][0]["item"]["item_id"], "hom_hair_set/00853")
        self.assertEqual(len(ctx["personas"]), 8)
        self.assertTrue(all(x["kind"] != "official" for x in ctx["domain_knowledge"]["sources"]))
        for key in ("scenario_id", "group_id", "tags", "user", "validation", "explanation"):
            self.assertNotIn(key, ctx)
        self.assertIsNone(ctx["history"])

    def test_duplicates_invalid(self):
        out = result()
        out["evaluations"][1]["persona_id"] = "P1"
        with self.assertRaises(ContractError):
            PersonaEvaluator(Mock(return_value=out)).evaluate(scenario())

    def test_wrong_decision_invalid(self):
        out = result()
        out["evaluations"][0]["decision"] = "maybe"
        with self.assertRaises(ContractError):
            PersonaEvaluator(Mock(return_value=out)).evaluate(scenario())

    def test_missing_label_invalid(self):
        out = result()
        out["evaluations"].pop()
        with self.assertRaises(ContractError):
            PersonaEvaluator(Mock(return_value=out)).evaluate(scenario())

    def test_api_failure_not_abstain(self):
        with self.assertRaises(RuntimeError):
            PersonaEvaluator(Mock(side_effect=RuntimeError("API failed"))).evaluate(scenario())

    def test_bad_contract_no_call(self):
        s = scenario()
        s["group_id"] = "0" * 64
        complete = Mock()
        with self.assertRaises(ContractError):
            PersonaEvaluator(complete).evaluate(s)
        complete.assert_not_called()

if __name__ == "__main__":
    unittest.main()
