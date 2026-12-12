"""Bridge the project v1.1 envelope to the existing, deterministic Baseline.

The raw engine response is for UI/audit, not the Persona prompt.
No feature aggregation, acceptance score or model inference is performed here.
"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Any

from contracts import CONTRACT_VERSION, ContractError, ContractValidator, engine_payload
from engine.exchange_engine import TradeEngine
from engine.exchange_engine.comparison import sale_state
from engine.exchange_engine.contract import KST, timestamp
from engine.exchange_engine.explain import Explainer

ROOT = Path(__file__).resolve().parent.parent
ADAPTER_VERSION = "1.0.0"

# Explicit allowlist: image URLs, prose descriptions and unrelated metadata
# do not belong in the shared decision context.
_ITEM_FIELDS = (
    "item_id", "name_ja", "name_ko", "name_ko_source", "rarity",
    "major_category", "category_key", "normalized_category",
    "acquisition_channel", "acquisition_subchannel", "is_limited",
    "is_free_distribution", "initial_cost", "currency_type", "purchase_limit",
    "revival_possible", "revival_history", "tradeable", "tradeable_status",
    "sale_start_date", "sale_end_date", "source_observed_date",
    "reference_date_for_calculations", "detail_url",
)
_WISH_FIELDS = (
    "wish_count_current", "wish_observed_date", "wish_count_previous",
    "wish_previous_date", "wish_count_delta", "wish_count_change_rate",
    "wish_count_trend", "wish_percentile_in_rarity", "wish_tier_in_rarity",
    "overall_rank", "category_rank",
)
_CURRENT_WISH_FIELDS = set(_WISH_FIELDS) - {"wish_count_previous", "wish_previous_date"}
_CHANGE_FIELDS = ("wish_count_delta", "wish_count_change_rate", "wish_count_trend")


@dataclass(frozen=True)
class BaselineEvaluation:
    """Separate orchestration identifiers, decision facts and raw UI response."""
    metadata: dict[str, Any]
    facts: dict[str, Any]
    baseline_response: dict[str, Any]

    def agent_context(self) -> dict[str, Any]:
        """Return a detached facts-only object. Never send the whole result to an LLM."""
        return deepcopy(self.facts)


class BaselineAdapter:
    """Create once per process and reuse for Q2 offline and Q5 online analysis."""

    def __init__(self, *, catalog_path=None, knowledge_path=None):
        path = Path(catalog_path or ROOT / "dataset/items.json")
        self._validator = ContractValidator(catalog_path=path)
        self._items = deepcopy(self._validator.items)
        self.dataset_sha256 = sha256(path.read_bytes()).hexdigest()
        kwargs = {"catalog_path": path, "explainer": Explainer()}
        if knowledge_path is not None:
            kwargs["knowledge_path"] = Path(knowledge_path)
        self._engine = TradeEngine.from_files(**kwargs)

    @staticmethod
    def _contract_name(envelope):
        if not isinstance(envelope, dict):
            raise ContractError("envelope: expected object")
        if ("scenario_id" in envelope) == ("trade_id" in envelope):
            raise ContractError("envelope: expected exactly one of scenario_id or trade_id")
        return "trade_scenario" if "scenario_id" in envelope else "trade_request"

    def _item_facts(self, line, moment):
        row = self._items[line["item_id"]]
        day = moment.astimezone(KST).date()
        item = {key: deepcopy(row[key]) for key in _ITEM_FIELDS + _WISH_FIELDS}
        current = row["wish_observed_date"]
        previous = row["wish_previous_date"]
        if current is None or date.fromisoformat(current) > day:
            for key in _CURRENT_WISH_FIELDS:
                item[key] = None
        if previous is None or date.fromisoformat(previous) > day:
            item["wish_count_previous"] = item["wish_previous_date"] = None
            for key in _CHANGE_FIELDS:
                item[key] = None
        item["sale_status_at_snapshot"] = row["sale_status"]
        item["sale_state_at_evaluation"] = sale_state(line["item"], moment)
        end = row["sale_end_date"]
        start = row["sale_start_date"]
        item["days_since_sale_end_at_evaluation"] = (
            (day - date.fromisoformat(end)).days
            if end and item["sale_state_at_evaluation"] == "ended" else None
        )
        item["days_since_release_at_evaluation"] = (
            (day - date.fromisoformat(start)).days
            if start and date.fromisoformat(start) <= day else None
        )
        item["is_tree"] = row["category_key"] == "island_tree"
        return {"item_id": line["item_id"], "quantity": line["quantity"], "item": item}

    @staticmethod
    def _gate(validation):
        failures = [c for c in validation["checks"] if c["status"] == "fail"]
        unknown = [c for c in validation["checks"] if c["status"] == "unknown"]
        state = ("blocked" if validation["official_status"] == "blocked"
                 or validation["preference_status"] == "required_mismatch"
                 else "needs_review" if unknown else "eligible_on_inputs")
        return {"state": state, "blocking_check_ids": [c["id"] for c in failures],
                "unknown_check_ids": [c["id"] for c in unknown]}

    def analyze(self, envelope) -> BaselineEvaluation:
        name = self._contract_name(envelope)
        self._validator.validate(name, envelope)
        request = engine_payload(envelope)
        moment = timestamp(request["evaluated_at"])
        day = moment.astimezone(KST).date()
        # The current dataset is a snapshot, not an as-of catalog. Reject
        # retrospective proposals instead of leaking later item metadata.
        for line in request["proposal"]["give"] + request["proposal"]["receive"]:
            row = self._items[line["item_id"]]
            if date.fromisoformat(row["source_observed_date"]) > day:
                raise ContractError("evaluated_at: proposal predates item source snapshot")
        request["explanation_mode"] = "template"
        response = self._engine.analyze(request)
        self._validator.validate("engine_response", response)

        comparison = response["comparison"]
        validation = response["validation"]
        evidence = response["evidence"]
        retrieved = set(evidence["retrieved_ids"])
        facts = {
            "perspective": "counterparty",
            "evaluated_at": request["evaluated_at"],
            "profile_origin": response["meta"]["profile_origin"],
            "receives": [self._item_facts(x, moment) for x in comparison["give"]],
            "gives": [self._item_facts(x, moment) for x in comparison["receive"]],
            "receives_quantity": comparison["give_quantity"],
            "gives_quantity": comparison["receive_quantity"],
            "wish_delta_received_minus_given": comparison["wish_delta_user_minus_counterparty"],
            "requester_profile": deepcopy(request.get("user")),
            "counterparty_profile": deepcopy(request.get("counterparty")),
            "counterparty_rules_text": envelope["counterparty_rules_text"],
            "counterparty_history": deepcopy(envelope["counterparty_history"]),
            "official_status": validation["official_status"],
            "preference_status": validation["preference_status"],
            "checks": deepcopy(validation["checks"]),
            "decision_gate": self._gate(validation),
            "evidence": {
                "sources": deepcopy(evidence["sources"]),
                "retrieved_ids": list(evidence["retrieved_ids"]),
                "community_context": [deepcopy(s) for s in evidence["sources"]
                                      if s["id"] in retrieved and s["kind"] in
                                      ("community_practice", "personal_opinion")],
                "disagreements": deepcopy(evidence["disagreements"]),
            },
        }
        metadata = {
            "contract_version": CONTRACT_VERSION, "adapter_version": ADAPTER_VERSION,
            "dataset_sha256": self.dataset_sha256, "input_contract": name,
            **({"scenario_id": envelope["scenario_id"], "group_id": envelope["group_id"]}
               if name == "trade_scenario" else {"trade_id": envelope["trade_id"]}),
            "baseline": deepcopy(response["meta"]),
        }
        return BaselineEvaluation(metadata, facts, response)
