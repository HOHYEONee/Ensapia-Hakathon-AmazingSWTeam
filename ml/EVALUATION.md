# Q5 model selection and personalization validation

- 300 scenarios, 270 groups, 2,400 synthetic labels.
- Logistic Regression + near-constant removal selected by grouped development CV (macro F1 0.7294); 112 → 92 input columns.
- Holdout: accuracy 82.84%, macro F1 75.10%. These metrics measure synthetic teacher imitation only.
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

Interaction C=0.1 improves the ability to reproduce scenario-dependent preferences and dev adaptation, at the cost of abstain F1 (0.636 → 0.537) and a small macro F1 drop. The frozen release model stays unchanged until a separate decision and new independent evaluation. The adaptation experiment uses synthetic counterparty feedback, not the user-view extrapolation used by the UI. Repeated splits are not independent; no statistical significance or human performance claim.
