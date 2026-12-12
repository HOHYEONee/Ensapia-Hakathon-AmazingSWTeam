"""Development-only comparison of persona encodings and preference-update likelihoods.

The original grouped holdout is reproduced only to be EXCLUDED: its rows are
never fitted, scored or inspected here. Everything below is exploratory
development evidence on synthetic teacher labels, not a new independent test.

Model family
    additive      z(k,p) = w_k^T x + b_{k,p}                (released v1)
    interaction   z(k,p) = (w_k + v_{k,p})^T x + b_{k,p}    (candidate)

Selection rule (written before this script was first run; uses development
folds only):
  1. Guardrails against the additive model on the same folds
       OOF accuracy  >= additive accuracy
       OOF log loss  <= additive log loss + 0.02
       OOF macro F1  >= additive macro F1 - 0.02
       OOF abstain F1 >= additive abstain F1 - 0.15
  2. Among candidates that pass, maximise minority-decision recall (rows whose
     persona label differs from the scenario's majority label), averaged over
     the repeated grouped CV seeds.
  3. Candidates within 0.01 of the best are tied; prefer lower log loss, then
     the smaller C (more shrinkage toward the shared model).
  4. If nothing passes, keep the released additive model.

Usage:
    python -m ml.persona_experiment --labels runs/full/synthetic_labels.jsonl --out <file.json> [--skip-catboost]
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import platform
import warnings

import numpy as np
import sklearn
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

from contracts.validation import read_jsonl
from .data import load_rows
from .features import FeatureExtractor, PERSONAS
from .models import (CLASSES, PersonaInteraction, SelectedModel, feature_names, fit, matrix, probabilities)
from .personalization import bayesian_update, uniform
from .selection import ColumnSelector
from .train import SEED, cv_splits, group_split, metrics

ROOT = Path(__file__).resolve().parent.parent
MODE = "low_variance"                       # same constant-column removal as the released model
INTERACTION_GRID = (0.05, 0.1, 0.2, 0.5)
CV_SEEDS = (42, 43, 44, 45, 46)             # 42 reproduces the original development folds
GUARD = {"log_loss": 0.02, "macro_f1": 0.02, "abstain_f1": 0.15}
TIE = 0.01
A, R, U = (CLASSES.index(c) for c in ("accept", "reject", "abstain"))


class PerPersona:
    """Eight unrelated additive models, one per persona (no sharing at all)."""
    def __init__(self, seed):
        self.seed = seed

    def fit(self, x, y):
        n = x.shape[1] - len(PERSONAS)
        self.n_ = n
        self.models_ = [fit("logistic", x[x[:, n + j] == 1][:, :n], y[x[:, n + j] == 1], self.seed,
                            selection=MODE, persona_count=0) for j in range(len(PERSONAS))]
        return self

    def proba(self, x):
        out = np.zeros((len(x), len(CLASSES)))
        for j, model in enumerate(self.models_):
            rows = x[:, self.n_ + j] == 1
            if rows.any():
                out[rows] = probabilities(model, x[rows][:, :self.n_])
        return out


def make(name, seed):
    """Return fit(x, y) -> predict(x) for one candidate."""
    if name == "additive_lr":
        return lambda x, y: (lambda m: lambda z: probabilities(m, z))(fit("logistic", x, y, seed, selection=MODE))
    if name.startswith("interaction_C"):
        c = float(name.split("C", 1)[1])
        def run(x, y):
            model = SelectedModel(ColumnSelector(MODE, len(PERSONAS), seed),
                                  make_pipeline(PersonaInteraction(len(PERSONAS)),
                                                LogisticRegression(C=c, max_iter=5000, random_state=seed))).fit(x, y)
            return lambda z: probabilities(model, z)
        return run
    if name == "per_persona_lr":
        return lambda x, y: PerPersona(seed).fit(x, y).proba
    if name == "catboost":
        return lambda x, y: (lambda m: lambda z: probabilities(m, z))(fit("catboost", x, y, seed, selection=MODE))
    raise ValueError(name)


def oof(name, x, y, folds, seed):
    out = np.zeros((len(y), len(CLASSES)))
    for i, (tr, va) in enumerate(folds):
        out[va] = make(name, seed + i)(x[tr], y[tr])(x[va])
    return out


def scenario_index(sids, personas):
    """scenario -> row index per persona, in PERSONAS order."""
    table = defaultdict(dict)
    for i, (s, p) in enumerate(zip(sids, personas)):
        table[s][p] = i
    return {s: np.array([m[p] for p in PERSONAS]) for s, m in table.items()}


def quality(y, p, index, conflicts):
    base = metrics(y, p)
    pred = np.array(CLASSES)[p.argmax(axis=1)]
    minority = np.zeros(len(y), dtype=bool)
    disagree = np.zeros(len(y), dtype=bool)
    truth_split = model_split = both_split = 0
    unknown = Counter()
    top, rankings, spread = Counter(), Counter(), []
    gain = {"accept": Counter(), "reject": Counter()}
    for s, rows in index.items():
        labels = y[rows]
        counts = Counter(labels)
        peak = max(counts.values())
        minority[rows] = np.array([counts[v] < peak for v in labels])
        split = len(counts) > 1
        disagree[rows] = split
        predicted_split = len(set(pred[rows])) > 1
        truth_split += split
        model_split += predicted_split
        both_split += split and predicted_split
        # Service rule: the uniform mixture is "unknown" when abstain mass reaches one half.
        unknown[(counts.most_common(1)[0][0] == "abstain" and counts["abstain"] == peak,
                 bool(p[rows, U].mean() >= 0.5))] += 1
        accept = p[rows, A]
        spread.append(float(accept.max() - accept.min()))
        top[PERSONAS[int(accept.argmax())]] += 1
        rankings[tuple(np.argsort(-accept))] += 1
        if not conflicts[s]:
            dist = {q: dict(zip(CLASSES, map(float, p[i]))) for q, i in zip(PERSONAS, rows)}
            for d in gain:
                gain[d][PERSONAS[int(np.argmax(bayesian_update(uniform(), dist, d)))]] += 1
    tp, fn, fp = unknown[(True, True)], unknown[(True, False)], unknown[(False, True)]
    return {
        "accuracy": base["accuracy"], "macro_f1": base["macro_f1"], "log_loss": base["log_loss"],
        "balanced_accuracy": base["balanced_accuracy"], "f1_by_class": base["f1_by_class"],
        "minority_rows": int(minority.sum()),
        "minority_recall": float((pred[minority] == y[minority]).mean()),
        "majority_recall": float((pred[~minority] == y[~minority]).mean()),
        "accuracy_on_disagreement_scenarios": float((pred[disagree] == y[disagree]).mean()),
        "scenarios": len(index), "teacher_split_scenarios": truth_split, "model_split_scenarios": model_split,
        "split_scenarios_also_split_by_model": both_split,
        "unknown_gate": {"teacher_abstain_majority": tp + fn, "detected": tp, "false_unknown": fp},
        "persona_diversity": {
            "mean_accept_probability_spread": float(np.mean(spread)),
            "most_lenient_persona_counts": {q: top[q] for q in PERSONAS},
            "distinct_most_lenient_personas": len(top),
            "distinct_persona_rankings": len(rankings),
            "share_of_most_common_ranking": max(rankings.values()) / len(index),
            "persona_gaining_most_from_one_accept": {q: gain["accept"][q] for q in PERSONAS},
            "persona_gaining_most_from_one_reject": {q: gain["reject"][q] for q in PERSONAS}}}


def adaptation(y, p, groups, sids, index, conflicts, folds, *, repeats=10, feedback_count=10, seed=SEED):
    """Synthetic actors give explicit binary feedback inside each validation fold.

    Predictions are out-of-fold, feedback groups and evaluation groups are
    disjoint, and mandatory-conflict scenarios are excluded from both.
    """
    arms = ("uniform", "bayes_raw", "bayes_conditional", "oracle")
    records = []
    for fold, (_, va) in enumerate(folds):
        rng = np.random.default_rng(seed + fold)
        by_group = defaultdict(list)
        for s in sorted({sids[i] for i in va}):
            by_group[groups[index[s][0]]].append(s)
        names = sorted(by_group)
        for repeat in range(repeats):
            order = [names[i] for i in rng.permutation(len(names))]
            feed, evaluation = order[:len(order) // 2], order[len(order) // 2:]
            ids = [s for g in sorted(evaluation) for s in by_group[g] if not conflicts[s]]
            if not ids:
                continue
            for j, persona in enumerate(PERSONAS):
                weights = {"bayes_raw": uniform(), "bayes_conditional": uniform()}
                used = 0
                for g in feed:
                    s = next((s for s in by_group[g] if not conflicts[s]
                              and y[index[s][j]] in ("accept", "reject")), None)
                    if s is None:
                        continue
                    dist = {q: dict(zip(CLASSES, map(float, p[i]))) for q, i in zip(PERSONAS, index[s])}
                    weights["bayes_raw"] = bayesian_update(weights["bayes_raw"], dist, y[index[s][j]],
                                                           condition_on_decision=False)
                    weights["bayes_conditional"] = bayesian_update(weights["bayes_conditional"], dist, y[index[s][j]],
                                                                   condition_on_decision=True)
                    used += 1
                    if used >= feedback_count:
                        break
                truth = np.array([y[index[s][j]] for s in ids])
                counts = [Counter(y[index[s]]) for s in ids]
                minority = np.array([c[t] < max(c.values()) for c, t in zip(counts, truth)])
                vectors = {"uniform": np.array(uniform()), "oracle": np.eye(len(PERSONAS))[j],
                           **{k: np.array(v) for k, v in weights.items()}}
                row = {"fold": fold, "repeat": repeat, "persona": persona, "feedback": used, "eval_rows": len(ids),
                       "minority_rows": int(minority.sum())}
                for arm in arms:
                    mix = np.array([vectors[arm] @ p[index[s]] for s in ids])
                    mix /= mix.sum(axis=1, keepdims=True)
                    m = metrics(truth, mix)
                    pred = np.array(CLASSES)[mix.argmax(axis=1)]
                    row[arm] = {"accuracy": m["accuracy"], "macro_f1": m["macro_f1"], "log_loss": m["log_loss"],
                                "minority_hits": int((pred[minority] == truth[minority]).sum()),
                                "abstain_hits": int(((pred == "abstain") & (truth == "abstain")).sum()),
                                "abstain_truth": int((truth == "abstain").sum())}
                for k, v in weights.items():
                    row[k]["top_is_actor"] = bool(int(np.argmax(v)) == j)
                    row[k]["top_weight"] = float(max(v))
                    row[k]["actor_weight"] = float(v[j])
                records.append(row)
    summary = {"trials": len(records), "mean_feedback": float(np.mean([r["feedback"] for r in records]))}
    minority_total = sum(r["minority_rows"] for r in records)
    for arm in arms:
        summary[arm] = {k: float(np.mean([r[arm][k] for r in records])) for k in ("accuracy", "macro_f1", "log_loss")}
        summary[arm]["minority_recall"] = sum(r[arm]["minority_hits"] for r in records) / max(1, minority_total)
        truth_abstain = sum(r[arm]["abstain_truth"] for r in records)
        summary[arm]["abstain_recall"] = sum(r[arm]["abstain_hits"] for r in records) / max(1, truth_abstain)
    for arm in ("bayes_raw", "bayes_conditional"):
        diff = np.array([r[arm]["accuracy"] - r["uniform"]["accuracy"] for r in records])
        summary[arm].update({
            "accuracy_delta": float(diff.mean()),
            "trials_better": int((diff > 0).sum()), "trials_equal": int((diff == 0).sum()), "trials_worse": int((diff < 0).sum()),
            "actor_has_top_weight": float(np.mean([r[arm]["top_is_actor"] for r in records])),
            "mean_top_weight": float(np.mean([r[arm]["top_weight"] for r in records])),
            "mean_actor_weight": float(np.mean([r[arm]["actor_weight"] for r in records])),
            "accuracy_delta_by_persona": {q: float(np.mean([r[arm]["accuracy"] - r["uniform"]["accuracy"]
                                                            for r in records if r["persona"] == q])) for q in PERSONAS}})
    summary["oracle"]["accuracy_delta"] = summary["oracle"]["accuracy"] - summary["uniform"]["accuracy"]
    return summary


def select(candidates):
    """Apply the documented rule to LR-family candidates. Returns (winner, audit)."""
    base = candidates["additive_lr"]["repeated_cv_mean"]
    audit, passed = {}, []
    for name, c in candidates.items():
        if not name.startswith("interaction_C"):
            continue
        m = c["repeated_cv_mean"]
        checks = {"accuracy": m["accuracy"] >= base["accuracy"],
                  "log_loss": m["log_loss"] <= base["log_loss"] + GUARD["log_loss"],
                  "macro_f1": m["macro_f1"] >= base["macro_f1"] - GUARD["macro_f1"],
                  "abstain_f1": m["abstain_f1"] >= base["abstain_f1"] - GUARD["abstain_f1"]}
        audit[name] = {"guardrails": checks, "passed": all(checks.values()), "minority_recall": m["minority_recall"],
                       "log_loss": m["log_loss"]}
        if all(checks.values()):
            passed.append(name)
    if not passed:
        return "additive_lr", audit
    best = max(audit[n]["minority_recall"] for n in passed)
    tied = [n for n in passed if audit[n]["minority_recall"] >= best - TIE]
    winner = min(tied, key=lambda n: (round(audit[n]["log_loss"], 3), float(n.split("C", 1)[1])))
    return winner, {**audit, "tied_within_tolerance": tied}


def run(scenarios, labels, *, with_catboost=True):
    extractor = FeatureExtractor()
    rows = load_rows(scenarios, labels, extractor=extractor)
    y_all = np.array([r["y"] for r in rows])
    g_all = np.array([r["group_id"] for r in rows])
    dev, test = group_split(y_all, g_all, SEED)
    rows = [rows[i] for i in dev]                      # the holdout leaves scope here
    held = set(g_all[test])
    xs = [r["x"] for r in rows]
    y = np.array([r["y"] for r in rows])
    groups = np.array([r["group_id"] for r in rows])
    sids = np.array([r["scenario_id"] for r in rows])
    personas = np.array([r["x"]["persona_id"] for r in rows])
    if held & set(groups):
        raise AssertionError("holdout leaked into the development experiment")
    x = matrix(xs, feature_names(xs[0]))
    index = scenario_index(sids, personas)
    wanted = set(sids)
    conflicts = {s["scenario_id"]: bool(extractor.prepare(s, scenario=True)[1])
                 for s in read_jsonl(scenarios) if s["scenario_id"] in wanted}
    names = ["additive_lr"] + [f"interaction_C{c}" for c in INTERACTION_GRID] + ["per_persona_lr"]
    if with_catboost:
        names.append("catboost")
    result = {"scope": {"rows": len(y), "groups": len(set(groups)), "scenarios": len(index),
                        "holdout_groups_excluded": len(held), "feature_mode": MODE,
                        "label_support": {c: int((y == c).sum()) for c in CLASSES},
                        "conflict_scenarios": int(sum(conflicts.values()))},
              "candidates": {}}
    original = cv_splits(y, groups, SEED)
    for name in names:
        seeds = CV_SEEDS if name != "catboost" else (SEED,)
        per_seed = {}
        for seed in seeds:
            folds = original if seed == SEED else cv_splits(y, groups, seed)
            with warnings.catch_warnings():
                warnings.simplefilter("error")       # e.g. non-convergence must not pass silently
                p = oof(name, x, y, folds, seed)
            q = quality(y, p, index, conflicts)
            per_seed[seed] = q
            if seed == SEED:
                entry = {"original_folds": q, "adaptation": adaptation(y, p, groups, sids, index, conflicts, folds)}
        keys = ("accuracy", "macro_f1", "log_loss", "minority_recall", "majority_recall", "accuracy_on_disagreement_scenarios")
        entry["repeated_cv_mean"] = {k: float(np.mean([per_seed[s][k] for s in seeds])) for k in keys}
        entry["repeated_cv_sd"] = {k: float(np.std([per_seed[s][k] for s in seeds])) for k in keys}
        entry["repeated_cv_mean"]["abstain_f1"] = float(np.mean([per_seed[s]["f1_by_class"]["abstain"] for s in seeds]))
        entry["repeated_cv_sd"]["abstain_f1"] = float(np.std([per_seed[s]["f1_by_class"]["abstain"] for s in seeds]))
        entry["cv_seeds"] = list(seeds)
        result["candidates"][name] = entry
        print(name, {k: round(v, 4) for k, v in entry["repeated_cv_mean"].items()}, flush=True)
    winner, audit = select(result["candidates"])
    result["selection"] = {"rule": __doc__.split("Selection rule", 1)[1].split("Usage:", 1)[0].strip(),
                           "winner": winner, "audit": audit}
    result["environment"] = {"python": platform.python_version(), "numpy": np.__version__, "sklearn": sklearn.__version__}
    result["limitations"] = ["Development folds only; synthetic teacher labels; not a new independent test.",
                             "Repeated CV seeds and adaptation repeats reuse the same 215 groups and are not independent samples.",
                             "Adaptation uses synthetic counterparty feedback, not the user-view extrapolation used by the web UI."]
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scenarios", type=Path, default=ROOT / "scenarios/scenarios.jsonl")
    p.add_argument("--labels", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--skip-catboost", action="store_true")
    a = p.parse_args(argv)
    if a.out.exists():
        p.error("output already exists; use a new file")
    result = run(a.scenarios, a.labels, with_catboost=not a.skip_catboost)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(result["selection"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
