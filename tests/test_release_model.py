"""Deployment smoke test using the frozen real model (not a fixture)."""
from pathlib import Path
import unittest
import importlib.util

ROOT = Path(__file__).resolve().parent.parent
HAS_RUNTIME = all(importlib.util.find_spec(m) is not None for m in
                  ("numpy", "sklearn", "joblib", "fastapi", "httpx"))

@unittest.skipUnless(HAS_RUNTIME and (ROOT/"models/model.joblib").exists(), "release runtime/model missing")
class ReleaseTest(unittest.TestCase):
    def test_real_release(self):
        # Import in a subprocess so env changes do not affect other tests.
        import subprocess, sys
        code = """
from backend.release import app
from fastapi.testclient import TestClient
with TestClient(app) as client:
    assert client.get('/api/health').json()['mode']=='model'
    assert client.get('/api/meta').json()['explicit_preference_feedback']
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
        subprocess.run([sys.executable,"-c",code],cwd=ROOT,check=True,timeout=60)
