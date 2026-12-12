"""Integration of the actual Q1 data, standalone generation and Q2 interface."""
import json
import hashlib
from collections import Counter
from pathlib import Path
import unittest
from unittest.mock import Mock

from contracts import ContractValidator, ContractError, canonical_group_id, read_jsonl
from agents import PersonaEvaluator
from scenarios import scenario_generator as gen

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "scenarios"


class ScenarioIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.normal = list(read_jsonl(HERE / "scenarios.jsonl"))
        cls.pilot = list(read_jsonl(HERE / "sample_scenarios.jsonl"))
        cls.edges = list(read_jsonl(HERE / "edge_scenarios.jsonl"))
        cls.validator = ContractValidator()
        cls.items = gen.Items(ROOT / "dataset/items.json", gen.timestamp(gen.DEFAULT_EVALUATED_AT))

    def test_contract_and_official_tracks(self):
        self.assertEqual((len(self.normal), len(self.pilot), len(self.edges)), (300, 20, 60))
        self.assertEqual(len(self.validator.validate_scenarios(self.normal + self.edges)), 360)
        self.assertEqual(gen.check(self.normal + self.edges, self.items), [])
        self.assertEqual(Counter(gen.official_status(r["engine_request"]) for r in self.normal), {"valid":300})
        self.assertEqual(Counter(gen.official_status(r["engine_request"]) for r in self.edges),
                         {"official_violation":30, "official_unknown":30})

    def test_pilot_groups_and_coverage(self):
        self.assertEqual(self.pilot, self.normal[:20])
        by_id = {r["scenario_id"]: r for r in self.normal}
        self.assertEqual(len({r["group_id"] for r in self.normal}), 270)
        reverse = [r for r in self.normal if gen.tag_value(r, "orientation") == "reversed"]
        self.assertEqual(len(reverse), 30)
        for r in reverse:
            base = by_id[gen.tag_value(r, "pair_of")]
            self.assertEqual(r["group_id"], base["group_id"])
            p, q = r["engine_request"]["proposal"], base["engine_request"]["proposal"]
            self.assertEqual(p["give"], q["receive"])
            self.assertEqual(p["receive"], q["give"])
        used = {x["item_id"] for r in self.normal for side in ("give", "receive")
                for x in r["engine_request"]["proposal"][side]}
        self.assertEqual(used, set(self.validator.items))
        self.assertEqual(Counter(gen.tag_value(r, "shape") for r in self.normal),
                         {"1:1":76, "1:N":73, "N:1":75, "N:M":76})

    def test_committed_file_hashes(self):
        report = json.loads((HERE / "scenario_report.json").read_text(encoding="utf-8"))
        for name, f in report["files"].items():
            self.assertEqual(hashlib.sha256((HERE / name).read_bytes()).hexdigest(), f["sha256"])
        self.assertEqual(hashlib.sha256((ROOT / "dataset/items.json").read_bytes()).hexdigest(),
                         report["item_dataset_sha256"])

    def test_all_normal_scenarios_reach_q2(self):
        def complete(system, payload):
            ctx = json.loads(payload)
            self.assertNotIn("tags", ctx)
            self.assertNotIn("group_id", ctx)
            self.assertEqual(len(ctx["personas"]), 8)
            return {"evaluations": [
                {"persona_id": f"P{i}", "decision": "abstain", "reason": "Mock integration only",
                 "positive_factors": [], "negative_factors": [], "rule_conflicts": [],
                 "missing_information": []} for i in range(1,9)]}
        transport = Mock(side_effect=complete)
        evaluator = PersonaEvaluator(transport)
        rows = [label for scenario in self.normal for label in evaluator.evaluate(scenario)]
        self.assertEqual(transport.call_count, 300)
        self.assertEqual(len(rows), 2400)
        self.assertEqual(len(self.validator.validate_labels(rows, {r["scenario_id"] for r in self.normal})), 2400)

    def test_edges_excluded_from_q2(self):
        transport = Mock()
        evaluator = PersonaEvaluator(transport)
        for scenario in self.edges:
            with self.assertRaises(ContractError):
                evaluator.evaluate(scenario)
        transport.assert_not_called()

    def test_generator_reproducible_prefix(self):
        small, _, items = gen.generate(count=20, n_violation=0, n_unknown=0)
        large, edges, _ = gen.generate(count=30, n_violation=2, n_unknown=2)
        self.assertEqual(small, large[:20])
        self.assertEqual(gen.check(large + edges, items), [])
        self.assertTrue(all(r["group_id"] == canonical_group_id(r["engine_request"]["proposal"]) for r in large))


if __name__ == "__main__":
    unittest.main()
