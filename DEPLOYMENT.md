# Deployment / final demonstration

The release includes the trained student model in models/model.joblib. The
release entrypoint checks its hash and requires the real ML adapter; no API
key or LLM is needed. Use a single worker because personalization is scoped
to in-memory browser sessions, not a persistent production account.

## Local (Windows PowerShell, Python 3.12)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r backend/requirements.txt -r ml/requirements-runtime.txt
.venv\Scripts\python -m uvicorn backend.release:app --host 127.0.0.1 --port 8000 --workers 1
```

Open http://127.0.0.1:8000. Confirm /api/health is {"status":"ok","mode":"model"}.

## Render

Repository owner: merge the release PR (or choose the release branch for a
pre-merge preview). Use the render.yaml Blueprint or create a Python Web
Service with the same build/start commands and Python version. Free plan
may cold-start and lose session data on restart. Check the actual deployed
URL before submission. Never use a Mock demo in place of a real model
without clearly labeling it.

## Demo sequence

1. Confirm ML model badge; select the similar-conditions preset.
2. Review the item comparison and 8 persona views. Explicitly choose the
   proposal in the own-preference panel; confirm weights and count change.
3. Select another eligible preset, reject it, confirm retained weights and
   count; record a simulated completed trade independently.
4. Select official-block and mandatory-rule-block presets: score gate and
   disabled feedback; unknown information remains unknown.
5. Reset preference state. New browser context starts with uniform weights.

API smoke verified using the real trained model and all six presets on a
local server. Public deployment remains required. Independent browser QA found and reproduced the original preference-button defect; this patch fixes it. Check the new browser CI on the exact release tree before deployment.
No human validity or real acceptance probability is claimed. See
ml/EVALUATION.md for evaluation details.
