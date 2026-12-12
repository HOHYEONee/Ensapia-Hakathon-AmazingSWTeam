"""Deterministic fixture tests, not a real teacher-accuracy experiment."""
import unittest
import importlib.util

HAS_ML = all(importlib.util.find_spec(m) is not None for m in ("numpy","sklearn","catboost","joblib"))


@unittest.skipUnless(HAS_ML, "install ml/requirements.txt for Q5 model tests")
class TrainingTests(unittest.TestCase):
    def test_models_split_and_ablation(self):
        from ml.train import train_rows
        from ml.features import PERSONAS
        from ml.models import matrix, probabilities
        rows = []
        for g in range(25):
            for s in range(2 if g%5==0 else 1):
                for p in PERSONAS:
                    y = "abstain" if g in (3,8,13,18,23) and p=="P8" else (
                        "accept" if (g%4 + int(p[1:])%3)>2 else "reject")
                    rows.append({"group_id":str(g),"scenario_id":f"{g}-{s}","y":y,
                                 "x":{"persona_id":p,"v":g%4,"missing":None if g%2 else g%3}})
        artifact,report=train_rows(rows,quick=True)
        # 2026-12-13: "logistic_interaction" joined the candidates (model 2.0.0). Automatic selection is unchanged.
        self.assertEqual(set(report["cv"]),{"logistic","logistic_interaction","random_forest","catboost"})
        self.assertEqual(report["selection"]["policy"],"automatic")
        split=report["split"]
        dev,test=set(split["dev_groups"]),set(split["test_groups"])
        self.assertFalse(dev&test)
        for fold in split["cv_groups"]:
            a,b=set(fold["train"]),set(fold["validation"])
            self.assertFalse(a&b or (a|b)&test)
            self.assertEqual(a|b,dev)
        self.assertEqual(sum(report["holdout"]["support"].values()),split["test_rows"])
        self.assertEqual(report["persona_ablation"]["without_persona_holdout"]["support"],
                         report["holdout"]["support"])
        p=probabilities(artifact["model"],matrix([rows[0]["x"]],artifact["columns"]))
        self.assertAlmostEqual(float(p.sum()),1)
        self.assertEqual(p.shape,(1,3))

    def test_missing_class_alignment(self):
        from ml.models import fit, probabilities
        import numpy as np
        x=np.array([[0.0],[1.0],[2.0],[3.0]])
        model=fit("logistic",x,np.array(["accept","reject","accept","reject"]),42)
        p=probabilities(model,x)
        self.assertTrue((p[:,2]==0).all())
        self.assertTrue(np.allclose(p.sum(axis=1),1))

    def test_rare_class_is_retained_in_dev(self):
        import numpy as np
        from ml.train import group_split
        y=np.array(["accept","reject"]*12+["abstain"])
        groups=np.array([str(i//2) for i in range(24)]+["rare"])
        a,b=group_split(y,groups)
        self.assertIn("abstain",y[a])
        self.assertFalse(set(groups[a])&set(groups[b]))

    def test_pinned_model_is_recorded_and_used(self):
        from ml.train import train_rows
        from ml.features import PERSONAS
        rows = []
        for g in range(25):
            for p in PERSONAS:
                y = "abstain" if g in (3,8,13,18,23) and p=="P8" else (
                    "accept" if (g%4 + int(p[1:])%3)>2 else "reject")
                rows.append({"group_id":str(g),"scenario_id":str(g),"y":y,"x":{"persona_id":p,"v":g%4,"w":g%3}})
        artifact,report=train_rows(rows,quick=True,model_name="logistic_interaction")
        self.assertEqual(artifact["model_name"],"logistic_interaction")
        self.assertEqual(report["selected_model"],"logistic_interaction")
        self.assertEqual(report["selection"]["policy"],"pinned")
        self.assertIn("not a new independent validation",report["selection"]["note"])
        self.assertEqual(report["persona_ablation"]["model"],"logistic_interaction")
        with self.assertRaises(ValueError):
            train_rows(rows,quick=True,model_name="nope")
        with self.assertRaises(ValueError):
            train_rows(rows,quick=True,feature_mode="correlation")
