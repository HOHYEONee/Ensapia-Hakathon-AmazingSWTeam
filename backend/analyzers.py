"""ML call boundary (Q6 <-> Q5).

    analyze(trade_request: dict) -> trade_analysis: dict        # both are contracts v1.1

The web service depends on this signature only. Until Q5 ships, MockAnalyzer answers
with an explicit "no model" analysis: it never scores, ranks or imitates a model.

To plug in the real model set an environment variable and restart, no code change:

    LIVLY_ANALYZER=package.module:callable

`callable` may be the analyze function itself, or a zero-argument factory/class that
returns an object with `.analyze(trade_request)`; the factory form lets the module
load model files once at start-up.
"""
import importlib
import os

ENV = "LIVLY_ANALYZER"
MOCK_NOTICE = ("실제 ML 모델이 아직 연결되지 않은 Mock 모드입니다. 페르소나 판단과 적합도는 생성하지 않았고, "
               "규칙 확인과 아이템 비교만 실제 데이터로 계산했습니다.")


class MockAnalyzer:
    """Contract-shaped placeholder. Not a model and not a heuristic stand-in for one."""
    kind = "mock"
    model = None
    label = "Mock (ML 미연동)"
    notice = MOCK_NOTICE

    def analyze(self, trade_request):
        request = trade_request["engine_request"]
        counterparty = request.get("counterparty") or {}
        missing = ["ml_model"]
        missing += [f"counterparty.{k}" for k in ("wishlist", "rules") if counterparty.get(k) is None]
        if trade_request.get("counterparty_history") is None:
            missing.append("counterparty_history")
        return {"trade_id": trade_request["trade_id"], "suitability_score": None,
                "assessment": "unknown", "confidence": "low", "positive_factors": [],
                "negative_factors": [], "rule_conflicts": [], "risk_level": "unknown",
                "suggestion": "ML 모델 미연동 상태의 Mock 응답입니다. 규칙 확인과 아이템 비교 결과를 참고해 주세요.",
                "missing_information": missing}


class ModelAnalyzer:
    kind = "model"
    notice = None

    def __init__(self, target, analyze):
        self.label = f"ML 모델 ({target})"
        self.target = target
        self._analyze = analyze
        owner = getattr(analyze, "__self__", None)
        # Shown in /api/meta so a demo can say which frozen model answered.
        self.model = {"name": getattr(owner, "model_name", None), "version": getattr(owner, "model_version", None)}
        self.personalizer = owner if all(callable(getattr(owner, k, None)) for k in ("analyze_personalized", "observe")) else None

    def analyze(self, trade_request):
        return self._analyze(trade_request)


def load_analyzer(target=None):
    """Return the configured analyzer. A broken target fails loudly instead of silently mocking."""
    target = os.environ.get(ENV, "") if target is None else target
    if not target.strip():
        return MockAnalyzer()
    module_name, _, attr = target.partition(":")
    if not module_name or not attr:
        raise RuntimeError(f"{ENV} must look like 'package.module:callable'")
    obj = getattr(importlib.import_module(module_name), attr)
    if isinstance(obj, type) or (callable(obj) and getattr(obj, "is_factory", False)):
        obj = obj()
    analyze = getattr(obj, "analyze", obj)
    if not callable(analyze):
        raise RuntimeError(f"{target} is not callable and has no analyze()")
    return ModelAnalyzer(target, analyze)


def apply_confirmed_conflicts(analysis, conflicts):
    """Contract rule (contracts/README §5): a confirmed mandatory conflict means score 0,
    unfavorable, with the conflict listed. Applied to every analyzer so that a positive
    model output can never hide a confirmed official or required my-rule violation.
    """
    if not conflicts:
        return analysis
    merged = list(dict.fromkeys([*analysis.get("rule_conflicts", []), *conflicts]))
    return {**analysis, "suitability_score": 0, "assessment": "unfavorable",
            "risk_level": "high", "rule_conflicts": merged}
