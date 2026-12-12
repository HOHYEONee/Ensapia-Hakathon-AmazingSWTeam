# Q5 model selection and personalization validation

**Status (2026-12-13).** The service now runs model **v2** (persona × feature interaction Logistic Regression, `models/model_v2_interaction.joblib`). Model **v1** (additive-persona Logistic Regression, `models/model.joblib`) is unchanged on disk and can be served again with `LIVLY_RELEASE_MODEL=v1`. The first three parts below (down to the exploratory comparison table) describe v1 as it was released and are kept as written; sections 4–9 describe the v2 decision, its numbers and its limits. Every number in this file measures how well a student model imitates **synthetic teacher labels**. None of them measures human behaviour or real acceptance.

- 300 scenarios, 270 groups, 2,400 synthetic labels.
- v1: Logistic Regression + near-constant removal selected by grouped development CV (macro F1 0.7294); 112 → 92 input columns (the 20 removed columns were constant).
- v1 holdout: accuracy 82.84%, macro F1 75.10%. These metrics measure synthetic teacher imitation only.
- Limited independent sample size and domain-oriented feature engineering may favor a simpler model; causality was not tested. The modular interface allows a different ML/DL model to be selected, retrained and calibrated when authorized real company data become available.

## Personalization

Use the frozen trained model and original holdout split, without tuning:

```
python -m ml.evaluate_personalization --model runs/q5-full/model.joblib --report runs/q5-full/report.json --scenarios scenarios/scenarios.jsonl --labels runs/full/synthetic_labels.jsonl --out runs/q5-full/personalization_report.json
```

55 held-out groups / 59 scenarios; exclude 7 scenarios with mandatory conflicts. Randomly partition groups into disjoint feedback and evaluation sets, provide 10 explicit binary synthetic decisions per persona, repeat 20 times (160 persona-split trials). Neither evaluation labels nor actual outcomes enter preference updates. Mean trial metrics:

| Metric | Uniform | Bayesian |
|---|---:|---:|
| Accuracy | 0.793123 | 0.794240 |
| Macro F1 | 0.711422 | 0.712705 |
| Balanced accuracy | 0.710599 | 0.712035 |
| Log loss | 0.572707 | 0.570488 |

Updates work but gains are small; some personas' log loss worsens. Repeated splits overlap; no independent significance or human acceptance improvement claim. The selected logistic model shares numeric coefficients across personas, with additive persona intercept shifts; explicit interactions are a future candidate. Do not tune on this holdout. No ambiguous trade status should automatically update a person's preferences. Explicit preference UI is integrated; see independent QA limitations below.

## Independent QA and exploratory model comparison (2026-12-13)

The original release model is unchanged. Independent QA reproduced the 82.84% accuracy and 75.10% macro F1 on synthetic labels. The original 55-group holdout is small (abstain in two scenarios); grouped bootstrap 95% CI for macro F1 was 52.0–89.4%. Persona ablation +4.68 percentage points on that holdout was not replicated in dev CV (−0.41 pp; holdout delta CI −3.3 to +13.0 pp). CatBoost performed better on accuracy/log loss in dev CV; LR was selected on macro F1, especially abstain recall. All 20 removed columns were constant in the training data, with no improvement in CV macro F1.

The original additive persona encoding represents shared numeric slopes plus persona-dependent intercepts. It cannot express persona-specific numeric slopes. Independent QA reproduced near-zero adaptation gains; mixture weights are not validated human preference identities. The UI labels them as experimental weights.

Exploratory comparison on the original 215 development groups only (1,928 rows, original five grouped folds; original holdout excluded from training and scoring). Imputation/scaling/selection inside fold. Interaction LR adds standardized numeric-by-persona products, with L2 regularization. Adaptation uses ten binary observations from separate validation-fold groups, ten repetitions per fold and eight simulated actors (400 trials/model, overlapping splits). These are exploratory dev results, not a new independent test.

| Model | OOF accuracy | OOF macro F1 | Minority decision recall | Adaptation accuracy before → after | Actor top-weight match |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original LR | 77.70% | 72.94% | 34.21% | 73.59% → 73.12% | 16.25% |
| Interaction LR C=0.1 | 80.76% | 72.07% | 65.26% | 73.71% → 75.55% | 31.25% |
| Interaction LR C=0.5 | 80.60% | 72.74% | 64.21% | 73.36% → 75.43% | 30.00% |
| Eight independent LRs | 79.36% | 69.10% | 64.21% | 72.00% → 74.19% | 28.50% |
| CatBoost | 83.51% | 59.85% | 45.26% | 75.47% → 76.24% | 37.00% |

Interaction C=0.1 improves the ability to reproduce scenario-dependent preferences and dev adaptation, at the cost of abstain F1 (0.636 → 0.537) and a small macro F1 drop. The adaptation experiment uses synthetic counterparty feedback, not the user-view extrapolation used by the UI. Repeated splits are not independent; no statistical significance or human performance claim.

The script and result file behind the table above were not handed over with the branch, so the table could not be audited line by line. Section 4 is an independent re-implementation (`ml/persona_experiment.py`); on the original folds it reproduces the three OOF columns of the "Original LR" and "Eight independent LRs" rows exactly (77.70 / 72.94 / 34.21 and 79.36 / 69.10 / 64.21) and those of the interaction rows to within about one percentage point (C=0.1: 80.55 / 72.42 / 64.21). The adaptation columns could not be matched in level without the original script (re-implementation: 75.50% → 75.39% for the original LR, 76.07% → 78.19% for interaction C=0.1), but direction and size of the effect agree. The decision in section 4 rests on the re-implementation, not on the table above.

## 4. Model decision for v2 (development data only)

**Why change the model at all.** v1 is `z(k,p) = w_k·x + b_(k,p)`: one set of slopes for everyone plus a per-persona constant. The gap between two personas is therefore the same on every trade (measured: the spread of that gap over all 300 scenarios is 1.7e-14). Consequences found in QA: only two personas could ever gain from feedback (an accept always raised P1 most), personalisation could not help even with a perfect oracle (+0.72 pp ceiling), and v1 reproduced only about a third of the labels where a persona disagrees with the majority.

**Candidate.** `z(k,p) = (w_k + v_(k,p))·x + b_(k,p)`: the v1 inputs plus, for each persona, the product of every standardised non-persona column with that persona's indicator (111 base columns + 103 × 8 = 935 columns, one multinomial Logistic Regression). L2 regularisation shrinks the persona deviations `v` toward the shared slopes, which is what a small data set needs. Imputation, scaling and column selection are fitted inside each training fold.

**Protocol.** `python -m ml.persona_experiment --labels runs/full/synthetic_labels.jsonl --out <file>`. The 55 holdout groups are reproduced only to be excluded; all fitting and scoring uses the 215 development groups (1,928 rows). Grouped 5-fold CV is repeated with five fold seeds (42–46; seed 42 is the original fold assignment). CatBoost was run with seed 42 only.

**Selection rule, written into the script before its first run.** (1) Guardrails against v1 on the same folds: accuracy not lower, log loss at most +0.02, macro F1 at most −0.02, abstain F1 at most −0.15. (2) Among candidates that pass, maximise *minority-decision recall*: recall on rows where the persona's label differs from the scenario's majority label (190 of 1,928 development rows). (3) Candidates within 0.01 are tied; prefer lower log loss, then the smaller C. (4) If nothing passes, keep v1.

Repeated grouped CV, mean of five seeds (standard deviation over seeds for the two main rows):

| Candidate | Accuracy | Macro F1 | Log loss | Abstain F1 | Minority recall | Accuracy on scenarios where personas disagree | Guardrails |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| v1 additive LR (C=0.5) | 77.96% ±0.58 | 71.64% ±2.27 | 0.530 | 0.589 ±0.065 | 32.21% ±2.32 | 61.40% | reference |
| Interaction C=0.05 | 80.51% | 69.23% | 0.446 | 0.455 | 60.21% | 70.78% | fails macro F1 |
| **Interaction C=0.1** | **80.56% ±0.49** | **70.46% ±1.68** | **0.475** | **0.492 ±0.057** | **62.32% ±3.03** | **71.19%** | **passes → selected** |
| Interaction C=0.2 | 80.28% | 70.73% | 0.529 | 0.505 | 62.53% | 70.78% | passes (tie; higher log loss) |
| Interaction C=0.5 | 80.18% | 70.82% | 0.648 | 0.510 | 63.37% | 70.93% | fails log loss |
| Eight separate LRs | 79.15% | 68.02% | 0.534 | 0.444 | 63.26% | 70.91% | not a candidate (no sharing) |
| CatBoost (seed 42 only) | 83.14% | 58.81% | 0.420 | 0.075 | 46.84% | 74.35% | fails macro F1 and abstain F1 |

How to read it:

- The interaction model roughly doubles minority-decision recall (32% → 62%) and raises accuracy on disagreement scenarios by about ten points, with lower log loss. That is the property the product needs: eight perspectives that actually differ by trade.
- It pays for this with the rare class: abstain F1 falls by about 0.10 and macro F1 by about 1.2 points. Both stay inside the guardrails that were fixed in advance, but they are real costs and the macro F1 difference is smaller than its own seed-to-seed spread.
- CatBoost has the best accuracy and log loss but almost never predicts abstain (F1 0.075), so the service's "unknown" gate would stop working. It is rejected for that reason, not because it is a weaker learner. With 1,928 rows and 67 abstain labels a linear model with hand-built features is competitive; whether a larger model wins with more data is a hypothesis this data cannot test.
- Persona-blind reference (same C=0.1, no persona columns): development OOF accuracy 78.22%, macro F1 73.67%, log loss 0.505. On macro F1 alone the persona-blind model is the best of all, because macro F1 is dominated by the abstain class. It cannot produce persona views or personalisation at all, so it is not a product candidate; it is listed so that nobody reads the persona inputs as a macro F1 gain. What the persona inputs buy is accuracy (+2.3 pp), log loss (−0.02) and minority-decision recall.

## 5. v2 as trained and bundled

```
python -m ml.train --labels runs/full/synthetic_labels.jsonl --out runs/q5-v2-interaction --feature-selection --model logistic_interaction --feature-mode low_variance
```

`--model` / `--feature-mode` pin the development-chosen configuration; without them the previous automatic rule (highest OOF macro F1) still applies and still picks v1. The estimator is fitted on the 215 development groups only. `models/model_v2_report.json` holds the aggregate report (no labels, no scenario rows). SHA-256 of `models/model_v2_interaction.joblib`: `065cdf3b6383af565de901f575a1a62227e57e96d960a67977e309356b5ae95e`. Refitting on the same machine reproduces the file's probabilities bit for bit.

Development OOF on the original folds (seed 42), from the training report:

| Model | Accuracy | Macro F1 | Balanced accuracy | Log loss | Abstain F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| v1 additive LR | 77.70% | 72.94% | 72.55% | 0.536 | 0.636 |
| **v2 interaction LR** | **80.55%** | **72.42%** | **71.02%** | **0.483** | **0.553** |
| Random forest | 75.16% | 50.42% | 50.95% | 0.603 | — |
| CatBoost | 83.14% | 58.81% | 58.48% | 0.420 | — |

**Holdout re-evaluation (not an independent test).** The 55 held-out groups (59 scenarios, 472 rows, 16 abstain rows from 2 scenarios) were already used to report v1, and the v1 numbers were known when v2 was designed. v2 was chosen on development data and scored on these groups once afterwards; the result was not used for any choice. It is still a re-used test set and must not be quoted as new independent validation.

| Holdout, 472 rows | v1 | v2 | v2 − v1 | 95% CI of the difference (2,000 group-bootstrap resamples) |
| --- | ---: | ---: | ---: | --- |
| Accuracy | 82.84% | 84.32% | +1.48 pp | −2.80 to +5.48 pp (includes 0) |
| Macro F1 | 75.10% | 74.89% | −0.22 pp | −4.68 to +4.71 pp (includes 0) |
| Balanced accuracy | 72.22% | 73.24% | +1.02 pp | — |
| Log loss | 0.495 | 0.391 | −0.105 | −0.183 to −0.034 (excludes 0) |
| Abstain F1 (16 rows) | 0.593 | 0.552 | −0.041 | — |
| Minority-decision recall (42 rows) | 30.95% | 57.14% | +26.2 pp | — |
| Accuracy on the 26 scenarios where personas disagree (208 rows) | 65.38% | 77.40% | +12.0 pp | — |
| Accuracy on the 33 unanimous scenarios (264 rows) | 96.59% | 89.77% | −6.8 pp | — |

What this supports and what it does not: the probability quality (log loss) is better with an interval that excludes zero; accuracy and macro F1 are statistically indistinguishable from v1 on 55 groups. v2 is clearly better where personas disagree and clearly worse where they all agree: it predicts a split in 30 scenarios (teacher: 26, both: 20), v1 in 10 (both: 9). v2 trades a little consensus accuracy for a lot of persona diversity. Macro F1 on this holdout still hangs on two abstain scenarios, exactly as for v1.

**Persona ablation for v2** (same algorithm without persona columns; for the interaction model this removes the persona intercepts and the persona slopes together): development OOF accuracy 80.55% vs 78.22%, log loss 0.483 vs 0.505, macro F1 72.42% vs 73.67%; holdout accuracy 84.32% vs 82.63%, log loss 0.391 vs 0.443, macro F1 74.89% vs 77.30%. Persona information improves accuracy and log loss in both evaluations and lowers macro F1 in both (abstain class, 67 development and 16 holdout rows). The earlier "+4.68 pp macro F1 from persona" statement for v1 is withdrawn: it did not replicate in development CV and its holdout interval included zero.

## 6. Personalisation with v2

Update rule: `w_i ∝ (0.95·w_i + 0.05/8) · max(0.02, L_i)^0.5`. Two things changed and were measured separately.

1. **Model structure** (v1 → v2): persona likelihoods now differ by trade.
2. **Likelihood** (`ml/personalization.py`, `CONDITION_ON_DECISION`): the panel offers only "I would / would not choose this", so the likelihood is now `P_i(d) / (P_i(accept) + P_i(reject))` instead of the raw three-class `P_i(d)`. The raw form lowers the weight of a persona that abstains more, whatever the person answers.

Development experiment (400 trials per arm: 5 folds × 10 repeats × 8 synthetic personas, ≤10 binary answers from separate groups, scored on the rest of the validation fold):

| Accuracy on the scored scenarios | General (uniform) | After 10 answers, raw likelihood | After 10 answers, conditional likelihood | Oracle (true persona known) | True persona has the largest weight (chance 12.5%) |
| --- | ---: | ---: | ---: | ---: | ---: |
| v1 additive | 75.50% | 75.39% (−0.11 pp) | 75.39% (−0.11 pp) | 75.30% | 16.3% / 15.5% |
| v2 interaction | 76.07% | 78.14% (+2.07 pp) | 78.19% (+2.12 pp) | 79.36% | 37.3% / 36.3% |

Same 2 × 2 on the re-used holdout with the protocol of `ml/evaluate_personalization.py` (160 trials: 20 repeats × 8 personas; ≤10 answers from half of the held-out groups, scored on the other half, mandatory-conflict scenarios excluded). The v1 / raw cell reproduces the previously published 79.31% → 79.42% exactly.

| Holdout protocol | General | After 10 answers | Change | Trials better / equal / worse | True persona on top |
| --- | ---: | ---: | ---: | ---: | ---: |
| v1, raw likelihood (as released before) | 79.31% | 79.42% | +0.11 pp | 3 / 157 / 0 | 20.0% |
| v1, conditional likelihood | 79.31% | 79.42% | +0.11 pp | 3 / 157 / 0 | 20.6% |
| v2, raw likelihood | 80.31% | 81.87% | +1.56 pp | 70 / 64 / 26 | 38.8% |
| **v2, conditional likelihood (deployed)** | **80.31%** | **81.68%** | **+1.36 pp** | **66 / 64 / 30** | **38.8%** |

- **Attribution.** Changing the model moves the personalisation gain by about +1.5 pp on the holdout protocol and +2.2 pp in development. Changing the likelihood moves it by −0.19 pp on the holdout protocol and +0.05 pp in development, i.e. by nothing measurable. The improvement comes from the model structure.
- **Why the conditional likelihood is deployed anyway.** It was decided on development evidence and on the argument above before the holdout protocol was run, and it was not revisited afterwards (doing so would be tuning on the holdout). Its measurable effect is on bias, not accuracy: with coin-flip answers on development scenarios the persona with the most abstain mass (P4) ends at weight 0.103 under the raw likelihood and at 0.129 under the conditional one (0.125 = no drift); the correlation between abstain mass and final weight goes from −0.25 to −0.02.
- **How many answers.** v2, conditional, holdout protocol: +0.35 pp after 1 answer, +0.86 after 2, +1.22 after 3, +1.28 after 5, +1.36 after 10, +2.33 after 15, +2.51 after 20. Log loss improves monotonically (−0.007 → −0.048). After 20 answers the true persona has the largest weight in 46% of trials.
- **Minority decisions.** Recall on rows where the acting persona disagrees with the majority: 39.6% general → 47.4% after 10 answers (oracle 64.0%); with v1 it stays at 41.0%.
- **Abstain.** Abstain recall on the scored halves is unchanged by personalisation (52.4% before and after).
- **Not uniform across personas.** Mean accuracy change after 10 answers: P2 +7.2 pp, P6 +5.0 pp, P3/P4/P5/P7/P8 between +0.2 and +0.9 pp, **P1 −4.4 pp**. 30 of 160 trials end worse than the general prediction. Personalisation is an average improvement, not a guarantee.
- **Identification is weak.** The true persona is on top in 39% of trials after ten answers. The weights are a way to mix eight synthetic viewpoints; they are not a diagnosis of a person, and the UI says so.

**The panel in the web UI is a further extrapolation.** It asks about the user's own choice, so the request is reversed and the user is scored as the evaluated party without a wishlist or rules. Only a handful of training scenarios look like that, and there are no labels for it, so its accuracy cannot be measured. What can be measured without labels (`qa/final/scripts/03_user_view_structure.py`, 265 non-conflicting scenario proposals): under v1 one accept raised P1 most on 265 of 265 proposals and one reject raised P2 or P1 on all of them; under v2 seven personas gain most from an accept on some proposal (largest share 31%) and all eight from a reject (largest share 31%). On the three demo presets that accept feedback, one accept still raises P1 most each time, while the order of the other seven weights differs by preset.

## 7. Limits that still hold

- Synthetic teacher only. 2,400 labels come from one LLM teacher playing eight written personas. The student imitates that teacher. No statement about real players follows.
- Small evaluation sets. 55 holdout groups; 16 holdout abstain rows from 2 scenarios; 42 holdout minority rows. Intervals are wide and the holdout has now been looked at for two models.
- Repeated-split experiments overlap; their trial counts are not independent samples and no significance is claimed from them.
- Probabilities are uncalibrated model outputs. The 0–100 score is `round(100·A/(A+R))` of the mixture, not an acceptance probability.
- Mandatory rules are enforced by deterministic checks outside the model (score 0, unfavorable). The model is never allowed to override them; all 360 stored scenarios pass through the service with that gate intact.
- Training-time vs serving-time dates, free-text rules that the teacher could read and the student cannot, and near-duplicate quantity variants across groups (QA findings F-10, F-11, F-18) are unchanged.

## 8. Replacing the model later

The service depends on one call, `analyze(trade_request) -> trade_analysis` (contracts v1.1), and on an artifact that carries its own feature list, class order, versions and provenance. `ml/models.py` holds the estimators behind one `fit(name, …)` / `probabilities(model, x)` pair, `ml/train.py` compares candidates on identical grouped folds, and `backend/release.py` pins each bundled file by SHA-256. A different learner (gradient boosting, a neural model, a calibrated ensemble) trained on authorised real data can be added as another candidate and another release entry without touching the web layer. Which family is best with real data is an open question; this project only shows that with 2,400 synthetic labels a regularised linear model with persona interactions is a reasonable choice.

## 9. Reproducing the numbers

```
python -m ml.persona_experiment --labels runs/full/synthetic_labels.jsonl --out qa/final/results/ml_persona_experiment.json
python -m ml.train --labels runs/full/synthetic_labels.jsonl --out runs/q5-v2-interaction --feature-selection --model logistic_interaction --feature-mode low_variance
python qa/final/scripts/01_ml_verification.py      # integrity, split, ordering, refit, holdout re-evaluation, personalisation 2 x 2
python qa/final/scripts/03_user_view_structure.py  # label-free structure of the own-view path
```

The synthetic label file (`runs/full/synthetic_labels.jsonl`) is not committed; the commands need it locally. Result files under `qa/final/results/` contain aggregates only.
