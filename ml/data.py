"""Join Q4 labels to Q1 scenarios. Metadata never enters X."""
from collections import Counter
from contracts.validation import read_jsonl
from contracts import ContractError
from .features import FeatureExtractor, PERSONAS


def load_rows(scenarios_path, labels_path, *, allow_partial=False, extractor=None):
    extractor = extractor or FeatureExtractor()
    scenarios = list(read_jsonl(scenarios_path))
    ids = extractor.validator.validate_scenarios(scenarios)
    by_id = {s["scenario_id"]: s for s in scenarios}
    labels = list(read_jsonl(labels_path))
    keys = extractor.validator.validate_labels(labels, ids)
    selected = {sid for sid, _ in keys}
    if not selected or (not allow_partial and selected != ids):
        raise ContractError("labels must cover all supplied scenarios (or explicitly allow a pilot subset)")
    expected = {(sid, p) for sid in selected for p in PERSONAS}
    if keys != expected:
        raise ContractError("each selected scenario requires exactly P1 through P8")
    cache = {}
    for sid in sorted(selected):
        s = by_id[sid]
        if [t for t in s["tags"] if t.startswith("track=")] != ["track=valid"]:
            raise ContractError("Q5 training requires the Q1 valid track")
        cache[sid] = extractor.prepare(s, scenario=True)[0]
    rows = []
    for label in sorted(labels, key=lambda l: (l["scenario_id"], l["persona_id"])):
        sid = label["scenario_id"]
        rows.append({"scenario_id": sid, "group_id": by_id[sid]["group_id"],
                     "x": {"persona_id": label["persona_id"], **cache[sid]}, "y": label["decision"]})
    return rows
