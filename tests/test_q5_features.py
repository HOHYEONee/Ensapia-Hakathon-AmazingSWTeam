import copy
from pathlib import Path
import tempfile
import json
import unittest

from contracts import ContractError
from contracts.validation import read_json, read_jsonl
from ml.features import FeatureExtractor
from ml.data import load_rows

ROOT = Path(__file__).resolve().parent.parent


class TestQ5(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ex = FeatureExtractor()
        cls.scenarios = list(read_jsonl(ROOT / "scenarios/scenarios.jsonl"))

    def test_all_normal_and_edge_same_keys(self):
        rows = self.scenarios + list(read_jsonl(ROOT / "scenarios/edge_scenarios.jsonl"))
        first = self.ex.extract(rows[0], "P1", scenario=True)
        for s in rows:
            f = self.ex.extract(s, "P2", scenario=True)
            self.assertEqual(set(first), set(f))
            self.assertTrue(all(v is None or isinstance(v, (int, float)) for k,v in f.items() if k != "persona_id"))
            self.assertEqual(f["receives_quantity"], sum(x["quantity"] for x in s["engine_request"]["proposal"]["give"]))
            self.assertEqual(f["gives_quantity"], sum(x["quantity"] for x in s["engine_request"]["proposal"]["receive"]))

    def test_train_serve_parity(self):
        s = self.scenarios[0]
        request = {k: copy.deepcopy(v) for k,v in s.items() if k not in ("scenario_id","group_id","tags","is_synthetic")}
        request["trade_id"] = "test"
        self.assertEqual(self.ex.extract(s,"P1",scenario=True), self.ex.extract(request,"P1"))

    def test_unknown_vs_empty(self):
        s = copy.deepcopy(self.scenarios[0])
        p = s["engine_request"]["counterparty"]
        p["wishlist"] = None
        p["rules"] = None
        a = self.ex.extract(s,"P1",scenario=True)
        p["wishlist"] = []
        p["rules"] = []
        b = self.ex.extract(s,"P1",scenario=True)
        self.assertIsNone(a["receives_wishlist_fraction"])
        self.assertEqual(b["receives_wishlist_fraction"],0)
        self.assertIsNone(a["rules_required_fail"])
        self.assertEqual(b["rules_required_fail"],0)

    def test_persona_only_and_no_metadata(self):
        s = self.scenarios[0]
        a = self.ex.extract(s,"P1",scenario=True)
        b = self.ex.extract(s,"P8",scenario=True)
        self.assertNotEqual(a.pop("persona_id"),b.pop("persona_id"))
        self.assertEqual(a,b)
        self.assertFalse(set(a) & {"scenario_id","group_id","tags","reason","decision","rule_conflicts","is_synthetic","profile_origin"})

    def test_required_rule_independent_of_teacher(self):
        s = copy.deepcopy(self.scenarios[0])
        p = s["engine_request"]["counterparty"]
        item_id = s["engine_request"]["proposal"]["give"][0]["item_id"]
        p["rules"] = [{"id":"test","kind":"forbid_received_item","strength":"required","value":item_id}]
        f, conflicts = self.ex.prepare(s,scenario=True)
        self.assertEqual(conflicts,("test",))
        self.assertEqual(f["rules_required_fail"],1)

    def test_join_requires_complete_personas(self):
        s = self.scenarios[0]
        with tempfile.TemporaryDirectory() as d:
            sp, lp = Path(d)/"scenarios.jsonl", Path(d)/"labels.jsonl"
            sp.write_text(json.dumps(s),encoding="utf-8")
            prototype = read_json(ROOT/"mocks/synthetic_label.json")
            labels = [{**prototype,"scenario_id":s["scenario_id"],"persona_id":f"P{i}"} for i in range(1,9)]
            lp.write_text("\n".join(map(json.dumps,labels)),encoding="utf-8")
            rows = load_rows(sp,lp,extractor=self.ex)
            self.assertEqual(len(rows),8)
            self.assertEqual({r["group_id"] for r in rows},{s["group_id"]})
            lp.write_text("\n".join(map(json.dumps,labels[:-1])),encoding="utf-8")
            with self.assertRaises(ContractError):
                load_rows(sp,lp,extractor=self.ex)
