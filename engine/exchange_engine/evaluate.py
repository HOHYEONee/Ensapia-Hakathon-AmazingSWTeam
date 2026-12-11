"""Run reproducible, labeled engineering cases. Results are fixture assertions."""

from copy import deepcopy

from .catalog import DATA, read_json
from .contract import SCHEMAS, validate
from .engine import TradeEngine
from .explain import Explainer


def merge(base, overrides):
    output = deepcopy(base)
    for key, value in overrides.items():
        previous = output.get(key)
        output[key] = merge(previous, value) if isinstance(value, dict) and isinstance(previous, dict) else deepcopy(value)
    return output


def run_cases():
    data = read_json(DATA / "evaluation_cases.json")
    engine = TradeEngine.from_files(DATA / "synthetic_eval_items.json", explainer=Explainer())
    reports = []
    for case in data["cases"]:
        payload = merge(data["base"], case.get("patch", {}))
        response = engine.analyze(payload)
        validate(response, SCHEMAS["response"])
        validation, comparison = response["validation"], response["comparison"]
        actual = [validation["official_status"], validation["preference_status"], comparison["review_status"]]
        failures = []
        if actual != case["expected"]:
            failures.append(f"expected {case['expected']}, got {actual}")
        checks = {row["id"]: row["status"] for row in validation["checks"]}
        for key, expected in case.get("checks", {}).items():
            if checks.get(key) != expected:
                failures.append(f"{key}: expected {expected}, got {checks.get(key)}")
        signals = {row["code"] for row in comparison["signals"]}
        differences = {row["topic"] for row in response["evidence"]["disagreements"]}
        for key, observed in (("signals", signals), ("disagreements", differences)):
            missing = set(case.get(key, [])) - observed
            if missing:
                failures.append(f"missing {key}: {', '.join(sorted(missing))}")
        reports.append((case["id"], failures))
    return reports


def main():
    reports = run_cases()
    for case_id, failures in reports:
        print(f"{'FAIL' if failures else 'PASS'} {case_id}")
        for failure in failures:
            print(f"  {failure}")
    passed = sum(not failures for _, failures in reports)
    print(f"{passed}/{len(reports)} engineering fixtures passed (synthetic inputs).")
    return 0 if passed == len(reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
