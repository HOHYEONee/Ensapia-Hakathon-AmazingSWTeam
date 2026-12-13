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

Three pages are served by the same process:

| Path | Page |
| --- | --- |
| `/` | General mode: pick a partner, pick items, hear the buddy, decide |
| `/tech` | Technical demo mode: the same analysis opened up (profile, wishlist match, my-rule reading, checks, 8-persona model output, Bayesian weights, line choice, contract JSON) |
| `/classic` | The analysis dashboard from before the UX redesign (tag `v1.0-pre-ux-redesign`), unchanged |

Real-browser check against the running server (needs `pip install playwright`
and an installed Chromium or Edge; on Windows set LIVLY_BROWSER_CHANNEL=msedge,
or CHROMIUM_PATH to msedge.exe). It walks `/classic`, then `/` and `/tech` on a
desktop and a phone viewport:

```powershell
$env:LIVLY_TEST_URL = "http://127.0.0.1:8000"
$env:LIVLY_BROWSER_CHANNEL = "msedge"
.venv\Scripts\python tests/browser_release_smoke.py
```

Partner profiles come from `backend/demo_profiles.json` (synthetic demo
profiles; nothing is connected to the game). Another source can be plugged in
without a code change: `LIVLY_PROFILE_PROVIDER=package.module:callable`, where
the callable returns an object with `source`, `notice`, `viewer_id`,
`get(user_id)` and `all()` (see `backend/profiles.py`). A broken target stops
start-up; it never falls back to the demo profiles silently.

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

General mode (`/`), then the technical demo mode (`/tech`) in a second tab of
the same browser. The technical tab follows the general tab by itself.

1. `/`: point out the "시연용 합성 프로필" label. Choose 솜사탕구름: the my-rule
   and wishlist appear without typing anything.
2. Pick 아치에 피는 밤나팔꽃 나무 and 폭신폭신 꽃구름 나무. The buddy says one or
   two sentences (both are wishlist items). "조금 더 알려 줘" shows the rest.
3. Send the request. The buddy asks "이번 교환 구성은 마음에 드세요?"; answer
   "마음에 들어요!". Choose the partner's reply (demo only) and see the reaction.
4. "다른 교환 해 보기": pick 웨딩 룰렛 아이 and 비취덩굴 나무. The buddy says the
   required my-rule (same rarity) is not met, highlights that sentence, and
   leaves the decision to the player.
5. Back to the friend list, choose 새싹집사 (Hom level 8) and pick 스노우 캠프
   폼폼 and 소복이 쌓인 눈: an official condition blocks the request and the
   send button is disabled.
6. `/tech`: the same lines with the reason they were chosen; the raw profile,
   wishlist matching, my-rule clauses and structured rules, rule checks, the
   8-persona distribution, the weights before/after the answer, the contract
   JSON and the recorded TradeResult. The scenario buttons run the other cases
   (exception clause, unreadable my-rule, ambiguous wishlist name) through the
   same API. The my-rule playground parses any sentence.
7. `/classic` is the earlier dashboard, if the previous flow (presets, manual
   input, own-preference panel, reset) needs to be shown.

Earlier sequence (still valid on `/classic`): confirm the ML model badge, select
the similar-conditions preset, review the 8 persona views, choose the proposal
in the own-preference panel and confirm the weights and count change; reject
another eligible preset; select the official-block and mandatory-rule-block
presets (score gate, disabled feedback); reset the preference state.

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
- The general mode uses the same session cookie. Per browser session the
  server keeps the last 6 proposals in full (that is what `/tech` reads) and
  at most 128 such sessions. `/api/tech/*` only returns the caller's own
  session, the bundled synthetic profiles and the parse of a text the caller
  sent; it exposes no other visitor's data.
- All partner profiles are synthetic demo profiles and are labelled as such in
  the page and in the API (`source.connected_to_game: false`). No request is
  sent to the game or to any other player; the partner's reply in the general
  mode is chosen by the presenter, and inventories do not change after a
  completed trade.
- `/api/game/*` responses are built from a whitelist: no score, weight,
  probability or persona judgement leaves through them. Those are shown only
  in `/tech`, with the note that they are not a real acceptance probability
  and not a validated diagnosis of the player.

Verified on 2026-12-13 with the real v2 model on a local server: unit and
regression suites, all 360 stored scenarios through the service, API checks,
and a real-browser run on desktop and phone viewports in which the preference
buttons were seen to call POST /api/preferences and change the count and the
weights (logs, results and screenshots under qa/final/). Not verified on that
PC: `docker build` and the hosted URL. Check the browser CI on the exact
release tree before deployment.

UX redesign (branch `feature/game-native-trade-experience`), verified on
2026-12-13 with the real v2 model on a local server: both unit suites (88 + 85
tests; the 128 earlier tests pass unmodified) and
`tests/browser_release_smoke.py` in Edge, which walks `/classic`, `/` and
`/tech` on desktop and phone viewports with no console error (screenshots under
qa/ux-redesign/). Not verified on that PC: `node --check` of the new scripts
(no Node there; the scripts ran in the browser), `docker build`, and the hosted
URL. The 360-scenario run and the latency figures were measured before the
redesign; the model files, training code and contract schemas are unchanged.

No human validity or real acceptance probability is claimed. See
ml/EVALUATION.md for evaluation details.
