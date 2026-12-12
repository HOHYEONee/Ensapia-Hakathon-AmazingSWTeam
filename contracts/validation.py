"""Shared structural and semantic validation; no model inference or network calls."""
from collections import Counter
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import math
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
import re

CONTRACT_VERSION = "1.1"
ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))


class ContractError(ValueError):
    """Invalid project contract or inconsistent cross-record reference."""


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_jsonl(path):
    with Path(path).open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except ValueError as exc:
                raise ContractError(f"{path}:{line_no}: invalid JSON: {exc}") from exc


def _fail(path, message):
    raise ContractError(f"{path}: {message}")


def _canonical_side(lines):
    totals = Counter()
    for line in lines:
        qty = line["quantity"]
        if type(qty) is not int or qty < 1:
            _fail("quantity", "expected positive integer")
        totals[line["item_id"]] += qty
    return sorted([item_id, qty] for item_id, qty in totals.items())


def canonical_group_id(proposal):
    """Direction-independent SHA-256 of normalized item/quantity pairs."""
    pair = sorted([_canonical_side(proposal["give"]), _canonical_side(proposal["receive"])])
    raw = json.dumps(pair, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return sha256(raw).hexdigest()


def engine_payload(envelope):
    """Return a detached request payload; legacy public helper name for v1.1."""
    return deepcopy(envelope["engine_request"])


def validate_result_link(analysis, result):
    if analysis["trade_id"] != result["trade_id"]:
        _fail("trade_id", "result must refer to the preceding analysis")
    if analysis["suitability_score"] != result["previous_suitability_score"]:
        _fail("previous_suitability_score", "must equal preceding analysis score")


def _timestamp(value, path):
    # Match the previous v1 wire contract, including explicit timezone.
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", value):
        _fail(path, "expected ISO 8601 timestamp with timezone")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(KST)
    except (ValueError, OverflowError) as exc:
        _fail(path, str(exc))


def _request_semantics(request):
    """Cross-field checks only; no official trade eligibility evaluation."""
    moment = _timestamp(request["evaluated_at"], "evaluated_at")
    if request.get("requested_at") is not None:
        if _timestamp(request["requested_at"], "requested_at") > moment:
            _fail("requested_at", "request time must be at or before evaluated_at")
    for scope in ("user", "counterparty"):
        profile = request.get(scope) or {}
        # JSON Schema considers 1.0 integral; preserve the stricter v1 API.
        for field in ("hom_level", "gp_balance"):
            value = profile.get(field)
            if value is not None and type(value) is not int:
                _fail(f"{scope}.{field}", "expected integer")
        for item_id, qty in (profile.get("inventory") or {}).items():
            if qty is not None and type(qty) is not int:
                _fail(f"{scope}.inventory.{item_id}", "expected integer")
    seen = set()
    for i, rule in enumerate((request.get("counterparty") or {}).get("rules") or []):
        path = f"counterparty.rules[{i}]"
        if rule["id"] in seen:
            _fail(f"{path}.id", "duplicate rule ID")
        seen.add(rule["id"])
        kind, value = rule["kind"], rule.get("value")
        if kind == "max_wish_gap" and (type(value) is not int or value < 0):
            _fail(f"{path}.value", "expected a non-negative integer")
        if kind == "received_sale_status" and value not in ("on_sale", "ended", "not_applicable", "upcoming"):
            _fail(f"{path}.value", "expected a supported sale state")
        if kind == "received_acquisition_route" and value not in ("gacha", "limited", "yami", "gift"):
            _fail(f"{path}.value", "expected a supported acquisition route")
        if kind == "forbid_received_item" and (not isinstance(value, str) or not value.strip()):
            _fail(f"{path}.value", "expected an item ID")
        if kind in ("same_quantity", "same_rarity", "wishlist_only", "unparsed") and value is not None:
            _fail(f"{path}.value", "this rule takes no value")
    return moment.date()


class ContractValidator:
    """Validate shared schemas and cross-record references without an engine."""

    def __init__(self, *, root=ROOT, catalog_path=None):
        root = Path(root)
        item_schema = read_json(root / "dataset/schema.json")
        schemas = {p.stem: read_json(p) for p in (root / "contracts/schemas").glob("*.json")}
        for schema in [item_schema, *schemas.values()]:
            Draft202012Validator.check_schema(schema)
        registry = Registry()
        for schema in schemas.values():
            registry = registry.with_resource(schema["$id"], Resource.from_contents(schema))
        self.validators = {name: Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())
                           for name, schema in schemas.items()}
        self.validators["item"] = Draft202012Validator(item_schema, format_checker=FormatChecker())
        rows = read_json(catalog_path or root / "dataset/items.json")
        self._structural("item", rows)
        self.items = {row["item_id"]: row for row in rows}
        if len(self.items) != len(rows):
            _fail("items", "duplicate item_id")

    def _structural(self, name, value):
        if name not in self.validators:
            _fail("contract", f"unknown contract: {name}")
        error = next(self.validators[name].iter_errors(value), None)
        if error:
            _fail(error.json_path, error.message)

    def _ids(self, ids, path):
        missing = sorted(set(ids) - self.items.keys())
        if missing:
            _fail(path, f"unknown catalog item_id: {', '.join(missing)}")

    def _pair(self, give, receive, path):
        for side, lines in (("give", give), ("receive", receive)):
            self._ids((line["item_id"] for line in lines), f"{path}.{side}")
            _canonical_side(lines)
        overlap = {line["item_id"] for line in give} & {line["item_id"] for line in receive}
        if overlap:
            _fail(path, "same item_id on both sides")

    def _request_ids(self, request):
        proposal = request["proposal"]
        self._pair(proposal["give"], proposal["receive"], "proposal")
        for scope in ("user", "counterparty"):
            profile = request.get(scope) or {}
            for field in ("inventory", "tradeability", "wishlist"):
                self._ids(profile.get(field) or [], f"{scope}.{field}")
            for rule in profile.get("rules") or []:
                if rule["kind"] == "forbid_received_item":
                    self._ids([rule["value"]], f"{scope}.rules")

    def _envelope(self, name, value):
        request = value["engine_request"]
        day = _request_semantics(request)
        if name == "trade_scenario" and request.get("profile_origin") != "synthetic":
            _fail("engine_request.profile_origin", "scenario must use synthetic profiles")
        proposal = request["proposal"]
        self._request_ids(request)
        if name == "trade_scenario" and value["group_id"] != canonical_group_id(proposal):
            _fail("group_id", "must match canonical proposal hash")
        for i, history in enumerate(value["counterparty_history"] or []):
            self._pair(history["offered_items"], history["received_items"], f"history[{i}]")
            if date.fromisoformat(history["traded_at"]) > day:
                _fail(f"history[{i}].traded_at", "cannot be after evaluated_at in KST")
            if name == "trade_scenario" and not history["is_simulated"]:
                _fail(f"history[{i}].is_simulated", "scenario history must be synthetic")

    def _analysis(self, value):
        score = value["suitability_score"]
        if score is not None and type(score) is not int:
            _fail("suitability_score", "integer required")
        expected = ("unknown" if score is None else "favorable" if score >= 65
                    else "unfavorable" if score <= 35 else "neutral")
        if value["assessment"] != expected:
            _fail("assessment", f"expected {expected} for score {score}")
        if score is None and value["confidence"] != "low":
            _fail("confidence", "unknown assessment requires low confidence")
        if value["rule_conflicts"] and (score != 0 or expected != "unfavorable"):
            _fail("rule_conflicts", "confirmed mandatory conflict requires score=0 and unfavorable")
        seen = set()
        for agent in value.get("agent_results", []):
            if agent["persona_id"] in seen:
                _fail("agent_results", "duplicate persona_id")
            seen.add(agent["persona_id"])
            if "probabilities" in agent and not math.isclose(
                    sum(agent["probabilities"].values()), 1.0, rel_tol=0, abs_tol=1e-6):
                _fail("agent_results.probabilities", "must sum to 1")

    def validate(self, name, value):
        self._structural(name, value)
        if name in ("trade_request", "trade_scenario"):
            self._envelope(name, value)
        elif name == "request_payload":
            _request_semantics(value)
            self._request_ids(value)
        elif name == "trade_analysis":
            self._analysis(value)
        elif name == "trade_result":
            score = value["previous_suitability_score"]
            if score is not None and type(score) is not int:
                _fail("previous_suitability_score", "integer required")
        return value

    def validate_scenarios(self, scenarios):
        seen = set()
        for scenario in scenarios:
            self.validate("trade_scenario", scenario)
            key = scenario["scenario_id"]
            if key in seen:
                _fail("scenario_id", f"duplicate {key}")
            seen.add(key)
        return seen

    def validate_labels(self, labels, scenario_ids):
        seen = set()
        for label in labels:
            self.validate("synthetic_label", label)
            key = (label["scenario_id"], label["persona_id"])
            if scenario_ids is not None and key[0] not in scenario_ids:
                _fail("scenario_id", f"unknown scenario {key[0]}")
            if key in seen:
                _fail("synthetic_label", f"duplicate {key}")
            seen.add(key)
        return seen

    def validate_personas(self, personas):
        seen = set()
        for persona in personas:
            self.validate("persona", persona)
            key = persona["persona_id"]
            if key in seen:
                _fail("persona_id", f"duplicate {key}")
            seen.add(key)
        if seen != {f"P{i}" for i in range(1, 9)}:
            _fail("personas", "complete configuration must contain P1 through P8")
        return seen
