"""Shared numeric encoding, deterministic estimators and aligned class distributions."""
import numpy as np
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .features import PERSONAS
from .selection import ColumnSelector

CLASSES = ("accept", "reject", "abstain")
CANDIDATES = ("logistic", "random_forest", "catboost")
MODEL_VERSION = "1.0.0"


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


def estimator(name, seed, *, quick=False):
    # Fixed modest capacities; no holdout-driven hyperparameter tuning.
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
    model = estimator(name, seed, quick=quick)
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
