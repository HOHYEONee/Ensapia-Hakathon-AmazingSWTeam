"""Deployment entrypoint: verify bundled weights, then require real ML.
No silent fallback to Mock. Run uvicorn backend.release:app with one worker.
"""
from hashlib import sha256
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "models/model.joblib"
EXPECTED = "ce2659b013a5a6563610c7818d01706d6e062ec9dd28fb48f9c0c1ecfea69140"

if sha256(MODEL.read_bytes()).hexdigest() != EXPECTED:
    raise RuntimeError("Bundled model integrity check failed")
os.environ["LIVLY_MODEL_PATH"] = str(MODEL)
os.environ["LIVLY_ANALYZER"] = "ml.inference:Analyzer"

from .app import app
if app.state.service.mode["kind"] != "model":
    raise RuntimeError("Release must use actual ML")
