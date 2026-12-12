import unittest
import importlib.util
HAS_ML=all(importlib.util.find_spec(x) is not None for x in ("numpy","sklearn","catboost","joblib"))
@unittest.skipUnless(HAS_ML,"ML dependencies")
class SelectionTests(unittest.TestCase):
    def test_selectors_preserve_persona_and_remove_redundancy(self):
        import numpy as np
        from ml.selection import ColumnSelector
        x=np.column_stack([np.arange(100),np.arange(100)*2,np.zeros(100),np.arange(100)%2])
        y=np.where(x[:,0]>50,"accept","reject")
        a=ColumnSelector("low_variance",persona_count=1).fit(x,y)
        b=ColumnSelector("correlation",persona_count=1).fit(x,y)
        self.assertEqual(a.indices_.tolist(),[0,1,3])
        self.assertEqual(b.indices_.tolist(),[0,3])
        self.assertEqual(b.transform(x[:1]).shape,(1,2))
        c=ColumnSelector("importance",persona_count=1,top_numeric=1).fit(x,y)
        self.assertEqual(len(c.indices_),2)
        self.assertIn(3,c.indices_)
    def test_selected_pipeline_probability_alignment(self):
        import numpy as np
        from ml.models import fit,probabilities
        x=np.column_stack([np.arange(30),np.arange(30)*2,np.zeros(30),np.arange(30)%2])
        y=np.where(x[:,0]>15,"accept","reject")
        for name in ("logistic","random_forest","catboost"):
            for mode in ("low_variance","correlation","importance"):
                m=fit(name,x,y,42,quick=True,selection=mode,persona_count=1)
                p=probabilities(m,x)
                self.assertTrue(np.allclose(p.sum(axis=1),1))
