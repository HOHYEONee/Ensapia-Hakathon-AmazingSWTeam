"""Persona x feature interaction model and the decision-conditional feedback likelihood."""
from pathlib import Path
import importlib.util
import unittest

ROOT = Path(__file__).resolve().parent.parent
HAS_ML = all(importlib.util.find_spec(m) is not None for m in ("numpy", "sklearn", "joblib"))


def toy(n=240, seed=0):
    """Two personas that read the same feature in opposite directions."""
    import numpy as np
    rng = np.random.default_rng(seed)
    v = rng.normal(size=n)
    persona = np.arange(n) % 2
    x = np.column_stack([v, rng.normal(size=n), persona == 0, persona == 1]).astype(float)
    y = np.where((v > 0) == (persona == 0), "accept", "reject")
    return x, y


@unittest.skipUnless(HAS_ML, "install ml/requirements-runtime.txt")
class InteractionModelTests(unittest.TestCase):
    def test_transform_layout(self):
        import numpy as np
        from sklearn.impute import SimpleImputer
        from sklearn.preprocessing import StandardScaler
        from ml.models import PersonaInteraction
        x, _ = toy()
        x[::7, 1] = np.nan                      # one indicator column appears
        t = PersonaInteraction(persona_count=2).fit(x)
        out = t.transform(x)
        base = StandardScaler().fit_transform(SimpleImputer(strategy="median", add_indicator=True,
                                                            keep_empty_features=True).fit_transform(x))
        self.assertEqual(base.shape[1], 5)       # 2 numeric + 2 persona + 1 missing indicator
        self.assertEqual(out.shape, (len(x), 5 + 3*2))
        self.assertTrue(np.allclose(out[:, :5], base))
        numeric = np.delete(base, [2, 3], axis=1)
        for j in range(2):
            block = out[:, 5 + 3*j: 5 + 3*(j + 1)]
            mine = x[:, 2 + j] == 1
            self.assertTrue(np.allclose(block[mine], numeric[mine]))
            self.assertTrue((block[~mine] == 0).all())

    def test_persona_block_must_be_one_hot(self):
        import numpy as np
        from ml.models import PersonaInteraction
        x, _ = toy()
        with self.assertRaises(ValueError):
            PersonaInteraction(persona_count=2).fit(np.column_stack([x[:, :2], x[:, 2], x[:, 2]]))
        t = PersonaInteraction(persona_count=2).fit(x)
        with self.assertRaises(ValueError):
            t.transform(np.column_stack([x[:, :2], np.ones(len(x)), np.ones(len(x))]))
        with self.assertRaises(ValueError):
            PersonaInteraction(persona_count=1).fit(x)

    def test_learns_persona_specific_slopes_that_an_additive_model_cannot(self):
        import numpy as np
        from ml.models import fit, probabilities, CLASSES
        x, y = toy()
        test_x, test_y = toy(seed=1)
        score = {}
        for name in ("logistic", "logistic_interaction"):
            model = fit(name, x, y, 42, persona_count=2)
            p = probabilities(model, test_x)
            self.assertTrue(np.allclose(p.sum(axis=1), 1))
            score[name] = float((np.array(CLASSES)[p.argmax(axis=1)] == test_y).mean())
        self.assertLess(score["logistic"], 0.65)
        self.assertGreater(score["logistic_interaction"], 0.9)

    def test_selected_pipeline_and_no_persona_fallback(self):
        import numpy as np
        from ml.models import fit, probabilities
        x, y = toy()
        for mode in ("low_variance", "correlation", "importance"):
            p = probabilities(fit("logistic_interaction", x, y, 42, selection=mode, persona_count=2), x)
            self.assertTrue(np.allclose(p.sum(axis=1), 1))
        p = probabilities(fit("logistic_interaction", x[:, :2], y, 42, persona_count=0), x[:, :2])
        self.assertEqual(p.shape, (len(x), 3))


@unittest.skipUnless(HAS_ML, "install ml/requirements-runtime.txt")
class LikelihoodTests(unittest.TestCase):
    def rows(self, special):
        from ml.features import PERSONAS
        rows = {p: {"accept": 0.5, "reject": 0.5, "abstain": 0.0} for p in PERSONAS}
        rows["P4"] = special
        return rows

    def test_conditional_likelihood(self):
        from ml.personalization import decision_likelihood
        row = {"accept": 0.3, "reject": 0.3, "abstain": 0.4}
        self.assertAlmostEqual(decision_likelihood(row, "accept"), 0.5)
        self.assertAlmostEqual(decision_likelihood(row, "accept", condition_on_decision=False), 0.3)
        self.assertAlmostEqual(decision_likelihood({"accept": 0, "reject": 0, "abstain": 1}, "reject"), 0.5)

    def test_abstain_mass_alone_does_not_move_weights(self):
        """A persona that splits accept/reject evenly must not lose weight just for abstaining more."""
        from ml.personalization import bayesian_update, uniform
        rows = self.rows({"accept": 0.3, "reject": 0.3, "abstain": 0.4})
        for decision in ("accept", "reject"):
            new = bayesian_update(uniform(), rows, decision)
            self.assertTrue(all(abs(w - 1/8) < 1e-12 for w in new))
            old = bayesian_update(uniform(), rows, decision, condition_on_decision=False)
            self.assertLess(old[3], 1/8)         # the previous formula penalised P4 either way

    def test_direction_is_kept(self):
        from ml.personalization import bayesian_update, uniform
        rows = self.rows({"accept": 0.6, "reject": 0.2, "abstain": 0.2})
        self.assertGreater(bayesian_update(uniform(), rows, "accept")[3], 1/8)
        self.assertLess(bayesian_update(uniform(), rows, "reject")[3], 1/8)


@unittest.skipUnless(HAS_ML and (ROOT/"models/model_v2_interaction.joblib").exists()
                     and (ROOT/"models/model.joblib").exists(), "bundled models missing")
class BundledModelTests(unittest.TestCase):
    """Properties of the two frozen artifacts on the demo presets (not an accuracy claim)."""

    @classmethod
    def setUpClass(cls):
        from ml.inference import Analyzer
        from backend.presets import preset_list
        cls.v1 = Analyzer(ROOT/"models/model.joblib")
        cls.v2 = Analyzer(ROOT/"models/model_v2_interaction.joblib")
        cls.requests = [p["trade_request"] for p in preset_list()]

    def gaps(self, analyzer):
        """Per preset: each persona's accept-vs-reject log-odds minus P1's."""
        import math
        out = []
        for request in self.requests:
            _, _, rows = analyzer._predict(request)
            z = {p: math.log(r["accept"]/r["reject"]) for p, r in rows.items()}
            out.append([z[p] - z["P1"] for p in sorted(z)])
        return out

    def test_versions(self):
        self.assertEqual((self.v1.model_name, self.v1.model_version), ("logistic", "1.0.0"))
        self.assertEqual((self.v2.model_name, self.v2.model_version), ("logistic_interaction", "2.0.0"))

    def test_v1_persona_effect_is_a_constant_offset_and_v2_is_not(self):
        import numpy as np
        v1, v2 = np.array(self.gaps(self.v1)), np.array(self.gaps(self.v2))
        self.assertLess(float(np.ptp(v1, axis=0).max()), 1e-6)     # same gap on every trade
        self.assertGreater(float(np.ptp(v2, axis=0).max()), 0.5)   # the gap depends on the trade

    def test_v2_most_lenient_persona_depends_on_the_trade(self):
        tops = set()
        for request in self.requests:
            _, _, rows = self.v2._predict(request)
            tops.add(max(rows, key=lambda p: rows[p]["accept"]))
        self.assertGreater(len(tops), 1)

    def test_outputs_stay_within_contract(self):
        for request in self.requests:
            result = self.v2.analyze(request)
            self.assertEqual(len(result["agent_results"]), 8)
            for row in result["agent_results"]:
                self.assertAlmostEqual(sum(row["probabilities"].values()), 1, places=6)
