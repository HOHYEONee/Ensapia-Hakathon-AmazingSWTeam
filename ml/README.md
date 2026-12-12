# Q5 — Persona-conditioned student model (phase 1)

`FeatureExtractor.extract(TradeRequest, persona_id)` is the same deterministic
mapping as `extract(TradeScenario, persona_id, scenario=True)`. All quantities
are counterparty-oriented: receives = requester give; gives = requester receive.
Only persona_id is categorical; the rest are numeric or None. Quantity-weighted
counts, demand statistics and signed contrasts preserve rarity categories
without assigning arbitrary SR/R/N values. None is unknown, not zero. Means
over known items include a coverage feature; wish totals require full coverage.
No item IDs, labels, teacher reasons, tags, profile_origin or group IDs in X.
Structured personal rules are evaluated from inputs independently of teacher
labels. Confirmed required conflicts are available separately to the future
inference layer. Official feasibility belongs to the service gate, not the
student. History counts do not establish who made a decision.

`ml.data.load_rows(scenarios_path, labels_path)` validates both contracts and
joins the exact 8 personas per scenario. `allow_partial=True` explicitly permits
a pilot subset, still requiring all 8 per selected scenario. Output metadata
contains scenario_id and group_id separately; group-aware splits must use the
latter. Only valid-track scenarios are for training. Edge tracks are supported
by the feature extractor for inference, not training.

## Training (phase 2)

From the repo root, with Python 3.11/3.12:

```powershell
py -m pip install -r ml/requirements.txt
py -m ml.train --labels runs/opus20/synthetic_labels.jsonl --pilot --out runs/q5-pilot
py -m ml.train --labels runs/full/synthetic_labels.jsonl --out runs/q5-full
```

Use the real Q4 output file, not the fixtures in mocks/. Pilot mode permits a
subset, full mode requires all 300 scenarios × 8 personas. Do not reuse an
output directory. Outputs: model.joblib, report.json. Both remain under the
gitignored runs/ tree. Do not load untrusted joblib files.

The fixed 5-way stratified group holdout selects about 20% of groups before
fitting; the development pool uses grouped 5-fold OOF evaluation (fewer folds
if necessary). All 8 persona rows and direction-reversed proposals stay in the
same group. Median imputation/scaling are fitted inside each fold; CatBoost uses
native numeric missing values. All models use fixed persona one-hot features
and no identifier leakage. Select by pooled OOF macro F1, then OOF log loss.
Report the winner's untouched holdout, class support and per-persona metrics.
Compare the same winning algorithm without persona features on identical
splits. No holdout-driven tuning or refit on test labels. A class absent from a
training fold receives probability zero; inspect support, especially abstain.
Metrics refer only to synthetic labels, not real acceptance or human accuracy.

## Inference and personalization (phase 3)

Once trained, start the existing Q6 backend:

```powershell
$env:LIVLY_MODEL_PATH = (Resolve-Path runs/q5-full/model.joblib).Path
$env:LIVLY_ANALYZER = "ml.inference:Analyzer"
py -m uvicorn backend.app:app --port 8000
```

Install both ML and backend requirements in the same interpreter. Analyzer loads
the trusted artifact once, checks feature/model versions, class order, sklearn
version and catalog fingerprint, and returns validated TradeAnalysis v1.1.
Pilot/fixture artifacts are rejected by default. Use only trusted local joblib.
Per-persona class probabilities are synthetic teacher-imitation outputs, not
calibrated real probabilities. Score uses round(100*A/(A+R)); >=50% abstain
or no A/R means unknown. Mandatory personal conflict overrides the aggregate;
Q6 applies the separate official eligibility gate. Confidence remains low.
Facts come from inputs, not model-generated rationales or SHAP attribution.

Personalization: PreferenceState(scope_id, actor, is_simulated) starts uniform.
The caller owns state per actor/session (no global user state); explicit
accept/reject feedback updates the prior via 0.95 retention, 0.5 likelihood
temperature and 0.02 floor. These are heuristic defaults, not fitted parameters.
Duplicate trade feedback is ignored. Real and simulated feedback are separate.
Use Analyzer.observe_event(event,state,scope_id=...) only after the caller
provides explicit decision_actor, decision and trustworthy scope; blocked
analyses are ignored. Legacy Q6 result events lack these fields, so cannot
automatically personalize. The direct observe method is for an explicit,
already eligibility-checked decision; it checks personal conflicts but not
official game eligibility. Analyzer.analyze_personalized returns an additional
actor-specific view. A user's own decision reverses the request direction and
drops the original counterparty's rules/history. It does not reweight the
default counterparty view. User extrapolation is unvalidated. Q6 must connect
the actor/session UI before claiming live personalization.

Tests: `py -m unittest discover -s tests -v` with ML dependencies installed.

## Model 2.0.0: persona × feature interactions (2026-12-13)

`logistic_interaction` is a fourth candidate in `ml/models.py`. `PersonaInteraction`
keeps the v1 inputs (imputed, standardised, with missing indicators) and appends,
for each persona, the product of every non-persona column with that persona's
0/1 indicator, so one multinomial Logistic Regression learns shared slopes plus
L2-shrunk persona deviations: z(k,p) = (w_k + v_(k,p))·x + b_(k,p). The persona
block must be the last `persona_count` columns and one-hot; anything else raises.

```powershell
# development-only comparison and the pre-declared selection rule (holdout excluded)
py -m ml.persona_experiment --labels runs/full/synthetic_labels.jsonl --out runs/persona_experiment.json
# train the chosen configuration; without --model the automatic macro-F1 rule still applies
py -m ml.train --labels runs/full/synthetic_labels.jsonl --out runs/q5-v2-interaction --feature-selection --model logistic_interaction --feature-mode low_variance
```

`--model` / `--feature-mode` pin a choice made on development data; the report
records `selection.policy = "pinned"` and says that the holdout is a re-used
test set. `ml/inference.py` loads artifacts whose `model_version` is in
`COMPATIBLE_MODEL_VERSIONS` ("1.0.0", "2.0.0"), so the v1 file still loads.
The bundled files and their hashes are listed in `models/README.md`; the
evidence for the choice is in `ml/EVALUATION.md` sections 4–6.

Feedback likelihood: `ml.personalization.decision_likelihood` now conditions on
a decision having been made, P(d) / (P(accept) + P(reject)), because the panel
only offers accept or reject (`CONDITION_ON_DECISION`). Pass
`condition_on_decision=False` to `bayesian_update` for the previous behaviour.

## Feature selection experiment

Run full training with `--feature-selection` to compare all 12 model/feature
combinations on the same development folds before opening the holdout.
The four modes are full, near-constant removal (mode frequency >=99.5%,
including missingness), correlation pruning (abs Pearson >=0.98 with identical
missingness), and RF importance (top 32 numeric features after near-constant
removal). All preserve persona columns; ablation excludes those columns.
Each selector is fitted only on fold training data and persisted inside the
winning pipeline. The reported selected columns are from the development fit.
The original feature vector is still supplied at inference; selection happens
inside the estimator. These thresholds are fixed experiment defaults.

The submitted trained artifact was produced with the pinned ML dependencies
below; use the same versions when loading it. The explicit SelectedModel
wrapper avoids CatBoost incompatibility with recent sklearn Pipeline tags.

## Explicit preference UI

The Q6 analysis page includes a separate own-preference panel only when a compatible Analyzer is attached. Explicit 'I would choose / would not choose' feedback updates the reversed actor view, not the counterparty analysis. The browser receives an opaque HttpOnly SameSite cookie; server memory separates reported and demo modes. Only passed official checks with no confirmed mandatory conflicts are eligible. Repeated directional proposals are deduplicated. Sessions expire after six hours of inactivity or server restart; maximum 256 sessions and 200 observations per mode. This is single-process MVP state, not production account persistence. No automatic learning from ambiguous TradeResult status. Weights are mixture weights, not trade probabilities. Own wishlist is not collected in the current UI. User-side adaptation remains an unvalidated extrapolation from synthetic counterparty training.
