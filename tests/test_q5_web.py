"""Q5/Q6 integration using a trained TEST fixture, never a real teacher model."""
import importlib.util
import unittest
import tempfile
from pathlib import Path

HAS_WEB=all(importlib.util.find_spec(x) is not None for x in
            ("backend","fastapi","httpx","numpy","sklearn","catboost","joblib"))
ROOT=Path(__file__).resolve().parent.parent


@unittest.skipUnless(HAS_WEB,"requires merged Q6 backend and ML + web dependencies")
class WebIntegrationTests(unittest.TestCase):
    def test_trained_fixture_through_all_web_presets(self):
        import numpy as np
        import sklearn
        import joblib
        from contracts.validation import read_jsonl
        from ml.features import FeatureExtractor,PERSONAS,VERSION
        from ml.models import feature_names,matrix,fit,MODEL_VERSION,CLASSES
        from ml.train import catalog_fingerprint
        from ml.inference import Analyzer
        from backend.analyzers import ModelAnalyzer
        from backend.app import create_app
        from fastapi.testclient import TestClient

        ex=FeatureExtractor()
        xs=[];ys=[]
        for i,s in enumerate(read_jsonl(ROOT/"scenarios/sample_scenarios.jsonl")):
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
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"test-only.joblib"
            joblib.dump(artifact,path)
            analyzer=Analyzer(path,allow_pilot=True)
            with TestClient(create_app(analyzer=ModelAnalyzer("test fixture",analyzer.analyze))) as client:
                self.assertEqual(client.get("/api/health").json()["mode"],"model")
                self.assertEqual(client.get("/").status_code,200)
                presets=client.get("/api/presets").json()["presets"]
                self.assertGreaterEqual(len(presets),5)
                for preset in presets:
                    with self.subTest(preset=preset["id"]):
                        request=preset["trade_request"]
                        response=client.post("/api/analyze",json=request)
                        self.assertEqual(response.status_code,200,response.text)
                        view=response.json()
                        analysis=view["analysis"]
                        ex.validator.validate("trade_analysis",analysis)
                        self.assertEqual(len(analysis["agent_results"]),8)
                        self.assertTrue(view["perspectives"]["has_model_results"])
                        self.assertIn("state",view["character"])
                        if preset["id"] in ("official","rule_conflict"):
                            self.assertEqual(analysis["suitability_score"],0)
                            self.assertTrue(analysis["rule_conflicts"])
                        result={"trade_id":request["trade_id"],
                                "previous_suitability_score":analysis["suitability_score"],
                                "result":"pending","is_simulated":True}
                        receipt=client.post("/api/results",json={"trade_result":result,
                            "trade_analysis":analysis,"trade_request":request})
                        self.assertEqual(receipt.status_code,200,receipt.text)
                        self.assertEqual(receipt.json()["character"]["state"],"result")
