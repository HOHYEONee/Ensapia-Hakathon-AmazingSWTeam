# Deployment / final demonstration

The release bundles two trained student models in models/ and serves v2
(models/model_v2_interaction.joblib, persona-interaction Logistic Regression)
by default. The release entrypoint checks the SHA-256 of the file it serves and
requires the real ML adapter; a missing file, a hash mismatch or an unknown
release name stops start-up (no fallback to Mock). No API key or LLM is needed.
Use a single worker because personalization is scoped to in-memory browser
sessions, not a persistent production account.

Rollback to the previous model without a code change: set the environment
variable `LIVLY_RELEASE_MODEL=v1` (models/model.joblib) and restart. `/api/meta`
reports which model is answering (`model.release`, `model.name`, `model.version`).

## Local (Windows PowerShell, Python 3.12)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r backend/requirements.txt -r ml/requirements-runtime.txt
.venv\Scripts\python -m uvicorn backend.release:app --host 127.0.0.1 --port 8000 --workers 1
```

Open http://127.0.0.1:8000. Confirm /api/health is {"status":"ok","mode":"model"}
and that /api/meta shows `"model":{"name":"logistic_interaction","version":"2.0.0","release":"v2",...}`.

Real-browser check against the running server (needs `pip install playwright`
and an installed Chromium or Edge; on Windows set CHROMIUM_PATH to msedge.exe):

```powershell
$env:LIVLY_TEST_URL = "http://127.0.0.1:8000"
.venv\Scripts\python tests/browser_release_smoke.py
```

## Docker

```
docker build -t livly-release .
docker run -p 7860:7860 livly-release                         # v2
docker run -p 7860:7860 -e LIVLY_RELEASE_MODEL=v1 livly-release   # previous model
```

The image was not built on the development PC used for the final check (no
Docker there). The same files and the same start command were rehearsed from a
copy of the Dockerfile's COPY list with a runtime-only virtual environment
(qa/final/scripts/06_deploy_mirror.py); the build itself is verified by the
GitHub Actions workflow `.github/workflows/q6-release.yml`.

## Render

Repository owner: merge the release PR (or choose the release branch for a
pre-merge preview). Use the render.yaml Blueprint or create a Python Web
Service with the same build/start commands and Python version. Free plan
may cold-start and lose session data on restart. Open the deployed URL once a
few minutes before a demonstration: it wakes the instance and caches the 33
character frames (6.4 MB; they are served with a one-day cache lifetime). Check
the actual deployed URL before submission. Never use a Mock demo in place of a real model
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

## Public-demo boundaries

- Preference state and the outcome history shown in the page belong to the
  browser session (HttpOnly, SameSite=strict cookie). Another visitor never
  sees them, even with the same trade ID. Sessions live in memory: 6 hours of
  inactivity or a restart clears them; at most 256 sessions, and sessions
  without feedback are dropped first.
- Responses carry a Content-Security-Policy (same-origin scripts only),
  X-Frame-Options, X-Content-Type-Options and Referrer-Policy; request bodies
  over 256 KB are refused.
- There is no login, no rate limiting and no persistent storage. The server
  keeps the last 500 outcome events in memory for the optional result sink.
  Treat the deployment as a demonstration, not as a production service.

Verified on 2026-12-13 with the real v2 model on a local server: unit and
regression suites, all 360 stored scenarios through the service, API checks,
and a real-browser run on desktop and phone viewports in which the preference
buttons were seen to call POST /api/preferences and change the count and the
weights (logs, results and screenshots under qa/final/). Not verified on that
PC: `docker build` and the hosted URL. Check the browser CI on the exact
release tree before deployment.
No human validity or real acceptance probability is claimed. See
ml/EVALUATION.md for evaluation details.
