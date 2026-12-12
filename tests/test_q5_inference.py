import importlib.util
import tempfile
from pathlib import Path
import unittest
import copy

HAS_ML=all(importlib.util.find_spec(x) is not None for x in ("numpy","sklearn","catboost","joblib"))
ROOT=Path(__file__).resolve().parent.parent


@unittest.skipUnless(HAS_ML,"install ml/requirements.txt")
class InferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import joblib
        import numpy as np
        import sklearn
        from ml.features import FeatureExtractor,VERSION,PERSONAS
        from ml.models import feature_names,matrix,fit,CLASSES,MODEL_VERSION
        from ml.train import catalog_fingerprint
        from contracts.validation import read_jsonl
        from ml.inference import Analyzer
        cls.temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        ex=FeatureExtractor()
        scenarios=list(read_jsonl(ROOT/"scenarios/sample_scenarios.jsonl"))
        xs=[];ys=[]
        for i,s in enumerate(scenarios):
            f,_=ex.prepare(s,scenario=True)
            for p in PERSONAS:
                xs.append({"persona_id":p,**f})
                ys.append(CLASSES[(i+int(p[1:]))%3])
        names=feature_names(xs[0])
        model=fit("logistic",matrix(xs,names),np.array(ys),42)
        artifact={"model":model,"model_name":"logistic","columns":names,
                  "feature_version":VERSION,"model_version":MODEL_VERSION,
                  "classes":list(CLASSES),"trained_classes":list(model.classes_),
                  "sklearn_version":sklearn.__version__,
                  "provenance":{"mode":"fixture","catalog_fingerprint":catalog_fingerprint(ex.validator.items)}}
        cls.path=Path(cls.temp.name)/"fixture.joblib"
        joblib.dump(artifact,cls.path)
        cls.analyzer=Analyzer(cls.path,allow_pilot=True)
        cls.request={k:copy.deepcopy(v) for k,v in scenarios[0].items()
                     if k not in ("scenario_id","group_id","tags","is_synthetic")}
        cls.request["trade_id"]="fixture"

    def test_inference_valid_and_stateless(self):
        a=self.analyzer.analyze(self.request)
        self.assertEqual(len(a["agent_results"]),8)
        self.assertEqual(a,self.analyzer.analyze(self.request))
        for row in a["agent_results"]:
            self.assertAlmostEqual(sum(row["probabilities"].values()),1)

    def test_fixture_not_loaded_as_full(self):
        from ml.inference import Analyzer
        with self.assertRaises(ValueError):
            Analyzer(self.path)

    def test_bayesian_direction_and_deduplication(self):
        from ml.personalization import PreferenceState
        from ml.features import PERSONAS
        rows={p:{"accept":0.8 if p=="P1" else 0.2,
                 "reject":0.2 if p=="P1" else 0.8,"abstain":0.0} for p in PERSONAS}
        state=PreferenceState("one","user",True)
        params=dict(scope_id="one",actor="user",is_simulated=True,trade_id="t",
                    decision="accept",rows=rows)
        self.assertTrue(state.observe(**params))
        self.assertGreater(state.weights[0],1/8)
        self.assertAlmostEqual(sum(state.weights),1)
        previous=state.weights
        self.assertFalse(state.observe(**params))
        self.assertEqual(state.weights,previous)
        with self.assertRaises(ValueError):
            state.observe(**{**params,"scope_id":"other"})
        with self.assertRaises(ValueError):
            state.observe(**{**params,"is_simulated":False})

    def test_reverse_user_direction_and_history(self):
        from ml.inference import reverse_for_user
        other=reverse_for_user(self.request)
        self.assertEqual(other["engine_request"]["proposal"]["give"],
                         self.request["engine_request"]["proposal"]["receive"])
        self.assertEqual(other["engine_request"]["counterparty"],self.request["engine_request"]["user"])
        self.assertIsNone(other["counterparty_rules_text"])
        self.assertIsNone(other["counterparty_history"])
        self.analyzer.extractor.validator.validate("trade_request",other)

    def test_explicit_actor_view_not_global(self):
        from ml.personalization import PreferenceState
        state=PreferenceState("demo","user",True)
        before=self.analyzer.analyze(self.request)
        self.assertFalse(self.analyzer.observe_event({"trade_result":{"result":"rejected"}},state,scope_id="demo"))
        self.assertTrue(self.analyzer.observe(self.request,state,scope_id="demo",actor="user",
                                              is_simulated=True,decision="accept"))
        self.assertFalse(self.analyzer.observe(self.request,state,scope_id="demo",actor="user",
                                               is_simulated=True,decision="accept"))
        out=self.analyzer.analyze_personalized(self.request,state,scope_id="demo")
        self.assertEqual(out["actor"],"user")
        self.assertEqual(out["personalization"]["observations"],1)
        self.assertEqual(before,self.analyzer.analyze(self.request))

    def test_required_rule_override(self):
        s=copy.deepcopy(self.request)
        item=s["engine_request"]["proposal"]["give"][0]["item_id"]
        s["engine_request"]["counterparty"]["rules"]=[{"id":"r","kind":"forbid_received_item","strength":"required","value":item}]
        result=self.analyzer.analyze(s)
        self.assertEqual(result["suitability_score"],0)
        self.assertTrue(result["rule_conflicts"])
