"""Deployment rehearsal without Docker (this PC has none).

    python qa/final/scripts/06_deploy_mirror.py <python of a venv holding only the runtime requirements> <empty work dir>

1. Copies exactly what the Dockerfile COPYs into <work dir>/app (nothing else from the repository).
2. Starts `uvicorn backend.release:app` there with the runtime-only interpreter (no catboost, no test
   dependencies), once with the default release and once with LIVLY_RELEASE_MODEL=v1.
3. Checks health, model identity, the page, every preset, and one preference update over HTTP.

This rehearses the image contents and the start command. It does NOT prove that `docker build`
succeeds or that python:3.12-slim behaves the same; that part is left to GitHub Actions.
"""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[3]
RUNTIME_PY, WORK = sys.argv[1], Path(sys.argv[2])
OUT = ROOT / "qa/final/results/06_deploy_mirror.json"
R = {"checks": [], "facts": {}}


def check(name, ok, detail=None):
    R["checks"].append({"name": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + ("" if detail is None else " :: " + json.dumps(detail, ensure_ascii=False, default=str)[:500]), flush=True)


def call(url, body=None, cookie=None):
    request = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json", **({"Cookie": cookie} if cookie else {})})
    with urllib.request.urlopen(request, timeout=20) as response:
        raw = response.read()
        return response.status, response.headers, raw


# ---------------------------------------------------------------- 1. mirror the Dockerfile COPY lines
dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
app_dir = WORK / "app"
if app_dir.exists():
    sys.exit(f"{app_dir} already exists; give an empty work directory")
copied = []
for line in dockerfile.splitlines():
    if not line.startswith("COPY "):
        continue
    *sources, target = line.split()[1:]
    for source in sources:
        src = ROOT / source
        dst = app_dir / (target.rstrip("/") + "/" + src.name if target.endswith("/") else target)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "tests"), dirs_exist_ok=True)   # .dockerignore: **/__pycache__, backend/tests
        else:
            shutil.copy2(src, dst)
        copied.append(source)
R["facts"]["dockerfile_copy_sources"] = sorted(set(copied))
models = sorted(p.name for p in (app_dir / "models").iterdir())
check("the image would contain both model files and the model report", {"model.joblib", "model_v2_interaction.joblib", "model_v2_report.json"} <= set(models), models)
leaked = [p.as_posix() for p in app_dir.rglob("*") if p.is_file() and re.search(r"synthetic_labels|\.env$|qa/|runs/", p.relative_to(app_dir).as_posix())]
check("no synthetic labels, QA artefacts, run outputs or .env files are in the image contents", not leaked, leaked[:5])
packages = subprocess.run([RUNTIME_PY, "-m", "pip", "list", "--format=json"], capture_output=True, text=True, check=True).stdout
installed = {p["name"].lower(): p["version"] for p in json.loads(packages)}
R["facts"]["runtime_packages"] = {k: installed.get(k) for k in ("numpy", "scipy", "scikit-learn", "joblib", "fastapi", "starlette", "uvicorn", "jsonschema")}
check("the runtime interpreter has the pinned ML versions and no catboost / playwright",
      installed.get("scikit-learn") == "1.8.0" and installed.get("numpy") == "2.3.5" and "catboost" not in installed and "playwright" not in installed,
      R["facts"]["runtime_packages"])
cmd = re.search(r'CMD \["sh", "-c", "(.+)"\]', dockerfile).group(1)
R["facts"]["dockerfile_cmd"] = cmd
check("the Dockerfile and render.yaml both start backend.release:app with one worker",
      "backend.release:app" in cmd and "--workers 1" in cmd
      and "backend.release:app" in (ROOT / "render.yaml").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 2. boot with the runtime-only interpreter
def boot(release, port):
    env = {k: v for k, v in os.environ.items() if not k.startswith("LIVLY_") and k != "PYTHONPATH"}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", OMP_NUM_THREADS="1")
    if release:
        env["LIVLY_RELEASE_MODEL"] = release
    log = open(WORK / f"server_{release or 'default'}.log", "w", encoding="utf-8")
    started = time.perf_counter()
    process = subprocess.Popen([RUNTIME_PY, "-m", "uvicorn", "backend.release:app", "--host", "127.0.0.1", "--port", str(port), "--workers", "1"],
                               cwd=app_dir, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    try:
        health = None
        for _ in range(120):
            try:
                health = json.loads(call(base + "/api/health")[2])
                break
            except Exception:
                if process.poll() is not None:
                    break
                time.sleep(0.25)
        ready = round(time.perf_counter() - started, 2)
        if health is None:
            return {"started": False, "exit_code": process.poll()}
        meta = json.loads(call(base + "/api/meta")[2])
        page_status, page_headers, page = call(base + "/")
        presets = json.loads(call(base + "/api/presets")[2])["presets"]
        scores, cookie, token = {}, None, None
        for preset in presets:
            status, headers, raw = call(base + "/api/analyze", preset["trade_request"], cookie)
            view = json.loads(raw)
            scores[preset["id"]] = view["analysis"]["suitability_score"]
            cookie = cookie or headers.get("set-cookie", "").split(";")[0]
            if preset["id"] == "similar":
                token = view["personalization"]["token"]
        _, _, raw = call(base + "/api/analyze", presets[0]["trade_request"], cookie)
        token = json.loads(raw)["personalization"]["token"]
        feedback = json.loads(call(base + "/api/preferences", {"token": token, "decision": "accept"}, cookie)[2])
        return {"started": True, "ready_seconds": ready, "health": health, "model": meta["model"], "page_status": page_status,
                "page_bytes": len(page), "csp": bool(page_headers.get("content-security-policy")), "preset_scores": scores,
                "feedback": {"updated": feedback["updated"], "observations": feedback["observations"]}}
    finally:
        process.terminate()          # only the server this script started
        process.wait(timeout=20)
        log.close()


default = boot(None, 8771)
R["facts"]["default_release"] = default
check("default release boots from the mirrored files with the runtime-only interpreter: health ok/model, v2 model, page served",
      default.get("started") and default["health"] == {"status": "ok", "mode": "model"} and default["model"]["release"] == "v2"
      and default["model"]["name"] == "logistic_interaction" and default["page_status"] == 200 and default["csp"], default)
check("default release answers all six presets and accepts one preference update",
      default.get("started") and len(default["preset_scores"]) == 6 and default["preset_scores"]["official"] == 0
      and default["preset_scores"]["rule_conflict"] == 0 and default["feedback"] == {"updated": True, "observations": 1},
      default.get("preset_scores"))
rollback = boot("v1", 8772)
R["facts"]["rollback_release"] = rollback
check("LIVLY_RELEASE_MODEL=v1 boots the previous model from the same files (rollback path)",
      rollback.get("started") and rollback["model"]["release"] == "v1" and rollback["model"]["name"] == "logistic"
      and rollback["preset_scores"] == {"similar": 87, "wish_gap": 98, "tree_rule": 47, "rule_conflict": 0, "unknown": 62, "official": 0},
      rollback.get("preset_scores"))
verified = json.loads((ROOT / "qa/final/results/01_ml_verification.json").read_text(encoding="utf-8"))["facts"]["presets_v1_vs_v2"]
check("the runtime-only server gives the same preset scores as the training environment",
      default.get("started") and default["preset_scores"] == {k: v["v2"]["score"] for k, v in verified.items()}, default.get("preset_scores"))
bad = boot("v3", 8773)
check("an unknown LIVLY_RELEASE_MODEL stops start-up instead of falling back", not bad.get("started") and bad.get("exit_code") not in (None, 0), bad)

failed = [c["name"] for c in R["checks"] if not c["ok"]]
R["summary"] = {"checks": len(R["checks"]), "failed": failed,
                "not_verified_here": ["docker build", "python:3.12-slim base image", "the hosted platform (Render) itself"]}
OUT.write_text(json.dumps(R, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print(f"\n{len(R['checks']) - len(failed)} passed, {len(failed)} failed -> {OUT.relative_to(ROOT)}")
sys.exit(1 if failed else 0)
