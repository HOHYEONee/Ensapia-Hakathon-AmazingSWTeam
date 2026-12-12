"""What the preference panel actually updates on: the REVERSED ("what would I do?") request.

The UI asks the user about their own choice, so ml.inference reverses the proposal and scores the
user as the evaluated actor (reverse_for_user). The model was trained on counterparty views with
wishlist / my-rule inputs; the reversed request has none of them, so this is an extrapolation.
This script measures, without labels, how the eight persona outputs behave on that path for every
stored scenario proposal and for the six demo presets, under both bundled models.

    python qa/final/scripts/03_user_view_structure.py

No holdout labels are read. Nothing here is an accuracy claim.
"""
from collections import Counter
from pathlib import Path
import json
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "qa/final/results/03_user_view_structure.json"

from backend.presets import preset_list  # noqa: E402
from backend.release import RELEASES  # noqa: E402
from contracts.validation import read_jsonl  # noqa: E402
from ml.features import PERSONAS  # noqa: E402
from ml.inference import Analyzer, reverse_for_user  # noqa: E402
from ml.personalization import bayesian_update, uniform  # noqa: E402


def as_request(s):
    r = {k: v for k, v in s.items() if k not in ("scenario_id", "group_id", "tags", "is_synthetic")}
    r["trade_id"] = s["scenario_id"]
    return r


def describe(analyzer, requests, *, reverse):
    top, gain = Counter(), {"accept": Counter(), "reject": Counter()}
    spread, abstain, rankings, used, skipped = [], [], set(), 0, 0
    for request in requests:
        _, original_conflicts, _ = analyzer._predict(request)
        view = reverse_for_user(request) if reverse else request
        _, conflicts, rows = analyzer._predict(view)
        if original_conflicts or conflicts:          # the service refuses feedback on these
            skipped += 1
            continue
        used += 1
        accept = np.array([rows[p]["accept"] for p in PERSONAS])
        top[PERSONAS[int(accept.argmax())]] += 1
        spread.append(float(np.ptp(accept)))
        abstain.append(float(np.mean([rows[p]["abstain"] for p in PERSONAS])))
        rankings.add(tuple(np.argsort(-accept)))
        for decision in gain:
            w = bayesian_update(uniform(), rows, decision)
            gain[decision][PERSONAS[int(np.argmax(w))]] += 1
    return {"proposals_used": used, "proposals_excluded_for_mandatory_conflict": skipped,
            "most_lenient_persona": {p: top.get(p, 0) for p in PERSONAS},
            "gains_most_from_one_accept": {p: gain["accept"].get(p, 0) for p in PERSONAS},
            "gains_most_from_one_reject": {p: gain["reject"].get(p, 0) for p in PERSONAS},
            "largest_share_accept": max(gain["accept"].values()) / max(1, used),
            "largest_share_reject": max(gain["reject"].values()) / max(1, used),
            "distinct_persona_rankings": len(rankings),
            "mean_accept_probability_spread": float(np.mean(spread)),
            "mean_abstain_probability": float(np.mean(abstain))}


scenarios = [as_request(s) for s in read_jsonl(ROOT / "scenarios/scenarios.jsonl")]
presets = [p["trade_request"] for p in preset_list()]
R = {"note": "Label-free structure of the eight persona outputs. 'counterparty_view' is the trained direction; "
             "'user_view' is the reversed request that the preference panel updates on.", "models": {}}
for release, spec in RELEASES.items():
    analyzer = Analyzer(ROOT / spec["path"])
    R["models"][release] = {
        "scenarios_counterparty_view": describe(analyzer, scenarios, reverse=False),
        "scenarios_user_view": describe(analyzer, scenarios, reverse=True),
        "presets_user_view": describe(analyzer, presets, reverse=True)}
    for name, d in R["models"][release].items():
        print(release, name, "used", d["proposals_used"], "| accept gain", d["gains_most_from_one_accept"],
              "| reject gain", d["gains_most_from_one_reject"], "| spread", round(d["mean_accept_probability_spread"], 3),
              "| rankings", d["distinct_persona_rankings"], "| abstain", round(d["mean_abstain_probability"], 3))
v1, v2 = R["models"]["v1"]["scenarios_user_view"], R["models"]["v2"]["scenarios_user_view"]
R["checks"] = [
    {"name": "v1, own view: one accept always raises the same persona most (the structural limit found in QA)",
     "ok": v1["largest_share_accept"] == 1.0},
    {"name": "v2, own view: at least six personas gain most from an accept on some proposal, none on more than half",
     "ok": sum(n > 0 for n in v2["gains_most_from_one_accept"].values()) >= 6 and v2["largest_share_accept"] < 0.5},
    {"name": "v2, own view: at least six personas gain most from a reject on some proposal, none on more than half",
     "ok": sum(n > 0 for n in v2["gains_most_from_one_reject"].values()) >= 6 and v2["largest_share_reject"] < 0.5},
]
for c in R["checks"]:
    print(("PASS " if c["ok"] else "FAIL ") + c["name"])
OUT.write_text(json.dumps(R, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print("->", OUT.relative_to(ROOT))
sys.exit(0 if all(c["ok"] for c in R["checks"]) else 1)
