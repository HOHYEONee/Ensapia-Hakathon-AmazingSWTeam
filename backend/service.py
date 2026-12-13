"""TradeRequest -> checks + analyzer -> TradeAnalysis -> screen view model.

Contracts (contracts/schemas) are validated on the way in and on the way out and are
never modified. Screen-only data lives in this module's response, outside the contracts.
"""
import json

from contracts import ContractError, ContractValidator, validate_result_link

from . import character
from .analyzers import apply_confirmed_conflicts, load_analyzer
from .catalog import ROOT, display_name, item_source, item_source_id, item_view, load_items
from .checks import run_checks
from .comparison import TOPIC_LINKS, compare
from .sources import STATIC, knowledge_sources, load_knowledge, with_labels

MAX_CAUTIONS = 3
CRITERIA_LABEL = {
    "rarity": "희귀도", "quantity": "수량", "wish_count": "위시 수",
    "wish_percentile_in_rarity": "희귀도 내 위시 순위", "wish_tier_in_rarity": "위시 구간",
    "acquisition_channel": "획득 경로", "sale_status": "판매 상태", "revival_possible": "복각 여부",
    "is_limited": "한정 여부", "wishlist": "위시리스트", "personal_preference": "개인 선호",
    "initial_cost": "원래 가격", "purchase_limit": "구매 제한", "wish_count_trend": "위시 변화"}
DECISION_LABEL = {"accept": "받아들이는 쪽", "reject": "사양하는 쪽", "abstain": "판단을 미루는 쪽"}
MISSING_LABEL = {"counterparty_history": "상대의 과거 교환 이력", "counterparty.wishlist": "상대 위시리스트",
                 "counterparty.rules": "상대 마이룰", "ml_model": "ML 모델 판단",
                 "personal_rules_unresolved": "자동으로 해석하지 못한 상대 마이룰", "wish_count": "위시 수 관측값"}


class AnalysisError(RuntimeError):
    """The analyzer failed or returned something outside the contract."""


class TradeService:
    def __init__(self, analyzer=None):
        self.validator = ContractValidator()
        self.items = load_items()
        self.knowledge = load_knowledge()
        self.personas = json.loads((ROOT / "agents/personas.json").read_text(encoding="utf-8"))
        self.base_sources = {**STATIC, **knowledge_sources(self.knowledge)}
        self.analyzer = analyzer or load_analyzer()

    # ---- meta -------------------------------------------------------------
    @property
    def mode(self):
        return {"kind": self.analyzer.kind, "label": self.analyzer.label, "notice": self.analyzer.notice}

    def meta(self):
        observed = sorted({i["wish_observed_date"] for i in self.items.values() if i["wish_observed_date"]})
        return {"mode": self.mode, "character": {"name": character.CONFIG["name"],
                                                 "greeting": character.static_state("greeting"),
                                                 "guide": character.static_state("guide"),
                                                 "analyzing": character.static_state("analyzing"),
                                                 "error": character.static_state("error")},
                "contract_version": "1.1", "item_count": len(self.items),
                "model": getattr(self.analyzer, "model", None),
                "wish_observed_dates": observed,
                "trade_mode": {"supported": "fixed_proposal",
                               "note": STATIC["policy.trade_mode"]["summary"]},
                "principles": ["최종 판단은 이용자가 합니다.", "위시 수는 가격이 아닙니다.",
                               "모르는 값은 추측하지 않습니다."]}

    def item_list(self):
        return [item_view(item) for item in self.items.values()]

    # ---- analysis ---------------------------------------------------------
    def analyze(self, trade_request, extensions=None):
        """`extensions` carries my-rule readings the contract cannot express (see
        backend/myrules.py). They only affect the deterministic checks; the contract
        objects and the analyzer input are unchanged."""
        self.validator.validate("trade_request", trade_request)
        request = trade_request["engine_request"]
        checks = run_checks(request, self.items, extensions)
        official, personal = checks["official"], checks["personal"]
        comparison = compare(checks["give"], checks["receive"], checks["moment"])

        official_fail = [c for c in official["checks"] if c["status"] == "fail"]
        required_fail = [c for c in personal["checks"] if c["status"] == "fail"]
        conflicts = [f"공식 조건: {c['title']}" for c in official_fail]
        conflicts += [f"필수 마이룰({c['details']['rule_id']}): {c['title']}" for c in required_fail]

        try:
            raw = self.analyzer.analyze(json.loads(json.dumps(trade_request)))
        except ContractError:
            raise  # the analyzer rejected the input itself (e.g. evaluated_at before the data snapshot): a 422, not an outage
        except Exception as exc:  # the model is a separate module; report, do not guess
            raise AnalysisError(f"analyzer failed: {type(exc).__name__}") from exc
        try:
            self.validator.validate("trade_analysis", raw)
            if raw["trade_id"] != trade_request["trade_id"]:
                raise ContractError("trade_id: analysis must answer the same trade")
            analysis = apply_confirmed_conflicts(raw, conflicts)
            self.validator.validate("trade_analysis", analysis)
        except ContractError as exc:
            raise AnalysisError(f"analyzer output violates trade_analysis v1.1: {exc}") from exc

        model_connected = self.analyzer.kind == "model"
        sources = dict(self.base_sources)
        for line in checks["give"] + checks["receive"]:
            sources[item_source_id(line["item_id"])] = item_source(line["item"])
        if model_connected:
            sources["model.analysis"] = {
                "kind": "model", "title": "ML 모델의 합성 판단", "url": None, "verified_on": None,
                "summary": "8종 페르소나의 합성 판단을 학습한 모델의 출력입니다. 실제 이용자의 수락 여부나 성사 가능성이 아닙니다."}
        sources = with_labels(sources)

        cautions = self._cautions(official_fail, required_fail, personal, comparison, analysis, model_connected)
        shown, more = cautions[:MAX_CAUTIONS], max(0, len(cautions) - MAX_CAUTIONS)
        to_check = self._to_check(request, official, personal, comparison)
        perspectives = self._perspectives(comparison, analysis, model_connected)
        rules = (request.get("counterparty") or {}).get("rules")
        state = character.decide_state(official["status"], personal["status"], cautions,
                                       rules is not None, analysis, model_connected)
        persona = character.build(state, cautions=shown, more_cautions=more, to_check=to_check,
                                  perspectives=perspectives, sources=sources, mode=self.mode,
                                  blocked_titles=[c["title"] for c in official_fail])
        model_view = None
        if model_connected:
            model_view = {"positive_factors": analysis["positive_factors"],
                          "negative_factors": analysis["negative_factors"],
                          "missing_information": [MISSING_LABEL.get(m, m) for m in analysis["missing_information"]],
                          "confidence": analysis["confidence"]}
        return {"mode": self.mode, "trade_request": trade_request, "analysis": analysis,
                "official": official, "personal": personal, "comparison": comparison,
                "cautions": shown, "more_cautions": more, "to_check": to_check,
                "perspectives": perspectives, "model_view": model_view, "sources": sources,
                "character": persona, "evidence": self._evidence(official, personal, comparison)}

    @staticmethod
    def _cautions(official_fail, required_fail, personal, comparison, analysis, model_connected):
        def row(kind, kind_label, item, prefix=""):
            return {"id": item["id"], "kind": kind, "kind_label": kind_label,
                    "title": prefix + item["title"], "message": item["message"],
                    "source_ids": item["source_ids"]}
        out = [row("official", "공식 조건", c) for c in official_fail]
        out += [row("myrule_required", "상대 필수 마이룰", c, "상대의 필수 마이룰과 어긋나요 · ") for c in required_fail]
        out += [row("observation", "비교 관측", s) for s in comparison["signals"] if s["level"] == "caution"]
        out += [row("myrule_preferred", "상대 선호", c, "상대의 선호와 달라요 · ")
                for c in personal["checks"] if c["status"] == "preference_mismatch"]
        if model_connected and analysis["negative_factors"] and analysis["risk_level"] in ("medium", "high"):
            out.append({"id": "model.negative_factors", "kind": "model", "kind_label": "모델 판단",
                        "title": "모델이 짚은 부담 요인",
                        "message": ", ".join(analysis["negative_factors"][:4]) + ". 합성 판단을 학습한 모델의 출력이에요.",
                        "source_ids": ["model.analysis"]})
        return out

    @staticmethod
    def _to_check(request, official, personal, comparison):
        out = []
        for c in official["checks"] + personal["checks"]:
            if c["status"] == "unknown":
                out.append({"id": c["id"], "group": c["group"], "scope_label": c["scope_label"],
                            "title": c["title"], "message": c["message"], "source_ids": c["source_ids"]})
        if (request.get("counterparty") or {}).get("wishlist") is None:
            out.append({"id": "input.counterparty.wishlist", "group": "personal", "scope_label": "상대",
                        "title": "상대 위시리스트", "source_ids": ["input.counterparty"],
                        "message": "입력하지 않았어요. 상대가 원하는 아이템인지는 상대 프로필에서 확인해 주세요."})
        for s in comparison["signals"]:
            if s["level"] == "unknown":
                out.append({"id": s["id"], "group": "observation", "scope_label": "아이템",
                            "title": s["title"], "message": s["message"], "source_ids": s["source_ids"]})
        return out

    def _perspectives(self, comparison, analysis, model_connected):
        wanted = {t for topic in comparison["topics"] for t in TOPIC_LINKS.get(topic, ())}
        rows = [d for d in self.knowledge["disagreements"] if d["topic"] in wanted] \
            or list(self.knowledge["disagreements"])
        viewpoints = [{"id": f"viewpoint.{d['topic']}", "topic": d["topic"], "message": d["message"],
                       "source_ids": d["source_ids"]} for d in rows]
        results = {r["persona_id"]: r for r in analysis.get("agent_results", [])} if model_connected else {}
        personas = []
        for p in self.personas:
            entry = {"persona_id": p["persona_id"], "name": p["name"],
                     "looks_at": [CRITERIA_LABEL.get(c, c) for c in p["primary_criteria"]],
                     "tendency": p["decision_policy"], "leaning": None, "reason": None}
            result = results.get(p["persona_id"])
            if result and "decision" in result:
                entry.update(leaning=DECISION_LABEL[result["decision"]], reason=result["reason"])
            elif result:
                top = max(result["probabilities"], key=result["probabilities"].get)
                entry.update(leaning=DECISION_LABEL[top])  # the model gave no reason: none is invented
            personas.append(entry)
        return {"viewpoints": viewpoints, "personas": personas, "has_model_results": bool(results),
                "note": ("가상 이용자 8종의 합성 판단입니다. 실제 이용자의 응답이나 성사 가능성이 아닙니다."
                         if results else
                         "ML 모델 미연동: 성향별 판단은 표시하지 않고 각 성향의 설명만 보여 줍니다.")}

    @staticmethod
    def _evidence(official, personal, comparison):
        """Stable keys for the before/after diff on the client."""
        rows = [{"key": c["id"], "status": c["status"], "title": c["title"], "group": c["group"]}
                for c in official["checks"] + personal["checks"]]
        rows += [{"key": s["id"], "status": s["level"], "title": s["title"], "group": "observation"}
                 for s in comparison["signals"]]
        return rows

    # ---- results ----------------------------------------------------------
    def validate_result(self, trade_result, trade_analysis):
        self.validator.validate("trade_result", trade_result)
        self.validator.validate("trade_analysis", trade_analysis)
        validate_result_link(trade_analysis, trade_result)
        return trade_result
