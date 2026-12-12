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

                # Explicit own preference, separate from trade result and counterparty output.
                preset = next(p for p in presets if p["id"]=="similar")
                req = preset["trade_request"]
                v = client.post("/api/analyze",json=req).json()
                p = v["personalization"]
                self.assertTrue(p["is_simulated"])
                self.assertTrue(p["eligible"])
                self.assertEqual(p["observations"],0)
                self.assertAlmostEqual(sum(p["weights"].values()),1)
                action={"token":p["token"],"decision":"accept"}
                updated=client.post("/api/preferences",json=action).json()
                self.assertTrue(updated["updated"])
                self.assertEqual(updated["observations"],1)
                duplicate=client.post("/api/preferences",json=action).json()
                self.assertFalse(duplicate["updated"])
                self.assertEqual(duplicate["observations"],1)
                # New trade ID cannot bypass deduplication of the same proposal.
                req["trade_id"]+="2"
                latest=client.post("/api/analyze",json=req).json()["personalization"]
                self.assertEqual(client.post("/api/preferences",json=action).status_code,422)
                repeated=client.post("/api/preferences",json={"token":latest["token"],"decision":"reject"}).json()
                self.assertFalse(repeated["updated"])
                # No access across browser sessions.
                with TestClient(client.app) as other:
                    self.assertEqual(other.post("/api/preferences",json=action).status_code,422)
                    self.assertEqual(other.post("/api/analyze",json=req).json()["personalization"]["observations"],0)
                # Real reported and synthetic histories remain separate.
                req["engine_request"]["profile_origin"]="user_reported"
                real=client.post("/api/analyze",json=req).json()["personalization"]
                self.assertFalse(real["is_simulated"])
                self.assertEqual(real["observations"],0)
                req["engine_request"]["profile_origin"]="synthetic"
                demo=client.post("/api/analyze",json=req).json()["personalization"]
                self.assertEqual(demo["observations"],1)
                reset=client.post("/api/preferences",json={"token":demo["token"],"decision":"reset"}).json()
                self.assertEqual(reset["observations"],0)
                blocked=next(p for p in presets if p["id"]=="official")["trade_request"]
                p=client.post("/api/analyze",json=blocked).json()["personalization"]
                self.assertFalse(p["eligible"])
                self.assertFalse(client.post("/api/preferences",json={"token":p["token"],"decision":"accept"}).json()["updated"])
