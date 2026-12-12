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

Updates work but gains are small; some personas' log loss worsens. Repeated splits overlap; no independent significance or human acceptance improvement claim. The selected logistic model shares numeric coefficients across personas, with additive persona intercept shifts; explicit interactions are a future candidate. Do not tune on this holdout. No ambiguous trade status should automatically update a person's preferences. UI integration still pending.
