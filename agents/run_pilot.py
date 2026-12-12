"""Run up to 20 Q1 normal pilot scenarios with an explicit JSON-capable chat API."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from contracts import read_jsonl
from .evaluator import PersonaEvaluator, ROOT


class ChatTransport:
    """Minimal OpenAI-compatible chat-completions JSON mode transport."""
    def __init__(self, endpoint, model, api_key, *, timeout=120):
        parsed = urlsplit(endpoint)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("endpoint must be an explicit HTTPS URL")
        if not model or not api_key:
            raise ValueError("model and API key are required")
        self.endpoint, self.model, self._key = endpoint, model, api_key
        self.timeout, self.usage = timeout, []

    def __call__(self, system, payload):
        body = {"model": self.model, "messages": [
            {"role": "system", "content": system}, {"role": "user", "content": payload}],
            "response_format": {"type": "json_object"}}
        request = Request(self.endpoint, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                          headers={"Authorization": "Bearer " + self._key,
                                   "Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                data = json.load(response)
        except HTTPError as exc:
            raise RuntimeError(f"model endpoint returned HTTP {exc.code}") from None
        self.usage.append({"model": data.get("model"), "usage": data.get("usage")})
        choice = data["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise RuntimeError("model output incomplete or filtered")
        message = choice["message"]
        if message.get("refusal") or not isinstance(message.get("content"), str):
            raise RuntimeError("model refused or returned no text")
        return message["content"]


def _write_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def run_pilot(complete, *, source, output_dir, model, limit=20):
    if not 1 <= limit <= 20:
        raise ValueError("pilot limit must be between 1 and 20")
    source = Path(source)
    raw = list(read_jsonl(source))
    if len(raw) < limit:
        raise ValueError("not enough input scenarios")
    scenarios = raw[:limit]
    evaluator = PersonaEvaluator(complete)
    evaluator.validator.validate_scenarios(scenarios)
    for scenario in scenarios:
        evaluator.build_context(scenario)
        if "track=valid" not in scenario["tags"]:
            raise ValueError("pilot requires explicit valid track")
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=False)
    manifest = {"model": model, "source_sha256": sha256(source.read_bytes()).hexdigest(),
                "versions": evaluator.versions, "scenario_ids": [r["scenario_id"] for r in scenarios],
                "started_at": datetime.now(timezone.utc).isoformat(), "status": "running",
                "completed_scenarios": 0, "labels": 0}
    _write_json(out / "run.json", manifest)
    rows = []
    try:
        for scenario in scenarios:
            labels = evaluator.evaluate(scenario)
            updated = rows + labels
            target = out / "synthetic_labels.jsonl"
            temp = target.with_suffix(".tmp")
            temp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in updated), encoding="utf-8")
            temp.replace(target)
            rows = updated
            manifest.update(completed_scenarios=len(rows)//8, labels=len(rows))
            _write_json(out / "run.json", manifest)
        manifest["status"] = "completed"
    except Exception as exc:
        manifest.update(status="failed", error_type=type(exc).__name__,
                        failed_scenario=scenario["scenario_id"])
        raise
    finally:
        manifest["finished_at"] = datetime.now(timezone.utc).isoformat()
        manifest["usage"] = getattr(complete, "usage", [])
        _write_json(out / "run.json", manifest)
        by_persona = {f"P{i}": dict(Counter(r["decision"] for r in rows if r["persona_id"] == f"P{i}"))
                      for i in range(1,9)}
        groups = [rows[i:i+8] for i in range(0,len(rows),8)]
        _write_json(out / "pilot_report.json", {
            "completed_scenarios": len(groups), "labels": len(rows), "by_persona": by_persona,
            "unanimous_scenarios": sum(len({r["decision"] for r in g}) == 1 for g in groups),
            "disagreement_scenarios": sum(len({r["decision"] for r in g}) > 1 for g in groups),
            "note": "Synthetic judgments; distribution is not actual trade accuracy."})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--endpoint", required=True, help="HTTPS chat/completions URL for selected provider")
    parser.add_argument("--source", type=Path, default=ROOT/"scenarios/sample_scenarios.jsonl")
    parser.add_argument("--out", type=Path, required=True, help="new local output directory")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    key = os.environ.get("LIVLY_LLM_API_KEY")
    if not key:
        parser.error("set LIVLY_LLM_API_KEY in your local environment")
    transport = ChatTransport(args.endpoint, args.model, key)
    rows = run_pilot(transport, source=args.source, output_dir=args.out, model=args.model, limit=args.limit)
    print(f"Pilot completed: {len(rows)} synthetic labels -> {args.out}")


if __name__ == "__main__":
    main()
