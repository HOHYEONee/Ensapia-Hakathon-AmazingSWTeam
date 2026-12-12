"""Evaluate Q1 pilot scenarios through a logged-in Claude Code CLI."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from contracts import read_jsonl
from .evaluator import PersonaEvaluator, ROOT


MODELS = {
    "opus": "claude-opus-5-5",
    "sonnet": "claude-sonnet-5-5",
    "fable": "claude-fable-5-2",
    "haiku": "claude-haiku-5-5",
}
AUTH_OVERRIDES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
                  "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK",
                  "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY")


class ClaudeCLITransport:
    """One fresh, tool-free CLI invocation per scenario; no SDK or API key."""
    def __init__(self, model="opus", *, effort="medium", executable="claude", timeout=300):
        self.model = MODELS.get(model, model)
        if self.model not in MODELS.values():
            raise ValueError("choose one of the pinned Claude models")
        if effort not in ("low", "medium", "high"):
            raise ValueError("effort must be low, medium or high")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.effort, self.timeout, self.usage = effort, timeout, []
        self.executable = shutil.which(executable)
        if not self.executable:
            raise RuntimeError("Claude Code executable not found; install and log in first")
        if os.name == "nt" and Path(self.executable).suffix.lower() != ".exe":
            raise RuntimeError("use the native claude.exe installation on Windows")

    def __call__(self, system, payload):
        env = os.environ.copy()
        conflicts = [name for name in AUTH_OVERRIDES if env.get(name)]
        if conflicts:
            raise RuntimeError("external authentication/provider overrides present: " + ", ".join(conflicts))
        # Native executable + argument list avoids PowerShell 5.1's empty
        # argument and quoting problems. Prompt data travels via UTF-8 stdin.
        args = [self.executable, "-p", "--model", self.model, "--effort", self.effort,
                "--output-format", "json", "--tools", "", "--strict-mcp-config",
                "--disallowedTools", "*", "--no-chrome", "--disable-slash-commands",
                "--no-session-persistence", "--max-turns", "1",
                "--append-system-prompt", system]
        try:
            with tempfile.TemporaryDirectory(prefix="livly-q2-") as work:
                proc = subprocess.run(args, input=payload, encoding="utf-8",
                                      capture_output=True, cwd=work, env=env,
                                      timeout=self.timeout, check=False, shell=False)
        except subprocess.TimeoutExpired:
            raise RuntimeError("Claude CLI timed out; no automatic retry") from None
        if proc.returncode != 0:
            raise RuntimeError(f"Claude CLI exited with code {proc.returncode}; check login, limits and policy")
        try:
            result = json.loads(proc.stdout)
        except (ValueError, TypeError):
            raise RuntimeError("Claude CLI did not return a JSON result envelope") from None
        if not isinstance(result, dict):
            raise RuntimeError("invalid Claude CLI envelope")
        usage = result.get("usage") or {}
        models = result.get("modelUsage") or {}
        self.usage.append({
            "requested_model": self.model, "effort": self.effort,
            "reported_models": sorted(models),
            "usage": {key: usage.get(key) for key in ("input_tokens", "output_tokens",
                        "cache_creation_input_tokens", "cache_read_input_tokens")},
            "estimated_cost_usd": result.get("total_cost_usd"),
            "duration_ms": result.get("duration_ms"),
            "duration_api_ms": result.get("duration_api_ms"),
        })
        if (result.get("type") != "result" or result.get("subtype") != "success"
                or result.get("is_error") is not False):
            raise RuntimeError("Claude CLI reported failure; check account limits and policy")
        if set(models) != {self.model}:
            raise RuntimeError("Claude CLI did not report exactly the requested model")
        if any((usage.get("server_tool_use") or {}).values()):
            raise RuntimeError("unexpected server tool use; discard output")
        if result.get("permission_denials") or result.get("num_turns") != 1:
            raise RuntimeError("unexpected tool attempt or multiple turns; discard output")
        answer = result.get("result")
        if not isinstance(answer, str):
            raise RuntimeError("Claude CLI returned no text judgment")
        return answer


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
    manifest = {"model": model, "effort": getattr(complete, "effort", None) if isinstance(complete, ClaudeCLITransport) else None,
                "transport": "claude_code_cli" if isinstance(complete, ClaudeCLITransport) else "injected",
                "source_sha256": sha256(source.read_bytes()).hexdigest(),
                "versions": evaluator.versions, "scenario_ids": [r["scenario_id"] for r in scenarios],
                "started_at": datetime.now(timezone.utc).isoformat(), "status": "running",
                "completed_scenarios": 0, "labels": 0}
    _write_json(out / "run.json", manifest)
    rows = []
    try:
        for index, scenario in enumerate(scenarios, 1):
            labels = evaluator.evaluate(scenario)
            updated = rows + labels
            target = out / "synthetic_labels.jsonl"
            temp = target.with_suffix(".tmp")
            temp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in updated), encoding="utf-8")
            temp.replace(target)
            rows = updated
            manifest.update(completed_scenarios=len(rows)//8, labels=len(rows))
            _write_json(out / "run.json", manifest)
            print(f"[{index}/{limit}] {scenario['scenario_id']}: 8 labels saved", flush=True)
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
    parser.add_argument("--model", choices=tuple(MODELS), default="opus")
    parser.add_argument("--effort", choices=("low", "medium", "high"), default="medium")
    parser.add_argument("--claude", default="claude", help="native Claude Code executable")
    parser.add_argument("--source", type=Path, default=ROOT/"scenarios/sample_scenarios.jsonl")
    parser.add_argument("--out", type=Path, required=True, help="new local output directory")
    parser.add_argument("--limit", type=int, default=1, help="pilot size: 1 to 20")
    args = parser.parse_args()
    transport = ClaudeCLITransport(args.model, effort=args.effort, executable=args.claude)
    rows = run_pilot(transport, source=args.source, output_dir=args.out,
                     model=transport.model, limit=args.limit)
    print(f"Pilot completed: {len(rows)} synthetic labels -> {args.out}")


if __name__ == "__main__":
    main()
