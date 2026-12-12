"""Q5 grouped model selection; final holdout never participates in model choice."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import platform
import tempfile
import os

import joblib
import numpy as np
import sklearn
from sklearn.metrics import confusion_matrix, f1_score
from sklearn.model_selection import StratifiedGroupKFold

from .data import load_rows
from .features import FeatureExtractor, VERSION as FEATURE_VERSION, PERSONAS
from .models import (CLASSES, CANDIDATES, MODEL_VERSION, feature_names, matrix, fit, probabilities)

from .selection import MODES

ROOT = Path(__file__).resolve().parent.parent
SEED = 42


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def catalog_fingerprint(items):
    # Stable across Windows LF/CRLF and equivalent JSON formatting.
    return sha256(json.dumps(items, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def class_counts(y):
    counts = Counter(y)
    return {c: int(counts[c]) for c in CLASSES}


def group_split(y, groups, seed=SEED):
    n = len(set(groups))
    if n < 5:
        raise ValueError("at least five independent groups are required")
    if len(set(y)) < 2:
        raise ValueError("at least two decision classes are required")
    # Prefer a split that retains every observed class in training, then maximizes
    # test class coverage and approaches 20% of groups. This is stratification,
    # not model selection: no predictions or metrics have been computed.
    candidates = list(StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=seed)
                      .split(np.zeros(len(y)), y, groups))
    all_classes = set(y)
    def rank(pair):
        tr, te = pair
        return (len(all_classes-set(y[tr])), -len(set(y[te])),
                abs(len(set(groups[te]))/n-0.2))
    train, test = min(candidates, key=rank)
    if set(y[train]) != all_classes:
        raise ValueError("could not preserve every observed class in development groups")
    if set(groups[train]) & set(groups[test]):
        raise AssertionError("group leakage in holdout")
    return train, test


def cv_splits(y, groups, seed=SEED):
    n = min(5, len(set(groups)))
    if n < 2:
        raise ValueError("insufficient development groups")
    folds = list(StratifiedGroupKFold(n_splits=n, shuffle=True, random_state=seed)
                 .split(np.zeros(len(y)), y, groups))
    for tr, va in folds:
        if set(groups[tr]) & set(groups[va]):
            raise AssertionError("group leakage in CV")
    return folds


def metrics(y, p, personas=None):
    pred = np.array(CLASSES)[p.argmax(axis=1)]
    present = [c for c in CLASSES if c in set(y)]
    cm = confusion_matrix(y, pred, labels=CLASSES)
    lookup = {c:i for i,c in enumerate(CLASSES)}
    truth_prob = np.array([p[i,lookup[v]] for i,v in enumerate(y)])
    result = {"rows": len(y), "support": class_counts(y), "macro_f1": float(
        f1_score(y, pred, labels=present, average="macro", zero_division=0)),
        "balanced_accuracy": float(np.mean([cm[i,i]/cm[i].sum()
                                           for i in range(len(CLASSES)) if cm[i].sum()])),
        "accuracy": float(np.mean(y == pred)),
        "log_loss": float(-np.log(np.clip(truth_prob, 1e-15, 1)).mean()),
        "confusion_matrix": cm.tolist(), "class_order": list(CLASSES),
        "f1_by_class": {c: (float(f1_score(y,pred,labels=[c],average="macro",zero_division=0))
                            if c in present else None) for c in CLASSES}}
    if personas is not None:
        result["by_persona"] = {p_id: metrics(y[personas==p_id],p[personas==p_id])
                                for p_id in PERSONAS if np.any(personas==p_id)}
    return result


def evaluate_cv(name, x, y, folds, seed, *, quick=False, selection="full", persona_count=8):
    oof = np.zeros((len(y),len(CLASSES)))
    coverage = np.zeros(len(y), dtype=int)
    details = []
    for i,(tr,va) in enumerate(folds):
        model = fit(name,x[tr],y[tr],seed+i,quick=quick,selection=selection,persona_count=persona_count)
        oof[va] = probabilities(model,x[va])
        coverage[va] += 1
        details.append({"fold":i+1,"train_support":class_counts(y[tr]),
                        "validation_support":class_counts(y[va]),
                        "unlearned_classes":[c for c in CLASSES if c not in set(y[tr])],
                        "selected_columns":int(len(model.steps[0][1].indices_)) if selection!="full" and hasattr(model,"steps") else x.shape[1],
                        "metrics":metrics(y[va],oof[va])})
    if not np.all(coverage==1):
        raise AssertionError("OOF coverage is not exactly once")
    return {"oof":metrics(y,oof),"folds":details}


AUTO_RULE = "highest pooled OOF macro F1, then lowest OOF log loss (development folds only)"


def train_rows(rows, seed=SEED, *, quick=False, selection_modes=("full",), model_name=None, feature_mode=None):
    """model_name/feature_mode pin a choice that was made on development data elsewhere
    (see ml/persona_experiment.py). The holdout is scored once, after the choice."""
    if model_name is not None and model_name not in CANDIDATES:
        raise ValueError(f"unknown model: {model_name}")
    if feature_mode is not None and feature_mode not in selection_modes:
        raise ValueError("pinned feature mode must be one of the evaluated modes")
    xs = [r["x"] for r in rows]
    y = np.array([r["y"] for r in rows])
    groups = np.array([r["group_id"] for r in rows])
    personas = np.array([r["x"]["persona_id"] for r in rows])
    if not set(y) <= set(CLASSES):
        raise ValueError("unknown label")
    dev,test = group_split(y,groups,seed)
    folds = cv_splits(y[dev],groups[dev],seed)
    names = feature_names(xs[0])
    x = matrix(xs,names)
    # Same grouped folds for every combination; selectors fit on fold training data only.
    experiments = {mode:{name:evaluate_cv(name,x[dev],y[dev],folds,seed,quick=quick,selection=mode)
                         for name in CANDIDATES} for mode in selection_modes}
    mode,winner = min(((mode,name) for mode in selection_modes for name in CANDIDATES
                       if model_name in (None,name) and feature_mode in (None,mode)),
                     key=lambda pair:(-experiments[pair[0]][pair[1]]["oof"]["macro_f1"],
                                      experiments[pair[0]][pair[1]]["oof"]["log_loss"]))
    scores=experiments[mode]
    model=fit(winner,x[dev],y[dev],seed,quick=quick,selection=mode)
    selected_columns=[names[i] for i in model.steps[0][1].indices_] if mode!="full" else names
    test_metrics=metrics(y[test],probabilities(model,x[test]),personas[test])
    no_names=feature_names(xs[0],include_persona=False)
    no_x=matrix(xs,no_names)
    no_cv=evaluate_cv(winner,no_x[dev],y[dev],folds,seed,quick=quick,selection=mode,persona_count=0)
    no_model=fit(winner,no_x[dev],y[dev],seed,quick=quick,selection=mode,persona_count=0)
    no_test=metrics(y[test],probabilities(no_model,no_x[test]),personas[test])
    report = {"seed":seed,"rows":len(rows),"scenario_count":len({r["scenario_id"] for r in rows}),
              "group_count":len(set(groups)),"label_support":class_counts(y),
              "label_group_support":{c:len(set(groups[y==c])) for c in CLASSES},
              "split":{"dev_rows":len(dev),"test_rows":len(test),
                       "dev_groups":sorted(set(groups[dev])),"test_groups":sorted(set(groups[test])),
                       "dev_support":class_counts(y[dev]),"test_support":class_counts(y[test]),
                       "cv_groups":[{"train":sorted(set(groups[dev][tr])),
                                     "validation":sorted(set(groups[dev][va]))} for tr,va in folds]},
              "cv":scores,"feature_selection_experiments":experiments,"selected_model":winner,
              "selection":{"policy":"automatic" if model_name is None and feature_mode is None else "pinned",
                           "automatic_rule":AUTO_RULE,"pinned_model":model_name,"pinned_feature_mode":feature_mode,
                           "note":("Chosen by the automatic rule." if model_name is None and feature_mode is None else
                                   "Pinned from the development-only comparison in ml/persona_experiment.py; "
                                   "the holdout below was scored once after that choice and is a re-used test set, "
                                   "not a new independent validation.")},
              "selected_feature_mode":mode,"selected_feature_columns":selected_columns,"holdout":test_metrics,
              "persona_ablation":{"model":winner,"without_persona_cv":no_cv,"without_persona_holdout":no_test,
                                   "holdout_macro_f1_delta":test_metrics["macro_f1"]-no_test["macro_f1"]},
              "feature_columns":names,
              "limitations":["Metrics measure imitation of synthetic teacher labels, not human accuracy.",
                             "Group holdout separates proposal combinations, not individual catalog items.",
                             "Macro F1 and balanced accuracy average only classes present in evaluation truth; inspect support.",
                             "Class distributions are uncalibrated model outputs, not actual acceptance probabilities.",
                             "The saved estimator uses development groups only; held-out labels never fit it.",
                             "Persona ablation measures predictive contribution on these synthetic labels only.",
                             "For logistic_interaction the ablation removes persona intercepts and persona slopes together."]}
    artifact = {"model":model,"model_name":winner,"columns":names,"feature_selection":mode,
                "selection_policy":report["selection"]["policy"],
                "feature_version":FEATURE_VERSION,"model_version":MODEL_VERSION,
                "classes":list(CLASSES),"trained_classes":[str(c) for c in model.classes_],
                "sklearn_version":sklearn.__version__}
    return artifact,report


def _write(path, write):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as fp:
        tmp = Path(fp.name)
    try:
        write(tmp)
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scenarios",type=Path,default=ROOT/"scenarios/scenarios.jsonl")
    p.add_argument("--labels",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--pilot",action="store_true",help="permit a complete 8-persona subset; not a final model")
    p.add_argument("--seed",type=int,default=SEED)
    p.add_argument("--feature-selection",action="store_true",help="compare all four fold-local feature sets")
    p.add_argument("--model",choices=CANDIDATES,help="pin the estimator chosen on development data (default: automatic rule)")
    p.add_argument("--feature-mode",choices=MODES,help="pin the fold-local feature mode (default: automatic rule)")
    args = p.parse_args(argv)
    args.out.mkdir(parents=True,exist_ok=True)
    if any((args.out/name).exists() for name in ("model.joblib","report.json")):
        p.error("output already exists; use a new output directory")
    ex = FeatureExtractor()
    rows = load_rows(args.scenarios,args.labels,allow_partial=args.pilot,extractor=ex)
    if not args.pilot and len(rows)!=2400:
        p.error("final mode requires 300 scenarios and 2400 labels; use --pilot for subsets")
    modes = MODES if args.feature_selection else (args.feature_mode or "full",)
    artifact,report = train_rows(rows,args.seed,selection_modes=modes,model_name=args.model,feature_mode=args.feature_mode)
    import catboost
    provenance = {"mode":"pilot" if args.pilot else "full",
                  "scenario_sha256":digest(args.scenarios),"labels_sha256":digest(args.labels),
                  "catalog_fingerprint":catalog_fingerprint(ex.validator.items),
                  "feature_version":FEATURE_VERSION,"model_version":MODEL_VERSION,
                  "versions":{"python":platform.python_version(),"numpy":np.__version__,
                              "sklearn":sklearn.__version__,"catboost":catboost.__version__,"joblib":joblib.__version__}}
    artifact["provenance"] = provenance
    report["provenance"] = provenance
    _write(args.out/"model.joblib",lambda path:joblib.dump(artifact,path,compress=3))
    report["model_sha256"] = digest(args.out/"model.joblib")
    _write(args.out/"report.json",lambda path:path.write_text(
        json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8"))
    print(json.dumps({"selected_model":report["selected_model"],"label_support":report["label_support"],
                      "selected_feature_mode":report["selected_feature_mode"],
                      "selected_feature_count":len(report["selected_feature_columns"]),
                      "cv_macro_f1":{mode:{k:v["oof"]["macro_f1"] for k,v in scores.items()} for mode,scores in report["feature_selection_experiments"].items()},
                      "holdout":{k:report["holdout"][k] for k in ("macro_f1","balanced_accuracy","log_loss","support")},
                      "persona_ablation_delta":report["persona_ablation"]["holdout_macro_f1_delta"],
                      "output":str(args.out)},ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
