import json
import tempfile
import unittest
from pathlib import Path

from agents import PersonaEvaluator
from agents.run_full import run_full, MODEL, EFFORT, digest
from contracts import read_jsonl

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT/"scenarios/scenarios.jsonl"
SAMPLE = ROOT/"scenarios/sample_scenarios.jsonl"
USAGE = {"requested_model":MODEL,"reported_models":[MODEL],"effort":EFFORT}


def response():
    return {"evaluations":[{"persona_id":f"P{i}","decision":"accept",
            "reason":"Mock only","positive_factors":[],"negative_factors":[],
            "rule_conflicts":[],"missing_information":[]} for i in range(1,9)]}


class Fake:
    def __init__(self, fail_at=None):
        self.usage = []
        self.calls = 0
        self.fail_at = fail_at

    def __call__(self, *_):
        self.calls += 1
        if self.calls == self.fail_at:
            raise RuntimeError("mock rate limit")
        self.usage.append(dict(USAGE))
        return response()


class FullTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.pilot, self.out = root/"pilot", root/"full"
        self.pilot.mkdir()
        fake = Fake()
        evaluator = PersonaEvaluator(fake)
        scenarios = list(read_jsonl(SAMPLE))
        rows = [r for s in scenarios for r in evaluator.evaluate(s)]
        (self.pilot/"synthetic_labels.jsonl").write_text(
            "".join(json.dumps(r)+"\n" for r in rows),encoding="utf-8")
        self.meta = {"model":MODEL,"effort":EFFORT,"transport":"claude_code_cli",
                     "source_sha256":digest(SAMPLE),"versions":evaluator.versions,
                     "scenario_ids":[s["scenario_id"] for s in scenarios],
                     "status":"completed","completed_scenarios":20,"labels":160,
                     "usage":fake.usage}
        self.save_meta()

    def save_meta(self):
        (self.pilot/"run.json").write_text(json.dumps(self.meta),encoding="utf-8")

    def run_it(self, fake, **kwargs):
        return run_full(fake,source=SOURCE,sample=SAMPLE,pilot_dir=self.pilot,
                        output_dir=self.out,**kwargs)

    def test_full_and_resume_exactly_280_calls(self):
        first = Fake()
        self.assertEqual(len(self.run_it(first,max_new=2)),176)
        self.assertEqual(first.calls,2)
        second = Fake()
        rows = self.run_it(second)
        self.assertEqual(second.calls,278)
        self.assertEqual(len(rows),2400)
        self.assertEqual(len({(r["scenario_id"],r["persona_id"]) for r in rows}),2400)
        self.assertEqual(rows[:160],list(read_jsonl(self.pilot/"synthetic_labels.jsonl")))
        self.assertEqual(json.loads((self.out/"run.json").read_text())["status"],"completed")
        third = Fake()
        self.assertEqual(len(self.run_it(third)),2400)
        self.assertEqual(third.calls,0)

    def test_failure_keeps_group_and_resumes(self):
        with self.assertRaises(RuntimeError):
            self.run_it(Fake(fail_at=2),max_new=3)
        self.assertEqual(len(list(read_jsonl(self.out/"synthetic_labels.jsonl"))),168)
        new = Fake()
        self.assertEqual(len(self.run_it(new,max_new=1)),176)
        self.assertEqual(new.calls,1)

    def test_changed_pilot_rejected_before_call(self):
        self.meta["versions"]["prompt_sha256"] = "wrong"
        self.save_meta()
        fake = Fake()
        with self.assertRaises(ValueError):
            self.run_it(fake,max_new=1)
        self.assertEqual(fake.calls,0)

    def test_lock_refuses_parallel_writer(self):
        self.out.mkdir()
        (self.out/".running").write_text("123")
        fake = Fake()
        with self.assertRaises(RuntimeError):
            self.run_it(fake,max_new=1)
        self.assertEqual(fake.calls,0)

    def test_resume_rejects_corrupted_checkpoint(self):
        self.run_it(Fake(),max_new=1)
        p = self.out/"checkpoint.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        data["records"][-1]["labels"].pop()
        p.write_text(json.dumps(data),encoding="utf-8")
        fake = Fake()
        with self.assertRaises(ValueError):
            self.run_it(fake,max_new=1)
        self.assertEqual(fake.calls,0)
