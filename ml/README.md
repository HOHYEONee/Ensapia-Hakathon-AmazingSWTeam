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

Phase 3: contract-compatible inference, factual explanation and actor-aware
personalization. No real model result is claimed until Q4 labels are supplied.

Tests: `py -m unittest discover -s tests -v` with ML dependencies installed.
