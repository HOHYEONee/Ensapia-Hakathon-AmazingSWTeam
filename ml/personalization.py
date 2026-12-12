"""Actor-specific Bayesian mixture, with explicit feedback and scoped state.

No global user weights. A caller owns a separate state per user/actor/context.
A trade outcome alone is not a preference label. Synthetic and real feedback
must never be combined. These weights are heuristic adaptation, not calibrated
human probabilities.
"""
from dataclasses import dataclass, field
import math

from .features import PERSONAS
from .models import CLASSES

ACTORS = ("user", "counterparty")


def _normalize(values):
    values = tuple(float(v) for v in values)
    if len(values) != len(PERSONAS) or any(not math.isfinite(v) or v < 0 for v in values):
        raise ValueError("expected eight finite nonnegative weights")
    total = sum(values)
    if total <= 0:
        raise ValueError("weights must have positive total")
    return tuple(v / total for v in values)


def uniform():
    return tuple(1 / len(PERSONAS) for _ in PERSONAS)


def distribution(rows, weights=None):
    weights = _normalize(uniform() if weights is None else weights)
    if set(rows) != set(PERSONAS):
        raise ValueError("expected eight persona distributions")
    result = {c: 0.0 for c in CLASSES}
    for p, weight in zip(PERSONAS, weights):
        values = rows[p]
        if set(values) != set(CLASSES):
            raise ValueError("invalid classes")
        nums = [float(values[c]) for c in CLASSES]
        if any(not math.isfinite(v) or v < 0 or v > 1 for v in nums) or not math.isclose(sum(nums), 1, abs_tol=1e-6):
            raise ValueError("invalid probability distribution")
        for c, v in zip(CLASSES, nums):
            result[c] += weight * v
    total = sum(result.values())
    return {c: v/total for c,v in result.items()}


# Feedback offers only accept/reject, so the likelihood is P(decision | a decision was made).
# The raw three-class probability would down-weight any persona with more abstain mass
# no matter what the person answers (independent QA finding F-16).
CONDITION_ON_DECISION = True


def decision_likelihood(values, decision, *, condition_on_decision=CONDITION_ON_DECISION):
    """Likelihood of one explicit binary decision under one persona's class distribution."""
    value = float(values[decision])
    if not condition_on_decision:
        return value
    decided = float(values["accept"]) + float(values["reject"])
    return value / decided if decided > 1e-12 else 0.5


def bayesian_update(weights, rows, decision, *, forgetting=0.95, learning_rate=0.5, likelihood_floor=0.02,
                    condition_on_decision=CONDITION_ON_DECISION):
    """Discount prior toward uniform and temper uncalibrated likelihoods.

    The floor prevents irreversible zero weights; temperature reduces
    overconfidence. Ignore abstain/unknown outcomes at the event boundary.
    """
    if decision not in ("accept", "reject"):
        raise ValueError("requires an explicit accept or reject decision")
    if not 0 <= forgetting <= 1 or not 0 < learning_rate <= 1 or not 0 < likelihood_floor < 1:
        raise ValueError("invalid update parameters")
    weights = _normalize(weights)
    distribution(rows, weights)  # validates all rows
    prior = [forgetting*w+(1-forgetting)/len(PERSONAS) for w in weights]
    return _normalize([w*max(likelihood_floor, decision_likelihood(rows[p], decision,
                                                                 condition_on_decision=condition_on_decision))**learning_rate
                       for w,p in zip(prior,PERSONAS)])


@dataclass
class PreferenceState:
    scope_id: str
    actor: str
    is_simulated: bool
    weights: tuple = field(default_factory=uniform)
    seen: set = field(default_factory=set, repr=False)

    def __post_init__(self):
        if not isinstance(self.scope_id,str) or not self.scope_id.strip():
            raise ValueError("explicit nonempty profile/session scope required")
        if self.actor not in ACTORS or type(self.is_simulated) is not bool:
            raise ValueError("explicit actor and provenance required")
        self.weights = _normalize(self.weights)

    def observe(self, *, scope_id, actor, is_simulated, trade_id, decision, rows):
        if (scope_id,actor,is_simulated)!=(self.scope_id,self.actor,self.is_simulated):
            raise ValueError("feedback scope, actor or provenance mismatch")
        if decision not in ("accept","reject"):
            return False
        if not isinstance(trade_id,str) or not trade_id.strip():
            raise ValueError("trade ID required")
        if trade_id in self.seen:
            return False
        self.weights = bayesian_update(self.weights,rows,decision)
        self.seen.add(trade_id)
        return True

    def snapshot(self):
        return {"scope_id":self.scope_id,"actor":self.actor,"is_simulated":self.is_simulated,
                "weights":dict(zip(PERSONAS,self.weights)),"observations":len(self.seen)}
