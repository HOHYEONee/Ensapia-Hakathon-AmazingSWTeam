"""Q5 -> Q6 model adapter. No LLM, no generated reasoning, no real trade odds.

Set LIVLY_MODEL_PATH and LIVLY_ANALYZER=ml.inference:Analyzer.
The default analyze() is stateless and counterparty-oriented. Personalization
is explicit and scoped, never based on ambiguous TradeResult status alone.
"""
from copy import deepcopy
from functools import lru_cache
import os
from pathlib import Path

import joblib
import sklearn

from contracts import ContractError, validate_result_link
from .features import FeatureExtractor, PERSONAS, VERSION as FEATURE_VERSION
from .models import CLASSES, COMPATIBLE_MODEL_VERSIONS, matrix, probabilities
from .personalization import PreferenceState, distribution, uniform
from .train import catalog_fingerprint

ROOT = Path(__file__).resolve().parent.parent


def reverse_for_user(request):
    """Reuse counterparty-trained feature mapping for an explicit own decision.

    The original user's profile becomes the evaluated actor. The original
    counterparty's rules and history must not follow the swapped perspective.
    This is an extrapolation, not a validated user model.
    """
    result = deepcopy(request)
    payload = result["engine_request"]
    give, receive = payload["proposal"]["give"], payload["proposal"]["receive"]
    payload["proposal"] = {"give":receive,"receive":give}
    user, other = payload.get("user"), payload.get("counterparty")
    payload["user"] = None if other is None else {k:v for k,v in other.items() if k!="rules"}
    payload["counterparty"] = user
    result["counterparty_rules_text"] = None
    result["counterparty_history"] = None
    return result


def _summary(features, rows, weights, conflicts, trade_id, missing_classes=()):
    mix = distribution(rows,weights)
    a,r,u = (mix[c] for c in CLASSES)
    score = None if u >= 0.5 or a+r <= 0 else int(round(100*a/(a+r)))
    assessment = "unknown" if score is None else "favorable" if score>=65 else "unfavorable" if score<=35 else "neutral"
    positive,negative,missing = [],[],[]
    if features["delta_quantity"]==0:
        positive.append("양쪽 아이템 수량이 동일합니다")
    if all(features[f"delta_rarity_{k}"]==0 for k in ("SR","R","N")):
        positive.append("양쪽 희귀도별 수량 구성이 동일합니다")
    wishlist=features["receives_wishlist_fraction"]
    if wishlist==1:
        positive.append("평가 대상이 받는 모든 아이템이 위시리스트에 있습니다")
    elif wishlist is not None and wishlist>0:
        positive.append("평가 대상이 받는 아이템 일부가 위시리스트에 있습니다")
    elif wishlist is None:
        missing.append("counterparty.wishlist")
    if features["delta_wish_sum"] is None:
        missing.append("wish_count")
    elif features["delta_wish_sum"]<0:
        negative.append("평가 대상이 내주는 아이템의 관측 위시 합계가 더 큽니다")
    elif features["delta_wish_sum"]>0:
        positive.append("평가 대상이 받는 아이템의 관측 위시 합계가 더 큽니다")
    if features["delta_limited_true"]<0:
        negative.append("평가 대상이 내주는 확인된 한정품 수가 더 많습니다")
    if features["rules_known"]==0:
        missing.append("counterparty.rules")
    elif features["rules_required_unknown"] or features["rules_preferred_unknown"]:
        missing.append("personal_rules_unresolved")
    if features["rules_preferred_fail"]:
        negative.append("상대의 선호 조건과 다른 항목이 있습니다")
    if features["history_known"]==0:
        missing.append("counterparty_history")
    for cls in missing_classes:
        missing.append(f"untrained_class:{cls}")
    # Separate factual comparisons from model outputs. No fabricated feature attribution.
    if score is not None and assessment=="unfavorable":
        negative.append("가상 교환 성향의 모델 집계가 거절 방향을 보입니다")
    elif score is not None and assessment=="favorable":
        positive.append("가상 교환 성향의 모델 집계가 수락 방향을 보입니다")
    if conflicts:
        score,assessment=0,"unfavorable"
        negative.append("확인된 필수 마이룰 위반이 있습니다")
    risk="high" if conflicts else "unknown" if score is None else "medium" if assessment=="unfavorable" else "low"
    return {"trade_id":trade_id,"suitability_score":score,"assessment":assessment,
            "confidence":"low", # model outputs have not been calibrated against real users
            "positive_factors":positive,"negative_factors":negative,
            "rule_conflicts":[f"필수 마이룰({x}) 위반" for x in conflicts],
            "risk_level":risk,
            "suggestion":"교환 성향별 관점과 실제 게임의 조건을 함께 확인해 주세요.",
            "missing_information":missing,
            "agent_results":[{"persona_id":p,"probabilities":rows[p]} for p in PERSONAS]}


class Analyzer:
    def __init__(self, model_path=None, *, allow_pilot=False):
        path=Path(model_path or os.environ.get("LIVLY_MODEL_PATH") or ROOT/"runs/q5-full/model.joblib")
        # joblib is executable serialization. Load only the team's trusted artifact.
        artifact=joblib.load(path)
        self.extractor=FeatureExtractor()
        if artifact["feature_version"]!=FEATURE_VERSION or artifact["model_version"] not in COMPATIBLE_MODEL_VERSIONS:
            raise ValueError("model version mismatch")
        if artifact["classes"]!=list(CLASSES) or artifact["sklearn_version"]!=sklearn.__version__:
            raise ValueError("class order or scikit-learn version mismatch")
        provenance=artifact["provenance"]
        if provenance["catalog_fingerprint"]!=catalog_fingerprint(self.extractor.validator.items):
            raise ValueError("catalog differs from the training snapshot")
        if provenance["mode"]!="full" and not allow_pilot:
            raise ValueError("non-final model requires explicit allow_pilot=True")
        self.model=artifact["model"]
        self.columns=artifact["columns"]
        self.model_name=artifact.get("model_name")
        self.model_version=artifact["model_version"]
        self.missing_classes=tuple(c for c in CLASSES if c not in artifact["trained_classes"])

    def _predict(self, request):
        features,conflicts=self.extractor.prepare(request)
        x=matrix([{"persona_id":p,**features} for p in PERSONAS],self.columns)
        pred=probabilities(self.model,x)
        rows={p:{c:float(v) for c,v in zip(CLASSES,values)} for p,values in zip(PERSONAS,pred)}
        return features,conflicts,rows

    def analyze(self, trade_request):
        features,conflicts,rows=self._predict(trade_request)
        result=_summary(features,rows,uniform(),conflicts,trade_request["trade_id"],self.missing_classes)
        return self.extractor.validator.validate("trade_analysis",result)

    def analyze_personalized(self, trade_request, state, *, scope_id):
        """Return a separate scoped actor view, not a real acceptance forecast."""
        if not isinstance(state,PreferenceState) or state.scope_id!=scope_id:
            raise ValueError("explicit matching preference state required")
        self.extractor.validator.validate("trade_request",trade_request)
        request=reverse_for_user(trade_request) if state.actor=="user" else trade_request
        features,conflicts,rows=self._predict(request)
        result=_summary(features,rows,state.weights,conflicts,request["trade_id"],self.missing_classes)
        return {"actor":state.actor,"analysis":self.extractor.validator.validate("trade_analysis",result),
                "personalization":state.snapshot()}

    def observe(self, trade_request, state, *, scope_id, actor, is_simulated, decision):
        if not isinstance(state,PreferenceState):
            raise ValueError("PreferenceState required")
        if (scope_id,actor,is_simulated)!=(state.scope_id,state.actor,state.is_simulated):
            raise ValueError("feedback scope, actor or provenance mismatch")
        if decision not in ("accept","reject"):
            return False
        self.extractor.validator.validate("trade_request",trade_request)
        # Reject a real label attached to a synthetic preset/profile.
        if trade_request["engine_request"].get("profile_origin")=="synthetic" and not is_simulated:
            raise ValueError("synthetic profile cannot update real preference state")
        # Mandatory counterparty conflicts cannot identify a latent preference.
        _,original_conflicts,_=self._predict(trade_request)
        if original_conflicts:
            return False
        request=reverse_for_user(trade_request) if actor=="user" else trade_request
        _,conflicts,rows=self._predict(request)
        if conflicts:
            return False
        return state.observe(scope_id=scope_id,actor=actor,is_simulated=is_simulated,
                             trade_id=trade_request["trade_id"],decision=decision,rows=rows)

    def observe_event(self,event,state,*,scope_id):
        """Optional future Q6 handoff. Legacy outcomes have no decision actor.

        Caller must supply explicit decision_actor and decision, and trustworthy
        scope; never infer user intent from accepted/rejected/completed status.
        The original analysis must not contain official or personal conflicts.
        """
        if event.get("decision_actor") not in ("user","counterparty") or event.get("decision") not in ("accept","reject"):
            return False
        request=event.get("trade_request")
        if request is None:
            return False
        analysis,result=event["trade_analysis"],event["trade_result"]
        v=self.extractor.validator
        v.validate("trade_request",request)
        v.validate("trade_analysis",analysis)
        v.validate("trade_result",result)
        validate_result_link(analysis,result)
        if request["trade_id"]!=result["trade_id"]:
            raise ContractError("event request ID mismatch")
        if analysis["rule_conflicts"]:
            return False
        simulated=result["is_simulated"]
        if event.get("origin")!=("demo_simulated" if simulated else "user_reported"):
            raise ValueError("feedback provenance mismatch")
        return self.observe(request,state,scope_id=scope_id,actor=event["decision_actor"],
                            is_simulated=simulated,decision=event["decision"])


@lru_cache(maxsize=1)
def _default():
    return Analyzer()


def analyze(trade_request):
    return _default().analyze(trade_request)
