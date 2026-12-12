"""Deployment entrypoint: verify bundled weights, then require real ML.
No silent fallback to Mock. Run uvicorn backend.release:app with one worker.

Two frozen models are bundled. LIVLY_RELEASE_MODEL picks one (default: v2):

    v2  models/model_v2_interaction.joblib  persona x feature interaction logistic regression (model 2.0.0)
    v1  models/model.joblib                 additive-persona logistic regression (model 1.0.0), kept for rollback

An unknown value, a missing file or a hash mismatch stops start-up.
"""
from hashlib import sha256
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parent.parent
RELEASES = {
    "v2": {"path": "models/model_v2_interaction.joblib",
           "sha256": "065cdf3b6383af565de901f575a1a62227e57e96d960a67977e309356b5ae95e"},
    "v1": {"path": "models/model.joblib",
           "sha256": "ce2659b013a5a6563610c7818d01706d6e062ec9dd28fb48f9c0c1ecfea69140"},
}
DEFAULT_RELEASE = "v2"
ENV = "LIVLY_RELEASE_MODEL"

RELEASE = os.environ.get(ENV, "").strip() or DEFAULT_RELEASE
if RELEASE not in RELEASES:
    raise RuntimeError(f"{ENV} must be one of {sorted(RELEASES)}")
MODEL = ROOT / RELEASES[RELEASE]["path"]
EXPECTED = RELEASES[RELEASE]["sha256"]

if sha256(MODEL.read_bytes()).hexdigest() != EXPECTED:
    raise RuntimeError("Bundled model integrity check failed")
os.environ["LIVLY_MODEL_PATH"] = str(MODEL)
os.environ["LIVLY_ANALYZER"] = "ml.inference:Analyzer"

from .app import app
if app.state.service.mode["kind"] != "model":
    raise RuntimeError("Release must use actual ML")
app.state.service.analyzer.model.update(release=RELEASE, sha256=EXPECTED)
