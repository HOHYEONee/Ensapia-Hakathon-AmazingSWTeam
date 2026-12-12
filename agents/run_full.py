"""Q4: extend the verified 20-scenario pilot to all 300 normal scenarios."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import os

from contracts import read_jsonl
from .evaluator import PersonaEvaluator, ROOT, PERSONA_IDS
from .run_pilot import ClaudeCLITransport, MODELS, _write_json

MODEL = MODELS["opus"]
EFFORT = "medium"
TOTAL = 300
PILOT = 20


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def validate_records(records, scenarios, evaluator):
    if not isinstance(records, list) or len(records) > len(scenarios):
        raise ValueError("invalid checkpoint length")
    rows = []
    for record, scenario in zip(records, scenarios):
        sid = scenario["scenario_id"]
        labels = record["labels"]
        if record["scenario_id"] != sid or len(labels) != 8:
            raise ValueError("checkpoint must contain complete ordered scenario groups")
        if {r["persona_id"] for r in labels} != PERSONA_IDS or any(r["scenario_id"] != sid for r in labels):
            raise ValueError("invalid scenario/persona group")
        required = {r["id"] for r in (scenario["engine_request"].get("counterparty") or {}).get("rules") or []
                    if r["strength"] == "required"}
        for row in labels:
            conflicts = row["rule_conflicts"]
            if not set(conflicts) <= required or (conflicts and row["decision"] != "reject"):
                raise ValueError("invalid required rule conflict")
            if set(row["positive_factors"]) & set(row["negative_factors"]):
                raise ValueError("overlapping factors")
        usage = record["usage"]
        if (not isinstance(usage, dict) or usage.get("reported_models") != [MODEL]
                or usage.get("requested_model") != MODEL or usage.get("effort") != EFFORT):
            raise ValueError("unexpected model or effort in checkpoint")
        rows.extend(labels)
    evaluator.validator.validate_labels(rows, {s["scenario_id"] for s in scenarios})
    return rows


def seed_records(pilot_dir, sample, scenarios, evaluator):
    meta = read_json(pilot_dir / "run.json")
    labels = list(read_jsonl(pilot_dir / "synthetic_labels.jsonl"))
    prefix = list(read_jsonl(sample))
    ids = [s["scenario_id"] for s in scenarios[:PILOT]]
    if prefix != scenarios[:PILOT]:
        raise ValueError("pilot input is not the exact first 20 normal scenarios")
    if (meta.get("status") != "completed" or meta.get("model") != MODEL
            or meta.get("effort") != EFFORT or meta.get("transport") != "claude_code_cli"
            or meta.get("source_sha256") != digest(sample) or meta.get("versions") != evaluator.versions
            or meta.get("scenario_ids") != ids or meta.get("completed_scenarios") != PILOT
            or meta.get("labels") != PILOT * 8 or len(labels) != PILOT * 8
            or len(meta.get("usage", [])) != PILOT):
        raise ValueError("pilot model, input, policy hashes, counts or status do not match")
    records = [{"scenario_id": sid, "labels": labels[i*8:(i+1)*8], "usage": meta["usage"][i]}
               for i, sid in enumerate(ids)]
    validate_records(records, scenarios, evaluator)
    return records


def export(out, state, status, error=None):
    records = state["records"]
    rows = [r for record in records for r in record["labels"]]
    target = out / "synthetic_labels.jsonl"
    temp = target.with_suffix(".tmp")
    temp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    temp.replace(target)
    report = {"completed_scenarios": len(records), "labels": len(rows),
              "by_persona": {p: dict(Counter(r["decision"] for r in rows if r["persona_id"] == p))
                             for p in sorted(PERSONA_IDS)},
              "unanimous_scenarios": sum(len({r["decision"] for r in g["labels"]}) == 1 for g in records),
              "disagreement_scenarios": sum(len({r["decision"] for r in g["labels"]}) > 1 for g in records),
              "decision_counts": dict(Counter(r["decision"] for r in rows)),
              "note": "Synthetic judgments; distribution is not actual trade accuracy."}
    _write_json(out / "label_report.json", report)
    meta = {**state["identity"], "started_at": state["started_at"], "updated_at": now(),
            "status": status, "completed_scenarios": len(records), "labels": len(rows),
            "reused_pilot_scenarios": PILOT, "new_scenarios": len(records)-PILOT,
            "usage": [r["usage"] for r in records],
            "labels_sha256": digest(target)}
    if error:
        meta["error_type"] = error
    _write_json(out / "run.json", meta)
    return rows


def run_full(complete, *, source, sample, pilot_dir, output_dir, max_new=None):
    if max_new is not None and max_new < 1:
        raise ValueError("max_new must be positive")
    source, sample, pilot_dir, out = map(Path, (source, sample, pilot_dir, output_dir))
    if out.resolve() == pilot_dir.resolve():
        raise ValueError("output must not overwrite pilot")
    scenarios = list(read_jsonl(source))
    if len(scenarios) != TOTAL:
        raise ValueError("expected exactly 300 normal scenarios")
    evaluator = PersonaEvaluator(complete)
    evaluator.validator.validate_scenarios(scenarios)
    for scenario in scenarios:
        if [t for t in scenario["tags"] if t.startswith("track=")] != ["track=valid"]:
            raise ValueError("Q4 accepts only explicit normal track")
        evaluator.build_context(scenario)
    seeds = seed_records(pilot_dir, sample, scenarios, evaluator)
    identity = {"model": MODEL, "effort": EFFORT, "transport": "claude_code_cli",
                "source_sha256": digest(source), "versions": evaluator.versions,
                "scenario_ids": [s["scenario_id"] for s in scenarios],
                "pilot_source_sha256": digest(sample),
                "pilot_labels_sha256": digest(pilot_dir / "synthetic_labels.jsonl"),
                "pilot_run_sha256": digest(pilot_dir / "run.json")}
    out.mkdir(parents=True, exist_ok=True)
    lock = out / ".running"
    # Refuse simultaneous writers. A hard kill leaves a lock; remove only
    # after confirming no other generator is running.
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise RuntimeError("output locked; do not run multiple generators") from None
    with os.fdopen(fd, "w") as f:
        f.write(str(os.getpid()))
    try:
        checkpoint = out / "checkpoint.json"
        if checkpoint.exists():
            state = read_json(checkpoint)
            if state.get("identity") != identity or state["records"][:PILOT] != seeds:
                raise ValueError("checkpoint input/model/pilot mismatch; refusing resume")
            validate_records(state["records"], scenarios, evaluator)
        else:
            if any(p != lock for p in out.iterdir()):
                raise ValueError("output directory contains unrelated files; choose a new path")
            state = {"identity": identity, "started_at": now(), "records": seeds}
            _write_json(checkpoint, state)
        records = state["records"]
        start = len(records)
        end = TOTAL if max_new is None else min(TOTAL, start + max_new)
        print(f"Resuming at {start}/{TOTAL}; {end-start} new calls", flush=True)
        try:
            for scenario in scenarios[start:end]:
                before = len(complete.usage)
                labels = evaluator.evaluate(scenario)
                if len(complete.usage) != before + 1:
                    raise RuntimeError("missing per-scenario CLI usage")
                record = {"scenario_id": scenario["scenario_id"], "labels": labels,
                          "usage": complete.usage[-1]}
                # The single atomic checkpoint is the source of truth for
                # both labels and usage; no separate files need reconciliation.
                validate_records([record], [scenario], evaluator)
                updated = {**state, "records": records + [record]}
                _write_json(checkpoint, updated)
                state = updated
                records = state["records"]
                print(f"[{len(records)}/{TOTAL}] {scenario['scenario_id']}: 8 labels saved", flush=True)
        except (Exception, KeyboardInterrupt) as exc:
            # Re-read authoritative state even if interrupted just after replace.
            state = read_json(checkpoint)
            export(out, state, "interrupted" if isinstance(exc, KeyboardInterrupt) else "failed",
                   type(exc).__name__)
            raise
        rows = validate_records(state["records"], scenarios, evaluator)
        status = "completed" if len(rows) == TOTAL * 8 else "paused"
        return export(out, state, status)
    finally:
        lock.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", type=Path, default=Path("runs/opus20"))
    parser.add_argument("--out", type=Path, default=Path("runs/full"))
    parser.add_argument("--max-new", type=int, default=None,
                        help="optional maximum number of new calls in this invocation")
    parser.add_argument("--claude", default="claude")
    args = parser.parse_args()
    transport = ClaudeCLITransport("opus", effort=EFFORT, executable=args.claude)
    rows = run_full(transport, source=ROOT/"scenarios/scenarios.jsonl",
                    sample=ROOT/"scenarios/sample_scenarios.jsonl",
                    pilot_dir=args.pilot, output_dir=args.out, max_new=args.max_new)
    print(f"Saved {len(rows)}/{TOTAL*8} labels -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
