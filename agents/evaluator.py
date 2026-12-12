"""One evaluator, one shared prompt, eight independent synthetic labels.

Q1 owns official feasibility. No TradeEngine execution, Adapter, retrieval
or feature vector construction. A caller supplies a model transport.
"""
from collections import Counter
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path

from contracts import ContractError, ContractValidator

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))
VERSION = "1.1.0"
PERSONA_IDS = {f"P{i}" for i in range(1, 9)}
# Only observed attributes relevant to judgment; no images or UI advice.
ITEM_FIELDS = (
    "item_id", "name_ja", "name_ko", "rarity", "category_key",
    "normalized_category", "wish_count_current", "wish_count_previous",
    "wish_count_delta", "wish_count_change_rate", "wish_count_trend",
    "wish_percentile_in_rarity", "wish_tier_in_rarity", "wish_observed_date",
    "wish_previous_date", "acquisition_channel", "acquisition_subchannel",
    "sale_start_date", "sale_end_date", "sale_status", "is_limited",
    "is_free_distribution", "initial_cost", "currency_type", "purchase_limit",
    "revival_possible", "revival_history", "source_observed_date",
    "reference_date_for_calculations", "detail_url",
)
OUTPUT_FIELDS = {"persona_id", "decision", "reason", "positive_factors",
                 "negative_factors", "rule_conflicts", "missing_information"}


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class PersonaEvaluator:
    def __init__(self, complete, *, catalog_path=None):
        """complete(system_prompt: str, input_json: str) -> JSON string or dict."""
        if not callable(complete):
            raise TypeError("complete must be callable")
        self.complete = complete
        path = Path(catalog_path or ROOT / "dataset/items.json")
        self.validator = ContractValidator(catalog_path=path)
        self.items = self.validator.items
        self.personas = _json(HERE / "personas.json")
        self.validator.validate_personas(self.personas)
        self.knowledge = _json(HERE / "domain_knowledge.json")
        self.prompt = (HERE / "prompt.txt").read_text(encoding="utf-8")
        self.versions = {"evaluator_version": VERSION, "dataset_sha256": sha256(path.read_bytes()).hexdigest(),
                         **{name + "_sha256": sha256((HERE / filename).read_bytes()).hexdigest()
                            for name, filename in (("prompt", "prompt.txt"), ("persona", "personas.json"),
                                                   ("knowledge", "domain_knowledge.json"))}}

    def _bundle(self, lines, day):
        counts = Counter()
        for line in lines:
            counts[line["item_id"]] += line["quantity"]
        bundle = []
        for key, quantity in sorted(counts.items()):
            raw = self.items[key]
            if date.fromisoformat(raw["source_observed_date"]) > day:
                raise ContractError("evaluated_at: predates item source snapshot")
            item = {k: deepcopy(raw[k]) for k in ITEM_FIELDS}
            # Dates are preserved as observations. Do not leak future wish metrics.
            observed = raw["wish_observed_date"]
            if observed is None or date.fromisoformat(observed) > day:
                for k in ("wish_count_current", "wish_count_delta", "wish_count_change_rate",
                          "wish_count_trend", "wish_percentile_in_rarity",
                          "wish_tier_in_rarity", "wish_observed_date"):
                    item[k] = None
            prev = raw["wish_previous_date"]
            if prev is None or date.fromisoformat(prev) > day:
                for k in ("wish_count_previous", "wish_previous_date", "wish_count_delta",
                          "wish_count_change_rate", "wish_count_trend"):
                    item[k] = None
            # Preserve the snapshot status and explicit dates; prompt judges from facts.
            bundle.append({"quantity": quantity, "item": item})
        return bundle

    def build_context(self, scenario):
        # Structural and referential validation only; not an eligibility test.
        self.validator.validate("trade_scenario", scenario)
        # Q1 has already checked eligibility. Route explicit edge tracks away
        # from label generation; do not run official rules a second time.
        tracks = [tag for tag in scenario["tags"] if tag.startswith("track=")]
        if tracks and tracks != ["track=valid"]:
            raise ContractError("Q2 accepts only the valid scenario track")
        request = scenario["engine_request"]
        day = datetime.fromisoformat(request["evaluated_at"].replace("Z", "+00:00")).astimezone(KST).date()
        profile = request.get("counterparty") or {}
        return {
            "perspective": "counterparty", "evaluated_at": request["evaluated_at"],
            "receives": self._bundle(request["proposal"]["give"], day),
            "gives": self._bundle(request["proposal"]["receive"], day),
            "wishlist": deepcopy(profile.get("wishlist")),
            "rules": deepcopy(profile.get("rules")),
            "rules_text": scenario["counterparty_rules_text"],
            "history": deepcopy(scenario["counterparty_history"]),
            "domain_knowledge": deepcopy(self.knowledge),
            "personas": deepcopy(self.personas),
        }

    def evaluate(self, scenario):
        """Return eight existing v1.1 SyntheticLabel records; invalid output raises."""
        context = self.build_context(scenario)
        output = self.complete(self.prompt, json.dumps(context, ensure_ascii=False, allow_nan=False))
        if isinstance(output, str):
            output = json.loads(output)
        if not isinstance(output, dict) or set(output) != {"evaluations"}:
            raise ContractError("model: expected evaluations object")
        rows = output["evaluations"]
        if not isinstance(rows, list) or len(rows) != 8:
            raise ContractError("model: expected exactly eight evaluations")
        labels = []
        for row in rows:
            if not isinstance(row, dict) or set(row) != OUTPUT_FIELDS:
                raise ContractError("model: invalid evaluation fields")
            labels.append({**deepcopy(row), "scenario_id": scenario["scenario_id"], "is_synthetic": True})
        self.validator.validate_labels(labels, {scenario["scenario_id"]})
        # Validate output consistency, not the underlying trade decision.
        required_ids = {r["id"] for r in context["rules"] or [] if r["strength"] == "required"}
        for label in labels:
            conflicts = label["rule_conflicts"]
            if not set(conflicts) <= required_ids:
                raise ContractError("model: rule_conflicts must cite supplied required rule IDs")
            if conflicts and label["decision"] != "reject":
                raise ContractError("model: confirmed required conflict requires reject")
            if set(label["positive_factors"]) & set(label["negative_factors"]):
                raise ContractError("model: overlapping positive and negative factors")
        if {r["persona_id"] for r in labels} != PERSONA_IDS:
            raise ContractError("model: P1~P8 must each occur once")
        return sorted(labels, key=lambda r: r["persona_id"])
