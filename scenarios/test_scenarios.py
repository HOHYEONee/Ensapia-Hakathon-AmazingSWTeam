"""Checks for the scenario files and generator. Run from the repository root:

    python3 -m unittest discover -s scenarios -p "test_*.py" -v
"""

import json
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import scenario_generator as gen  # noqa: E402

LABEL_WORDS = ("accept", "reject", "hold", "persona", "label", "answer", "수락", "거절", "보류")


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


class CommittedFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.normal = read_jsonl(HERE / "scenarios.jsonl")
        cls.edges = read_jsonl(HERE / "edge_scenarios.jsonl")
        cls.sample = read_jsonl(HERE / "sample_scenarios.jsonl")
        prov = cls.normal[0]["provenance"]
        cls.items = gen.Items(gen.ROOT / prov["item_dataset"], gen.timestamp(prov["evaluated_at"]))
        cls.schema = json.loads((HERE / "scenario_schema.json").read_text(encoding="utf-8"))

    def test_schema_references_and_official_conditions(self):
        self.assertEqual(gen.check(self.sample, self.items, self.schema), [])
        self.assertEqual(gen.check(self.normal + self.edges, self.items, self.schema), [])

    def test_pilot_is_prefix(self):
        self.assertEqual(self.sample, self.normal[:gen.PILOT])

    def test_schema_file_matches_generator(self):
        self.assertEqual(self.schema, gen.scenario_schema())

    def test_evaluation_date_matches_wish_observation(self):
        self.assertTrue(all(r["request"]["evaluated_at"] == "2026-11-08T12:00:00+09:00" for r in self.normal + self.edges))
        self.assertEqual({i["wish_observed_on"] for i in self.items.catalog.values()}, {"2026-11-08"})

    def test_every_item_used(self):
        used = {x["item_id"] for r in self.normal
                for x in r["request"]["proposal"]["give"] + r["request"]["proposal"]["receive"]}
        self.assertEqual(used, set(self.items.ids))

    def test_no_labels_or_personas(self):
        for r in self.normal + self.edges:
            self.assertIsNone(r["history"])
            text = json.dumps(r["tags"], ensure_ascii=False)
            for word in LABEL_WORDS:
                self.assertNotIn(word, text)

    def test_normal_and_edge_tracks_are_separate(self):
        self.assertEqual({r["track"] for r in self.normal}, {"valid"})
        self.assertEqual(Counter(r["track"] for r in self.edges), Counter(official_violation=30, official_unknown=30))
        self.assertEqual({r["track_detail"] for r in self.edges}, set(gen.VIOLATIONS) | set(gen.UNKNOWNS))

    def test_reversed_pairs(self):
        by_id = {r["scenario_id"]: r for r in self.normal}
        pairs = [r for r in self.normal if r["orientation"] == "reversed"]
        self.assertEqual(len(pairs), len(self.normal) // gen.REVERSE_EVERY)
        for r in pairs:
            base = by_id[r["pair_of"]]
            self.assertEqual(base["group_id"], r["group_id"])
            self.assertEqual(base["request"]["proposal"]["give"], r["request"]["proposal"]["receive"])
            self.assertEqual(base["request"]["proposal"]["receive"], r["request"]["proposal"]["give"])
        bases = [r for r in self.normal if r["orientation"] == "base"]
        self.assertEqual(len({r["group_id"] for r in bases}), len(bases))  # no other duplicate combination

    def test_balance_of_primary_dimensions(self):
        n = len(self.normal)
        for dim, values in (("shape", gen.SHAPES), ("wishlist_state", gen.WISHLIST_STATES),
                            ("rule_status", gen.RULE_STATES), ("wish_relation", gen.WISH_RELATIONS)):
            counts = Counter(r["tags"][dim] for r in self.normal)
            for v in values:
                self.assertLess(abs(counts[v] - n / len(values)), 0.1 * n / len(values) + 2, (dim, v, counts))

    def test_local_rules(self):
        for r in self.normal:
            rules = r["request"]["counterparty"]["rules"]
            self.assertLessEqual(len(rules or []), 2)
            self.assertIsInstance(r["request"]["user"]["wishlist"], list)
        phrases = {x["profile_text"] for r in self.normal
                   for x in (r["request"]["counterparty"]["rules"] or []) if x["kind"] == "unparsed"}
        self.assertGreaterEqual(len(phrases), 5)


class Reproducibility(unittest.TestCase):
    def test_same_seed_same_bytes_and_prefix_stability(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            gen.main(["--count", "100", "--out", str(out)])
            committed = (HERE / "scenarios.jsonl").read_text(encoding="utf-8").splitlines(keepends=True)
            self.assertEqual((out / "scenarios.jsonl").read_text(encoding="utf-8"), "".join(committed[:100]))
            self.assertEqual((out / "edge_scenarios.jsonl").read_bytes(), (HERE / "edge_scenarios.jsonl").read_bytes())
            self.assertEqual((out / "sample_scenarios.jsonl").read_bytes(), (HERE / "sample_scenarios.jsonl").read_bytes())

    def test_other_seed_differs(self):
        with tempfile.TemporaryDirectory() as tmp:
            gen.main(["--count", "20", "--seed", "1", "--out", tmp])
            self.assertNotEqual(Path(tmp, "sample_scenarios.jsonl").read_bytes(),
                                (HERE / "sample_scenarios.jsonl").read_bytes())


if __name__ == "__main__":
    unittest.main()
