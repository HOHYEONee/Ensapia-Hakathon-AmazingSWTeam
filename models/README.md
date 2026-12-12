# Frozen demonstration models

Two trained students are bundled. Both are real models trained on the 2,400 synthetic teacher labels (fitted on the 215 development groups only), not fixtures. `backend/release.py` verifies the SHA-256 of the one it serves and refuses to start on a mismatch.

| Release | File | Model | Version | SHA-256 |
| --- | --- | --- | --- | --- |
| **v2 (default)** | `model_v2_interaction.joblib` | Logistic Regression with persona × feature interactions, C=0.1, low-variance selector (112 → 92 raw columns → 935 model columns) | model 2.0.0, features 1.0.0 | `065cdf3b6383af565de901f575a1a62227e57e96d960a67977e309356b5ae95e` |
| v1 (rollback) | `model.joblib` | Logistic Regression with additive persona intercepts, C=0.5, same selector | model 1.0.0, features 1.0.0 | `ce2659b013a5a6563610c7818d01706d6e062ec9dd28fb48f9c0c1ecfea69140` |

Serve the previous model with `LIVLY_RELEASE_MODEL=v1` (environment variable; no code change). `model.joblib` is byte-identical to the file released before v2 existed.

`model_v2_report.json` is the aggregate training report for v2 (selection record, development CV, holdout re-evaluation, persona ablation, provenance). It contains no labels and no scenario rows.

Synthetic-label imitation metrics, not human acceptance accuracy. The holdout is the same 55 groups for both models, so the v2 column is a re-evaluation on a re-used test set, not a new independent validation:

| | v1 | v2 |
| --- | ---: | ---: |
| Development CV accuracy / macro F1 (original folds) | 77.70% / 72.94% | 80.55% / 72.42% |
| Holdout accuracy / macro F1 | 82.84% / 75.10% | 84.32% / 74.89% |
| Holdout log loss | 0.495 | 0.391 |
| Holdout recall on persona decisions that differ from the majority (42 rows) | 30.95% | 57.14% |

## v1 as originally described

This is the actual Logistic Regression student trained on 2,400 synthetic teacher labels, not a fixture. It uses a fold-local low-variance selector (112 → 92 raw columns) followed by imputation, scaling and classification. Independent grouped holdout: accuracy 82.84%, macro F1 75.10%; these are synthetic-label imitation metrics, not human acceptance accuracy.

SHA-256: ce2659b013a5a6563610c7818d01706d6e062ec9dd28fb48f9c0c1ecfea69140

Only load these trusted team-generated binaries (joblib files execute code when loaded). No raw synthetic labels, user data or API keys are bundled. See ml/EVALUATION.md for the protocol and limitations.
