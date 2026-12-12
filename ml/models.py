"""Shared numeric encoding, deterministic estimators and aligned class distributions."""
import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .features import PERSONAS
from .selection import ColumnSelector

CLASSES = ("accept", "reject", "abstain")
CANDIDATES = ("logistic", "logistic_interaction", "random_forest", "catboost")
# 2.0.0 adds the persona-interaction estimator. 1.0.0 artifacts (additive persona
# intercepts) stay loadable so the previous release model can be restored.
MODEL_VERSION = "2.0.0"
COMPATIBLE_MODEL_VERSIONS = ("1.0.0", "2.0.0")
# Fixed by the development-only comparison in ml/persona_experiment.py; never tuned on the holdout.
INTERACTION_C = 0.1


def feature_names(x, include_persona=True):
    names = sorted(k for k in x if k != "persona_id")
    if include_persona:
        names += [f"persona_{p}" for p in PERSONAS]
    return names


def matrix(rows, names):
    """Fixed columns; missing numeric data stay NaN until train-only preprocessing."""
    result = []
    for x in rows:
        if x.get("persona_id") not in PERSONAS:
            raise ValueError("unknown persona_id")
        numeric = {k for k in names if not k.startswith("persona_")}
        if set(x) - {"persona_id"} != numeric:
            raise ValueError("feature columns differ from the trained model")
        result.append([float(x["persona_id"] == name.removeprefix("persona_"))
                       if name.startswith("persona_") else
                       np.nan if x[name] is None else float(x[name]) for name in names])
    arr = np.asarray(result, dtype=np.float64)
    if np.isinf(arr).any():
        raise ValueError("infinite feature")
    return arr


class PersonaInteraction(BaseEstimator, TransformerMixin):
    """Shared slopes plus persona-specific slope deviations.

    Input: numeric columns followed by a one-hot persona block (the layout of
    matrix() and ColumnSelector). The base block is exactly the additive
    model's preprocessing (median imputation with indicators, then scaling of
    every column), so the additive model is the special case v = 0 of

        z(k, p) = (w_k + v_{k,p})^T x + b_{k,p}.

    Products use the raw 0/1 persona indicator and stay unscaled (variance
    about 1/8), so L2 shrinks every v_{k,p} toward the shared slope w_k.
    Imputer and scaler are fitted on training rows only.
    """
    def __init__(self, persona_count=8):
        self.persona_count = persona_count

    def fit(self, X, y=None):
        X = np.asarray(X, dtype=float)
        n = X.shape[1] - self.persona_count
        if self.persona_count < 2 or n < 1:
            raise ValueError("persona interaction needs numeric columns and a persona block")
        self._check_persona(X[:, n:])
        self.n_features_in_ = X.shape[1]
        self.imputer_ = SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True).fit(X)
        self.scaler_ = StandardScaler().fit(self.imputer_.transform(X))
        return self

    @staticmethod
    def _check_persona(block):
        if not (np.isin(block, (0.0, 1.0)).all() and (block.sum(axis=1) == 1).all()):
            raise ValueError("persona block must be one-hot")

    def transform(self, X):
        X = np.asarray(X, dtype=float)
        if X.shape[1] != self.n_features_in_:
            raise ValueError("feature width mismatch")
        n = self.n_features_in_ - self.persona_count
        persona = X[:, n:]
        self._check_persona(persona)
        base = self.scaler_.transform(self.imputer_.transform(X))
        numeric = np.delete(base, np.s_[n:n + self.persona_count], axis=1)   # scaled numeric + missing indicators
        return np.hstack([base] + [numeric * persona[:, [j]] for j in range(self.persona_count)])


def estimator(name, seed, *, quick=False, persona_count=8):
    # Fixed modest capacities; no holdout-driven hyperparameter tuning.
    if name == "logistic_interaction" and persona_count:
        return make_pipeline(PersonaInteraction(persona_count),
                             LogisticRegression(C=INTERACTION_C, max_iter=5000, random_state=seed))
    if name == "logistic_interaction":
        # Without a persona block there is nothing to interact with: same penalty, shared slopes only.
        return make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
                             StandardScaler(), LogisticRegression(C=INTERACTION_C, max_iter=5000, random_state=seed))
    if name == "logistic":
        return make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
                             StandardScaler(), LogisticRegression(C=0.5, max_iter=2000, random_state=seed))
    if name == "random_forest":
        return make_pipeline(SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True),
                             RandomForestClassifier(n_estimators=20 if quick else 300, max_depth=7,
                                                    min_samples_leaf=5, random_state=seed, n_jobs=2))
    if name == "catboost":
        from catboost import CatBoostClassifier
        return CatBoostClassifier(iterations=12 if quick else 350, depth=5, learning_rate=0.05,
                                  l2_leaf_reg=5, random_seed=seed, thread_count=2,
                                  verbose=False, allow_writing_files=False)
    raise ValueError(f"unknown model: {name}")


class SelectedModel:
    """Serializable fitted selector + classifier; works with non-sklearn CatBoost."""
    def __init__(self, selector, estimator):
        self.selector = selector
        self.estimator = estimator
        self.steps = [("columnselector", selector), ("estimator", estimator)]

    def fit(self, x, y):
        self.estimator.fit(self.selector.fit_transform(x, y), y)
        self.classes_ = self.estimator.classes_
        return self

    def predict_proba(self, x):
        return self.estimator.predict_proba(self.selector.transform(x))


def fit(name, x, y, seed, *, quick=False, selection="full", persona_count=8):
    # A very rare class can be confined to one group. Never invent its labels.
    if len(set(y)) < 2:
        model = DummyClassifier(strategy="prior")
        model.fit(np.nan_to_num(x, nan=0.0), y)
        return model
    model = estimator(name, seed, quick=quick, persona_count=persona_count)
    if selection != "full":
        model = SelectedModel(ColumnSelector(selection,persona_count,seed),model)
    model.fit(x, y)
    return model


def probabilities(model, x):
    raw = model.predict_proba(np.nan_to_num(x, nan=0.0) if isinstance(model, DummyClassifier) else x)
    aligned = np.zeros((len(x), len(CLASSES)), dtype=float)
    for i, cls in enumerate(model.classes_):
        aligned[:, CLASSES.index(str(cls))] = raw[:, i]
    if not np.isfinite(aligned).all() or (aligned < 0).any() or not np.allclose(aligned.sum(axis=1), 1):
        raise ValueError("invalid model probability distribution")
    return aligned
