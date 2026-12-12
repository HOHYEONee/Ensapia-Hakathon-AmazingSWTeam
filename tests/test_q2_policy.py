import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from agents import PersonaEvaluator
from agents.run_pilot import run_pilot
from contracts import ContractError, read_jsonl

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "scenarios/sample_scenarios.jsonl"

def response():
    return {"evaluations": [
        {"persona_id": f"P{i}", "decision":"accept" if i%2 else "reject",
         "reason":"Mock only", "positive_factors":[], "negative_factors":[],
         "rule_conflicts":[], "missing_information":[]} for i in range(1,9)]}

class Q2PolicyTests(unittest.TestCase):
    def test_guidance_source_references(self):
        evaluator = PersonaEvaluator(Mock())
        ids = {r["id"] for r in evaluator.knowledge["sources"]}
        self.assertEqual(len(evaluator.knowledge["guidance"]), 5)
        for g in evaluator.knowledge["guidance"]:
            self.assertTrue(set(g["source_ids"]) <= ids)

    def test_invalid_conflict_and_factor_rejected(self):
        scenario = next(read_jsonl(SOURCE))
        bad = response()
        bad["evaluations"][0]["rule_conflicts"] = ["invented"]
        with self.assertRaises(ContractError):
            PersonaEvaluator(Mock(return_value=bad)).evaluate(scenario)
        bad = response()
        bad["evaluations"][0].update(positive_factors=["wishlist_match"], negative_factors=["wishlist_match"])
        with self.assertRaises(ContractError):
            PersonaEvaluator(Mock(return_value=bad)).evaluate(scenario)

    def test_pilot_20_calls_160_outputs(self):
        transport = Mock(side_effect=lambda *_: response())
        transport.usage = []
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"pilot"
            rows = run_pilot(transport, source=SOURCE, output_dir=out, model="mock")
            self.assertEqual(transport.call_count,20)
            self.assertEqual(len(rows),160)
            self.assertEqual(list(read_jsonl(out/"synthetic_labels.jsonl")), rows)
            meta = json.loads((out/"run.json").read_text())
            report = json.loads((out/"pilot_report.json").read_text())
            self.assertEqual(meta["status"], "completed")
            self.assertEqual(report["disagreement_scenarios"], 20)

    def test_failure_preserves_only_completed_group(self):
        transport = Mock(side_effect=[response(), RuntimeError("transport failure")])
        transport.usage = []
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"pilot"
            with self.assertRaises(RuntimeError):
                run_pilot(transport, source=SOURCE, output_dir=out, model="mock", limit=2)
            self.assertEqual(len(list(read_jsonl(out/"synthetic_labels.jsonl"))),8)
            meta = json.loads((out/"run.json").read_text())
            self.assertEqual(meta["status"], "failed")
            self.assertEqual(meta["completed_scenarios"],1)

    def test_bad_limit_no_calls(self):
        transport = Mock()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_pilot(transport, source=SOURCE, output_dir=Path(tmp)/"pilot", model="mock", limit=21)
        transport.assert_not_called()
