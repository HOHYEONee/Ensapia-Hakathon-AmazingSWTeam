"""Deployment smoke test using the frozen real models (not a fixture).

2026-12-13: the release now bundles two models. v2 (persona-interaction logistic regression)
is the default; v1 (the previous additive model) stays loadable for rollback. Both must start,
and an unknown or tampered model must stop start-up.
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import importlib.util

ROOT = Path(__file__).resolve().parent.parent
HAS_RUNTIME = all(importlib.util.find_spec(m) is not None for m in
                  ("numpy", "sklearn", "joblib", "fastapi", "httpx"))
CODE = """
import os
from backend.release import app, RELEASE
from fastapi.testclient import TestClient
expected = os.environ['EXPECT_RELEASE'], os.environ['EXPECT_NAME'], os.environ['EXPECT_VERSION']
with TestClient(app) as client:
    assert client.get('/api/health').json()=={'status':'ok','mode':'model'}
    meta=client.get('/api/meta').json()
    assert meta['explicit_preference_feedback']
    assert (meta['model']['release'], meta['model']['name'], meta['model']['version'])==expected, meta['model']
    assert RELEASE==expected[0]
    presets=client.get('/api/presets').json()['presets']
    assert len(presets)==6
    for preset in presets:
        res=client.post('/api/analyze',json=preset['trade_request'])
        assert res.status_code==200, res.text
        view=res.json()
        assert len(view['analysis']['agent_results'])==8
        p=view['personalization']
        if preset['id'] in ('official','rule_conflict'):
            assert view['analysis']['suitability_score']==0 and not p['eligible']
        if preset['id']=='similar':
            updated=client.post('/api/preferences',json={'token':p['token'],'decision':'accept'}).json()
            assert updated['updated'] and updated['observations']==1 and updated['weights']!=p['weights']
"""


def run(release, name, version, cwd=ROOT):
    env = {**os.environ, "EXPECT_RELEASE": release or "v2", "EXPECT_NAME": name, "EXPECT_VERSION": version}
    env.pop("LIVLY_RELEASE_MODEL", None)
    if release:
        env["LIVLY_RELEASE_MODEL"] = release
    # Import in a subprocess so env changes do not affect other tests.
    return subprocess.run([sys.executable, "-c", CODE], cwd=cwd, env=env, timeout=120,
                          capture_output=True, text=True)


@unittest.skipUnless(HAS_RUNTIME and (ROOT/"models/model.joblib").exists()
                     and (ROOT/"models/model_v2_interaction.joblib").exists(), "release runtime/model missing")
class ReleaseTest(unittest.TestCase):
    def test_default_release_is_v2(self):
        done = run(None, "logistic_interaction", "2.0.0")
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])

    def test_previous_model_still_loads_for_rollback(self):
        done = run("v1", "logistic", "1.0.0")
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])

    def test_unknown_release_fails_closed(self):
        done = run("v3", "x", "x")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("LIVLY_RELEASE_MODEL must be one of", done.stderr)

    def test_tampered_model_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            copy = Path(d)
            for name in ("backend", "ml", "contracts", "models", "frontend"):
                shutil.copytree(ROOT/name, copy/name, ignore=shutil.ignore_patterns("__pycache__", "tests"))
            for name in ("dataset/items.json", "dataset/schema.json", "agents/domain_knowledge.json", "agents/personas.json"):
                (copy/name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT/name, copy/name)
            target = copy/"models/model_v2_interaction.joblib"
            data = bytearray(target.read_bytes()); data[-1] ^= 1; target.write_bytes(bytes(data))
            done = run(None, "logistic_interaction", "2.0.0", cwd=copy)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("integrity check failed", done.stderr)
            (copy/"models/model.joblib").unlink()
            self.assertNotEqual(run("v1", "logistic", "1.0.0", cwd=copy).returncode, 0)
