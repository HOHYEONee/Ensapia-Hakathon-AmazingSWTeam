"""Final ML verification for the v2 release model (2026-12-13). Writes aggregates only.

Run from the repository root with the training environment (ml/requirements.txt):

    python qa/final/scripts/01_ml_verification.py

Reading the numbers
  * The model (persona-interaction logistic regression, C=0.1) and the feedback likelihood were
    fixed on development data (ml/persona_experiment.py) BEFORE this script existed.
  * The 55 held-out groups used below are the same groups that were already used to report the
    v1 model. Scoring v2 on them is a re-evaluation on a re-used test set, not a new independent
    validation, and nothing measured here is fed back into a choice.
  * Every label is a synthetic teacher label. Nothing here measures human behaviour.
"""
from collections import Counter, defaultdict
from pathlib import Path
import hashlib
import json
import math
import sys
import time

import joblib
import numpy as np
from sklearn.metrics import f1_score

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "qa/final/results/01_ml_verification.json"
SCENARIOS = ROOT / "scenarios/scenarios.jsonl"
EDGES = ROOT / "scenarios/edge_scenarios.jsonl"
LABELS = ROOT / "runs/full/synthetic_labels.jsonl"
V1_SHA_BEFORE_THIS_WORK = "ce2659b013a5a6563610c7818d01706d6e062ec9dd28fb48f9c0c1ecfea69140"
R = {"checks": [], "facts": {}}


def check(name, ok, detail=None):
    R["checks"].append({"name": name, "ok": bool(ok), "detail": detail})
    text = "" if detail is None else " :: " + json.dumps(detail, ensure_ascii=False, default=str)[:600]
    print(("PASS " if ok else "FAIL ") + name + text)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


if not LABELS.exists():
    sys.exit("runs/full/synthetic_labels.jsonl is required (it is not committed)")

from backend.release import DEFAULT_RELEASE, RELEASES, app  # noqa: E402  (also boots the default release)
from backend.analyzers import ModelAnalyzer  # noqa: E402
from backend.presets import preset_list  # noqa: E402
from backend.service import AnalysisError, TradeService  # noqa: E402
from contracts import ContractError  # noqa: E402
from contracts.validation import read_jsonl  # noqa: E402
from ml.data import load_rows  # noqa: E402
from ml.features import PERSONAS  # noqa: E402
from ml.inference import Analyzer  # noqa: E402
from ml.models import CLASSES, feature_names, fit, matrix, probabilities  # noqa: E402
from ml.personalization import bayesian_update, distribution, uniform  # noqa: E402
from ml.train import SEED, group_split, metrics  # noqa: E402

PATHS = {k: ROOT / v["path"] for k, v in RELEASES.items()}
A, RJ, U = (CLASSES.index(c) for c in ("accept", "reject", "abstain"))

# ------------------------------------------------------------------ A. artifacts and integrity
hashes = {k: sha(p) for k, p in PATHS.items()}
R["facts"]["artifacts"] = {k: {"path": RELEASES[k]["path"], "sha256": hashes[k], "bytes": PATHS[k].stat().st_size}
                           for k in PATHS}
check("A1 both bundled models match the hashes pinned in backend/release.py",
      all(hashes[k] == RELEASES[k]["sha256"] for k in PATHS), hashes)
check("A2 the previous model file is byte-identical to the one released before this work",
      hashes["v1"] == V1_SHA_BEFORE_THIS_WORK, hashes["v1"])
check("A3 the default release is v2", DEFAULT_RELEASE == "v2" and app.state.service.analyzer.model["release"] == "v2",
      app.state.service.analyzer.model)
card = json.loads((ROOT / "models/model_v2_report.json").read_text(encoding="utf-8"))
check("A4 the committed model report describes the bundled v2 file", card["model_sha256"] == hashes["v2"])
ARTIFACT = {k: joblib.load(p) for k, p in PATHS.items()}
R["facts"]["artifact_meta"] = {k: {f: a.get(f) for f in ("model_name", "model_version", "feature_version",
                                                         "feature_selection", "sklearn_version", "trained_classes")}
                               | {"provenance": a["provenance"]} for k, a in ARTIFACT.items()}
check("A5 artifacts identify themselves as logistic 1.0.0 and logistic_interaction 2.0.0",
      (ARTIFACT["v1"]["model_name"], ARTIFACT["v1"]["model_version"]) == ("logistic", "1.0.0")
      and (ARTIFACT["v2"]["model_name"], ARTIFACT["v2"]["model_version"]) == ("logistic_interaction", "2.0.0"))

# ------------------------------------------------------------------ B. data and split
rows = load_rows(SCENARIOS, LABELS)
xs = [r["x"] for r in rows]
y = np.array([r["y"] for r in rows])
groups = np.array([r["group_id"] for r in rows])
personas = np.array([r["x"]["persona_id"] for r in rows])
sids = np.array([r["scenario_id"] for r in rows])
dev, test = group_split(y, groups, SEED)
is_test = np.zeros(len(y), dtype=bool)
is_test[test] = True
R["facts"]["data"] = {"rows": len(rows), "scenarios": len(set(sids)), "groups": len(set(groups)),
                      "label_support": dict(Counter(y)), "dev_rows": len(dev), "dev_groups": len(set(groups[dev])),
                      "test_rows": len(test), "test_groups": len(set(groups[test])),
                      "test_scenarios": len(set(sids[test])), "test_support": dict(Counter(y[test]))}
check("B1 2,400 labels / 300 scenarios / 270 groups; development 215 groups, holdout 55 groups",
      (len(rows), len(set(sids)), len(set(groups)), len(set(groups[dev])), len(set(groups[test]))) == (2400, 300, 270, 215, 55),
      R["facts"]["data"])
check("B2 no group is in both development and holdout", not set(groups[dev]) & set(groups[test]))
check("B3 every scenario has exactly one row per persona, stored in P1..P8 order",
      all(list(personas[i:i + 8]) == list(PERSONAS) and len(set(sids[i:i + 8])) == 1 for i in range(0, len(rows), 8)))
train_report = ROOT / "runs/q5-v2-interaction/report.json"
if train_report.exists():
    tr = json.loads(train_report.read_text(encoding="utf-8"))
    check("B4 the v2 training run used exactly this development/holdout split",
          set(tr["split"]["test_groups"]) == set(groups[test]) and set(tr["split"]["dev_groups"]) == set(groups[dev]))
    check("B5 the v2 training report was produced by a pinned (development-chosen) selection",
          tr["selection"]["policy"] == "pinned" and tr["selected_model"] == "logistic_interaction", tr["selection"])
exp_path = ROOT / "qa/final/results/ml_persona_experiment.json"
if exp_path.exists():
    exp = json.loads(exp_path.read_text(encoding="utf-8"))
    check("B6 the development experiment saw only the 215 development groups (holdout excluded)",
          exp["scope"]["groups"] == 215 and exp["scope"]["rows"] == len(dev) and exp["scope"]["holdout_groups_excluded"] == 55,
          exp["scope"])
    check("B7 the experiment's pre-declared rule selected the model that is now bundled (interaction, C=0.1)",
          exp["selection"]["winner"] == "interaction_C0.1", exp["selection"]["winner"])

# ------------------------------------------------------------------ C. structure, ordering, reproducibility
names = feature_names(xs[0])
x = matrix(xs, names)
persona_block = x[:, -len(PERSONAS):]
check("C1 feature columns equal the artifact's; the last eight are the persona one-hot block in P1..P8 order",
      all(a["columns"] == names for a in ARTIFACT.values())
      and bool(np.all(persona_block.sum(axis=1) == 1))
      and bool(np.all(persona_block.argmax(axis=1) == np.array([PERSONAS.index(p) for p in personas]))),
      {"columns": len(names), "last": names[-8:]})
P = {}
for k, art in ARTIFACT.items():
    model = art["model"]
    raw = model.predict_proba(x)
    P[k] = probabilities(model, x)
    classes = [str(c) for c in model.classes_]
    aligned = all(np.array_equal(P[k][:, CLASSES.index(c)], raw[:, classes.index(c)]) for c in classes)
    check(f"C2 {k}: probabilities() returns columns in contract order {list(CLASSES)} whatever the estimator's order",
          aligned and np.allclose(P[k].sum(axis=1), 1), {"estimator_classes": classes})
inner = ARTIFACT["v2"]["model"].estimator
transformer, classifier = inner.steps[0][1], inner.steps[-1][1]
selected = len(ARTIFACT["v2"]["model"].selector.indices_)
base_width = transformer.scaler_.n_features_in_
R["facts"]["v2_layout"] = {"raw_columns": len(names), "selected_columns": selected, "base_columns": base_width,
                           "interaction_columns": classifier.coef_.shape[1] - base_width,
                           "total_columns": classifier.coef_.shape[1], "coef_shape": list(classifier.coef_.shape),
                           "C": classifier.C, "iterations": [int(i) for i in classifier.n_iter_],
                           "max_iter": classifier.max_iter}
check("C3 v2 layout: base block + (base without persona columns) x 8 persona blocks; the solver converged",
      classifier.coef_.shape[1] == base_width + (base_width - 8) * 8 and classifier.C == 0.1
      and max(classifier.n_iter_) < classifier.max_iter, R["facts"]["v2_layout"])
refit = {"v2": fit("logistic_interaction", x[dev], y[dev], SEED, selection="low_variance"),
         "v1": fit("logistic", x[dev], y[dev], SEED, selection="low_variance")}
gap = {k: float(np.abs(probabilities(m, x) - P[k]).max()) for k, m in refit.items()}
flips = {k: int((probabilities(m, x).argmax(axis=1) != P[k].argmax(axis=1)).sum()) for k, m in refit.items()}
R["facts"]["refit_reproducibility"] = {"max_probability_difference": gap, "changed_predictions": flips}
# Run 1 of this script used one threshold (1e-9) for both models and failed for v1 with 4.6e-07.
# v1 was fitted on another machine; an iterative solver stopped at tol=1e-4 does not repeat to the
# last bit across BLAS builds. The checks are therefore stated separately and exactly:
check("C4a v2 (fitted on this machine): refitting on the development groups reproduces the bundled file bit for bit",
      gap["v2"] == 0.0 and flips["v2"] == 0, gap["v2"])
check("C4b v1 (fitted on another machine): refitting reproduces it to solver precision (max probability difference "
      "< 1e-5) with no changed prediction on any of the 2,400 rows", gap["v1"] < 1e-5 and flips["v1"] == 0,
      {"max_probability_difference": gap["v1"], "changed_predictions": flips["v1"]})

# ------------------------------------------------------------------ D. holdout RE-evaluation (re-used test set)
index = defaultdict(list)
for i, s in enumerate(sids):
    index[s].append(i)
minority = np.zeros(len(y), dtype=bool)
split_truth = np.zeros(len(y), dtype=bool)
for s, ii in index.items():
    counts = Counter(y[ii])
    peak = max(counts.values())
    minority[ii] = [counts[v] < peak for v in y[ii]]
    split_truth[ii] = len(counts) > 1


def extras(p, mask):
    pred = np.array(CLASSES)[p.argmax(axis=1)]
    hit = pred == y
    scen = sorted(set(sids[mask]))
    model_split = sum(len(set(pred[index[s]])) > 1 for s in scen)
    truth_split = sum(bool(split_truth[index[s][0]]) for s in scen)
    both = sum(len(set(pred[index[s]])) > 1 and bool(split_truth[index[s][0]]) for s in scen)
    gate = Counter()
    for s in scen:
        ii = index[s]
        teacher_unknown = Counter(y[ii]).most_common(1)[0][0] == "abstain"
        model_unknown = p[ii, U].mean() >= 0.5
        gate["teacher_abstain_majority"] += teacher_unknown
        gate["detected"] += teacher_unknown and model_unknown
        gate["false_unknown"] += model_unknown and not teacher_unknown
    return {"minority_rows": int((mask & minority).sum()),
            "minority_recall": float(hit[mask & minority].mean()),
            "majority_recall": float(hit[mask & ~minority].mean()),
            "disagreement_scenario_rows": int((mask & split_truth).sum()),
            "accuracy_on_disagreement_scenarios": float(hit[mask & split_truth].mean()),
            "accuracy_on_unanimous_scenarios": float(hit[mask & ~split_truth].mean()),
            "scenarios": len(scen), "teacher_split_scenarios": int(truth_split),
            "model_split_scenarios": int(model_split), "split_by_both": int(both),
            "unknown_gate": {k: int(v) for k, v in gate.items()}}


holdout = {}
for k in ("v1", "v2"):
    m = metrics(y[test], P[k][test], personas[test])
    m["by_persona"] = {p: {"accuracy": v["accuracy"], "macro_f1": v["macro_f1"], "rows": v["rows"]}
                       for p, v in m["by_persona"].items()}
    holdout[k] = {**m, **extras(P[k], is_test)}
R["facts"]["holdout_reevaluation"] = {
    "warning": "Re-used test set: the same 55 groups were already used to report v1. Not an independent validation.",
    **holdout}
print(json.dumps({k: {f: round(v[f], 4) for f in ("accuracy", "macro_f1", "balanced_accuracy", "log_loss",
                                                    "minority_recall", "accuracy_on_disagreement_scenarios")}
                  for k, v in holdout.items()}, indent=1))
check("D1 v1 holdout metrics reproduce the published values (accuracy 0.8284, macro F1 0.7510)",
      abs(holdout["v1"]["accuracy"] - 0.82839) < 1e-4 and abs(holdout["v1"]["macro_f1"] - 0.751048) < 1e-4)
check("D2 v2 holdout metrics equal the training report",
      abs(holdout["v2"]["accuracy"] - card["holdout"]["accuracy"]) < 1e-12
      and abs(holdout["v2"]["log_loss"] - card["holdout"]["log_loss"]) < 1e-12)

# Paired bootstrap over held-out GROUPS (the independent unit), v2 minus v1.
rng = np.random.default_rng(0)
test_groups = sorted(set(groups[test]))
rows_of = {g: np.where(groups == g)[0] for g in test_groups}


def stat(p, ii):
    pred = np.array(CLASSES)[p[ii].argmax(axis=1)]
    truth = y[ii]
    present = [c for c in CLASSES if c in set(truth)]
    lookup = np.array([CLASSES.index(v) for v in truth])
    return (float((pred == truth).mean()),
            float(f1_score(truth, pred, labels=present, average="macro", zero_division=0)),
            float(-np.log(np.clip(p[ii, lookup], 1e-15, 1)).mean()))


diffs = []
for _ in range(2000):
    ii = np.concatenate([rows_of[g] for g in rng.choice(test_groups, len(test_groups), replace=True)])
    a, b = stat(P["v1"], ii), stat(P["v2"], ii)
    diffs.append([b[j] - a[j] for j in range(3)])
diffs = np.array(diffs)
pred1 = np.array(CLASSES)[P["v1"][test].argmax(axis=1)] == y[test]
pred2 = np.array(CLASSES)[P["v2"][test].argmax(axis=1)] == y[test]
R["facts"]["holdout_v2_minus_v1"] = {
    "point": {n: holdout["v2"][n] - holdout["v1"][n] for n in ("accuracy", "macro_f1", "log_loss")},
    "group_bootstrap_95ci": {n: [float(np.percentile(diffs[:, j], 2.5)), float(np.percentile(diffs[:, j], 97.5))]
                             for j, n in enumerate(("accuracy", "macro_f1", "log_loss"))},
    "rows_only_v2_right": int((pred2 & ~pred1).sum()), "rows_only_v1_right": int((pred1 & ~pred2).sum()),
    "resamples": 2000, "unit": "held-out group"}
print(json.dumps(R["facts"]["holdout_v2_minus_v1"], indent=1))

# ------------------------------------------------------------------ E. does the persona matter differently per trade?
structure = {}
for k in ("v1", "v2"):
    logit = np.log(np.clip(P[k][:, A], 1e-12, 1) / np.clip(P[k][:, RJ], 1e-12, 1)).reshape(-1, 8)
    gap_to_p1 = logit - logit[:, [0]]
    accept = P[k][:, A].reshape(-1, 8)
    top = Counter(PERSONAS[j] for j in accept.argmax(axis=1))
    structure[k] = {"persona_gap_range_max": float(np.ptp(gap_to_p1, axis=0).max()),
                    "most_lenient_persona_counts": {p: int(top.get(p, 0)) for p in PERSONAS},
                    "distinct_persona_rankings": len({tuple(np.argsort(-r)) for r in accept}),
                    "mean_accept_probability_spread": float(np.ptp(accept, axis=1).mean()),
                    "scenarios": len(accept)}
R["facts"]["persona_structure_all_300_scenarios"] = structure
check("E1 v1: the gap between personas is the same on every trade (additive intercept only)",
      structure["v1"]["persona_gap_range_max"] < 1e-6, structure["v1"]["persona_gap_range_max"])
check("E2 v2: the gap between personas depends on the trade, and no persona is always the most lenient",
      structure["v2"]["persona_gap_range_max"] > 1 and max(structure["v2"]["most_lenient_persona_counts"].values()) < 300
      and sum(v > 0 for v in structure["v2"]["most_lenient_persona_counts"].values()) == 8, structure["v2"])

# ------------------------------------------------------------------ F. inference path and personalisation
scenarios = list(read_jsonl(SCENARIOS))


def as_request(s):
    r = {k: v for k, v in s.items() if k not in ("scenario_id", "group_id", "tags", "is_synthetic")}
    r["trade_id"] = s["scenario_id"]
    return r


ANALYZER = {k: Analyzer(p) for k, p in PATHS.items()}
PRED, CONFLICT = {}, {}
for k, analyzer in ANALYZER.items():
    PRED[k], worst = {}, 0.0
    for s in scenarios:
        _, conflicts, out = analyzer._predict(as_request(s))
        PRED[k][s["scenario_id"]] = out
        CONFLICT[s["scenario_id"]] = bool(conflicts)
        served = np.array([[out[p][c] for c in CLASSES] for p in PERSONAS])
        worst = max(worst, float(np.abs(served - P[k][index[s["scenario_id"]]]).max()))
    check(f"F1 {k}: the serving path returns the same probabilities as the training matrix on all 300 scenarios",
          worst < 1e-9, worst)
truth = {(s, p): v for s, p, v in zip(sids, personas, y)}
group_of = {s["scenario_id"]: s["group_id"] for s in scenarios}
majority = {s: Counter(y[ii]).most_common(1)[0][0] for s, ii in index.items()}
held = defaultdict(list)
for s in scenarios:
    if s["group_id"] in set(test_groups):
        held[s["group_id"]].append(s["scenario_id"])


def adaptation(k, *, conditional, feedback_count=10, repeats=20, seed=42):
    """Same protocol as ml/evaluate_personalization.py: half of the held-out groups give feedback,
    the disjoint half is scored. `conditional` switches only the likelihood."""
    preds = PRED[k]
    order_rng = np.random.default_rng(seed)
    records, pooled = [], defaultdict(lambda: [0, 0])
    for repeat in range(repeats):
        order = order_rng.permutation(sorted(held))
        half = len(order) // 2
        evaluation = set(order[half:])
        ids = [s for g in sorted(evaluation) for s in sorted(held[g]) if not CONFLICT[s]]
        for j, p in enumerate(PERSONAS):
            weights, used = uniform(), 0
            for g in order[:half]:
                sid = next((s for s in sorted(held[g]) if not CONFLICT[s] and truth[s, p] in ("accept", "reject")), None)
                if sid is not None:
                    weights = bayesian_update(weights, preds[sid], truth[sid, p], condition_on_decision=conditional)
                    used += 1
                if used >= feedback_count:
                    break
            yy = np.array([truth[s, p] for s in ids])
            arms = {"uniform": uniform(), "personalized": weights,
                    "oracle": tuple(1.0 if q == p else 0.0 for q in PERSONAS)}
            scored = {}
            for arm, w in arms.items():
                probs = np.array([[distribution(preds[s], w)[c] for c in CLASSES] for s in ids])
                scored[arm] = metrics(yy, probs)
                hit = np.array(CLASSES)[probs.argmax(axis=1)] == yy
                minority_rows = np.array([truth[s, p] != majority[s] for s in ids])
                abstain_rows = yy == "abstain"
                for tag, rows_ in (("minority", minority_rows), ("abstain", abstain_rows)):
                    pooled[arm, tag][0] += int(hit[rows_].sum())
                    pooled[arm, tag][1] += int(rows_.sum())
            records.append({"persona": p, "feedback": used, "scored": scored,
                            "top": int(np.argmax(weights)) == j, "top_weight": float(max(weights)),
                            "actor_weight": float(weights[j])})
    out = {"trials": len(records), "mean_feedback": float(np.mean([r["feedback"] for r in records])),
           "evaluation_scenarios_mean": float(np.mean([r["scored"]["uniform"]["rows"] for r in records]))}
    for arm in ("uniform", "personalized", "oracle"):
        out[arm] = {m: float(np.mean([r["scored"][arm][m] for r in records]))
                    for m in ("accuracy", "macro_f1", "log_loss", "balanced_accuracy")}
        out[arm]["minority_recall"] = pooled[arm, "minority"][0] / max(1, pooled[arm, "minority"][1])
        out[arm]["abstain_recall"] = pooled[arm, "abstain"][0] / max(1, pooled[arm, "abstain"][1])
    out["minority_rows_pooled"], out["abstain_rows_pooled"] = pooled["uniform", "minority"][1], pooled["uniform", "abstain"][1]
    delta = [r["scored"]["personalized"]["accuracy"] - r["scored"]["uniform"]["accuracy"] for r in records]
    out["accuracy_delta"] = float(np.mean(delta))
    out["log_loss_delta"] = out["personalized"]["log_loss"] - out["uniform"]["log_loss"]
    out["trials_better_equal_worse"] = [int(sum(d > 1e-12 for d in delta)), int(sum(abs(d) <= 1e-12 for d in delta)),
                                        int(sum(d < -1e-12 for d in delta))]
    out["actor_has_top_weight"] = float(np.mean([r["top"] for r in records]))
    out["mean_top_weight"] = float(np.mean([r["top_weight"] for r in records]))
    out["mean_actor_weight"] = float(np.mean([r["actor_weight"] for r in records]))
    out["per_persona_accuracy_delta"] = {
        p: float(np.mean([r["scored"]["personalized"]["accuracy"] - r["scored"]["uniform"]["accuracy"]
                          for r in records if r["persona"] == p])) for p in PERSONAS}
    return out


grid = {f"{k}_{'conditional' if c else 'raw'}": adaptation(k, conditional=c) for k in ("v1", "v2") for c in (False, True)}
R["facts"]["personalization_holdout_2x2"] = {
    "protocol": "20 repeats x 8 synthetic personas = 160 trials; <=10 binary feedbacks from half of the held-out "
                "groups; scored on the disjoint half; mandatory-conflict scenarios excluded. Re-used holdout; the "
                "actors are synthetic personas, not people. Identification chance level is 12.5%.",
    **grid}
for name, g in grid.items():
    print(name, {"uniform": round(g["uniform"]["accuracy"], 4), "personalized": round(g["personalized"]["accuracy"], 4),
                 "delta": round(g["accuracy_delta"], 4), "b/e/w": g["trials_better_equal_worse"],
                 "top": round(g["actor_has_top_weight"], 4), "oracle": round(g["oracle"]["accuracy"], 4)})
# Run 1 compared against 73.59% -> 73.12%, which is the 400-trial DEVELOPMENT experiment, not this
# holdout protocol. The reference for this protocol is what ml/evaluate_personalization.py gave for the
# released v1 model in the earlier QA run (qa/results/05_personalization.json): 0.793123 -> 0.794240.
check("F2 this script's protocol reproduces the earlier v1 holdout-protocol result exactly (79.31% -> 79.42%, 3/160 trials better)",
      abs(grid["v1_raw"]["uniform"]["accuracy"] - 0.793123) < 1e-6
      and abs(grid["v1_raw"]["personalized"]["accuracy"] - 0.794240) < 1e-6
      and grid["v1_raw"]["trials_better_equal_worse"] == [3, 157, 0] and grid["v1_raw"]["actor_has_top_weight"] == 0.2,
      [grid["v1_raw"]["uniform"]["accuracy"], grid["v1_raw"]["personalized"]["accuracy"],
       grid["v1_raw"]["trials_better_equal_worse"], grid["v1_raw"]["actor_has_top_weight"]])
check("F3 with v2 and the deployed (conditional) likelihood, ten feedbacks improve mean accuracy on the scored half",
      grid["v2_conditional"]["accuracy_delta"] > 0, grid["v2_conditional"]["accuracy_delta"])
structure_effect = grid["v2_raw"]["accuracy_delta"] - grid["v1_raw"]["accuracy_delta"]
formula_effect = {k: grid[f"{k}_conditional"]["accuracy_delta"] - grid[f"{k}_raw"]["accuracy_delta"] for k in ("v1", "v2")}
R["facts"]["personalization_effect_decomposition"] = {
    "model_structure_effect_on_delta": structure_effect, "likelihood_formula_effect_on_delta": formula_effect}
curve = {n: adaptation("v2", conditional=True, feedback_count=n) for n in (1, 2, 3, 5, 10, 15, 20, 27)}
R["facts"]["v2_feedback_curve"] = {str(n): {"mean_feedback": c["mean_feedback"], "accuracy_delta": c["accuracy_delta"],
                                            "log_loss_delta": c["log_loss_delta"],
                                            "actor_has_top_weight": c["actor_has_top_weight"],
                                            "minority_recall": c["personalized"]["minority_recall"],
                                            "abstain_recall": c["personalized"]["abstain_recall"],
                                            "trials_better_equal_worse": c["trials_better_equal_worse"]}
                                   for n, c in curve.items()}
print("curve", {n: round(c["accuracy_delta"], 4) for n, c in curve.items()})

# Neutral (coin-flip) feedback on DEVELOPMENT scenarios: which personas drift without any signal?
dev_scenarios = sorted({s for s, g in group_of.items() if g not in set(test_groups) and not CONFLICT[s]})
neutral = {}
for k in ("v1", "v2"):
    abstain_mass = [float(np.mean([PRED[k][s][p]["abstain"] for s in dev_scenarios])) for p in PERSONAS]
    out = {"mean_abstain_probability": dict(zip(PERSONAS, abstain_mass))}
    for conditional in (False, True):
        coin = np.random.default_rng(7)
        final = []
        for _ in range(300):
            w = uniform()
            for s in coin.choice(dev_scenarios, 30, replace=False):
                w = bayesian_update(w, PRED[k][s], "accept" if coin.random() < 0.5 else "reject",
                                    condition_on_decision=conditional)
            final.append(w)
        mean = np.mean(final, axis=0)
        out["conditional" if conditional else "raw"] = {
            "mean_final_weight": dict(zip(PERSONAS, map(float, mean))),
            "correlation_with_abstain_mass": float(np.corrcoef(abstain_mass, mean)[0, 1])}
    neutral[k] = out
R["facts"]["neutral_feedback_drift_dev"] = {
    "protocol": "300 runs x 30 coin-flip decisions on development scenarios; 1/8 = 0.125 would be no drift", **neutral}
heavy = max(PERSONAS, key=lambda p: neutral["v2"]["mean_abstain_probability"][p])
check("F4 conditioning on a decision removes most of the penalty on the persona that abstains most (v2, coin-flip feedback)",
      abs(neutral["v2"]["conditional"]["mean_final_weight"][heavy] - 0.125)
      < abs(neutral["v2"]["raw"]["mean_final_weight"][heavy] - 0.125),
      {"persona": heavy, "raw": neutral["v2"]["raw"]["mean_final_weight"][heavy],
       "conditional": neutral["v2"]["conditional"]["mean_final_weight"][heavy]})

# ------------------------------------------------------------------ G. every scenario through the real service
service = app.state.service
edges = list(read_jsonl(EDGES))


def tag(s, key):
    return next((t.split("=", 1)[1] for t in s["tags"] if t.startswith(key + "=")), None)


outcome, gate_bad, by_track = Counter(), [], defaultdict(Counter)
assessments = Counter()
for s in scenarios + edges:
    try:
        view = service.analyze(as_request(s))
    except (ContractError, AnalysisError) as exc:
        outcome[type(exc).__name__] += 1
        by_track[tag(s, "track")][type(exc).__name__] += 1
        continue
    outcome["ok"] += 1
    an = view["analysis"]
    off = view["official"]["status"]
    by_track[tag(s, "track")][f"official={off}|assessment={an['assessment']}"] += 1
    required = [c for c in view["personal"]["checks"]
                if c["status"] == "fail" and c["details"].get("strength") == "required"]
    if (off == "blocked" or required) and not (an["suitability_score"] == 0 and an["assessment"] == "unfavorable"):
        gate_bad.append({"scenario": s["scenario_id"], "official": off, "score": an["suitability_score"]})
    score = an["suitability_score"]
    want = "unknown" if score is None else "favorable" if score >= 65 else "unfavorable" if score <= 35 else "neutral"
    if an["assessment"] != want:
        gate_bad.append({"scenario": s["scenario_id"], "score": score, "assessment": an["assessment"], "band": want})
    if tag(s, "track") == "valid":
        assessments[an["assessment"]] += 1
    if len(an.get("agent_results", [])) != 8 or any(
            not math.isclose(sum(r["probabilities"].values()), 1, abs_tol=1e-6) for r in an["agent_results"]):
        gate_bad.append({"scenario": s["scenario_id"], "problem": "agent_results"})
R["facts"]["service_360"] = {"outcomes": dict(outcome), "by_track": {k: dict(v) for k, v in by_track.items()},
                             "valid_track_assessments": dict(assessments)}
check("G1 all 300 valid + 60 edge scenarios are answered by the v2 service without an analysis failure",
      outcome.get("AnalysisError", 0) == 0 and sum(outcome.values()) == 360, dict(outcome))
check("G2 confirmed official / required-rule violations always give score 0 + unfavorable; score bands are consistent; "
      "eight normalised persona distributions every time", not gate_bad, gate_bad[:5])
check("G3 every 'official_violation' edge scenario is blocked by the deterministic checks",
      all(k.startswith("official=blocked") for k in by_track.get("official_violation", {})),
      dict(by_track.get("official_violation", {})))

# ------------------------------------------------------------------ H. demo presets, old vs new model, and latency
services = {"v2": service, "v1": TradeService(ModelAnalyzer("v1", ANALYZER["v1"].analyze))}
presets = preset_list()
table = {}
for p in presets:
    row = {}
    for k, svc in services.items():
        an = svc.analyze(p["trade_request"])["analysis"]
        row[k] = {"score": an["suitability_score"], "assessment": an["assessment"],
                  "most_lenient": max(an["agent_results"], key=lambda r: r["probabilities"]["accept"])["persona_id"],
                  "accept_range": [round(min(r["probabilities"]["accept"] for r in an["agent_results"]), 3),
                                   round(max(r["probabilities"]["accept"] for r in an["agent_results"]), 3)]}
    table[p["id"]] = row
R["facts"]["presets_v1_vs_v2"] = table
print(json.dumps(table, ensure_ascii=False, indent=1))
check("H1 both blocked presets stay at score 0 / unfavorable under v2",
      all(table[i]["v2"]["score"] == 0 and table[i]["v2"]["assessment"] == "unfavorable" for i in ("official", "rule_conflict")))
timing = {}
for k, svc in services.items():
    request = presets[0]["trade_request"]
    for _ in range(20):
        svc.analyze(request)
    samples = []
    for _ in range(200):
        started = time.perf_counter()
        svc.analyze(request)
        samples.append((time.perf_counter() - started) * 1000)
    timing[k] = {"median_ms": float(np.median(samples)), "p95_ms": float(np.percentile(samples, 95))}
R["facts"]["in_process_analyze_latency"] = timing
check("H2 v2 analysis stays interactive (in-process median under 25 ms)", timing["v2"]["median_ms"] < 25, timing)

failed = [c["name"] for c in R["checks"] if not c["ok"]]
R["summary"] = {"checks": len(R["checks"]), "failed": failed}
OUT.write_text(json.dumps(R, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
print(f"\n{len(R['checks']) - len(failed)} passed, {len(failed)} failed -> {OUT.relative_to(ROOT)}")
sys.exit(1 if failed else 0)
