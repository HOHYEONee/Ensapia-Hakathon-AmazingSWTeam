# Frozen demonstration model

This is the actual Logistic Regression student trained on 2,400 synthetic teacher labels, not a fixture. It uses a fold-local low-variance selector (112 → 92 raw columns) followed by imputation, scaling and classification. Independent grouped holdout: accuracy 82.84%, macro F1 75.10%; these are synthetic-label imitation metrics, not human acceptance accuracy.

SHA-256: ce2659b013a5a6563610c7818d01706d6e062ec9dd28fb48f9c0c1ecfea69140

Only load this trusted team-generated binary. No raw synthetic labels, user data or API keys are bundled. See ml/EVALUATION.md for the protocol and limitations.
