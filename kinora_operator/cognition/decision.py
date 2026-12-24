"""Risk estimation, expected-utility selection and confidence-aware escalation.

All weights and thresholds in this module are authored heuristics, chosen to be
conservative. They are reported alongside every decision so they can be audited.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence

from ..util import clamp
from .bayes import entropy, top

THRESHOLDS = {
    "min_confidence": 0.55,     # below: diagnosis is too uncertain to act on
    "max_entropy": 0.80,        # above: evidence does not discriminate hypotheses
    "approval_risk": 0.45,      # at or above: require explicit human approval
    "forbid_risk": 0.90,        # at or above: never automated
    "min_eu_margin": 0.05,      # best action must beat "wait/observe" by this much
}


@dataclass
class RiskAssessment:
    score: float
    level: str
    factors: List[str] = field(default_factory=list)

    def to_dict(self):
        return {"score": round(self.score, 3), "level": self.level, "factors": self.factors}


def assess_risk(base: float, reversible: bool, blast_radius: int = 0, uncertainty: float = 0.0,
                resource_pressure: bool = False, novel: bool = False, failures_recent: int = 0) -> RiskAssessment:
    """Combine independent risk factors as 1 - prod(1 - r_i) (noisy-OR)."""
    factors = ["base %.2f" % base]
    parts = [base]
    if not reversible:
        parts.append(0.25)
        factors.append("irreversible +0.25")
    if blast_radius:
        r = min(0.3, 0.06 * blast_radius)
        parts.append(r)
        factors.append("affects %d dependent component(s) +%.2f" % (blast_radius, r))
    if uncertainty > 0.5:
        r = 0.3 * (uncertainty - 0.5) * 2
        parts.append(r)
        factors.append("diagnostic uncertainty +%.2f" % r)
    if resource_pressure:
        parts.append(0.15)
        factors.append("resource pressure +0.15")
    if novel:
        parts.append(0.2)
        factors.append("unfamiliar failure signature +0.20")
    if failures_recent:
        r = min(0.3, 0.1 * failures_recent)
        parts.append(r)
        factors.append("%d recent failed attempt(s) +%.2f" % (failures_recent, r))
    p = 1.0
    for x in parts:
        p *= 1 - clamp(x)
    score = 1 - p
    level = "low" if score < 0.2 else "medium" if score < THRESHOLDS["approval_risk"] else \
        "high" if score < THRESHOLDS["forbid_risk"] else "critical"
    return RiskAssessment(score, level, factors)


@dataclass
class Candidate:
    action: str
    targets: Mapping[str, float]    # hypothesis -> P(action fixes | hypothesis)
    cost: float                     # normalised time/disruption cost 0..1
    base_risk: float
    reversible: bool = True
    permission: str = "observe"
    params: Mapping[str, str] = field(default_factory=dict)


@dataclass
class Decision:
    action: str
    verdict: str                    # act | needs_approval | escalate | observe
    reason: str
    eu: Dict[str, float]
    confidence: float
    hypothesis: str
    entropy: float
    risk: Optional[RiskAssessment] = None
    params: Mapping[str, str] = field(default_factory=dict)

    def to_dict(self):
        return {"action": self.action, "verdict": self.verdict, "reason": self.reason,
                "expected_utility": {k: round(v, 3) for k, v in self.eu.items()},
                "confidence": round(self.confidence, 3), "confidence_meaning": "P(action fixes the fault)",
                "hypothesis": self.hypothesis,
                "entropy": round(self.entropy, 3), "risk": self.risk.to_dict() if self.risk else None,
                "params": dict(self.params), "thresholds": THRESHOLDS}


def choose_action(posterior: Mapping[str, float], candidates: Sequence[Candidate], allowed: set,
                  p_success_history: Mapping[str, float], value_of_fix: float = 1.0,
                  blast_radius: int = 0, resource_pressure: bool = False, novel: bool = False,
                  recent_failures: Mapping[str, int] = None, approval_risk: Optional[float] = None) -> Decision:
    """EU(a) = V * P(fix|a) - cost(a) - k * risk(a);  P(fix|a) = sum_h P(h) * P(fix|a,h) * reliability(a).

    reliability(a) is the learned success rate of action a (Beta posterior), so an
    action that repeatedly fails on this host loses value automatically.
    """
    recent_failures = recent_failures or {}
    hyp, conf = top(posterior)
    ent = entropy(posterior)
    eu: Dict[str, float] = {"observe": 0.0}
    risks: Dict[str, RiskAssessment] = {}
    p_fix_raw: Dict[str, float] = {}
    for c in candidates:
        rel = p_success_history.get(c.action, 0.85)
        p_fix_raw[c.action] = sum(posterior.get(h, 0) * p for h, p in c.targets.items())
        p_fix = p_fix_raw[c.action] * rel
        risk = assess_risk(c.base_risk, c.reversible, blast_radius, ent, resource_pressure, novel,
                           recent_failures.get(c.action, 0))
        risks[c.action] = risk
        eu[c.action] = value_of_fix * p_fix - 0.3 * c.cost - 0.6 * risk.score
    best = max((c for c in candidates), key=lambda c: eu[c.action], default=None)
    if best is None or eu[best.action] < THRESHOLDS["min_eu_margin"]:
        why = "no available action is likely to fix '%s' (diagnosis p=%.2f)" % (hyp, conf)
        verdict = "escalate" if conf >= THRESHOLDS["min_confidence"] and hyp not in ("transient", "none") else "observe"
        best_fix = max(p_fix_raw.values(), default=0.0)   # P(fix) of the best available action
        return Decision("observe", verdict, why, eu, best_fix, hyp, ent)
    r = risks[best.action]
    # Decision-relevant confidence: probability the chosen action fixes the fault, summed over
    # hypotheses. Two hypotheses with the same remedy do not make the decision uncertain.
    act_conf = p_fix_raw[best.action]
    common = dict(eu=eu, confidence=act_conf, hypothesis=hyp, entropy=ent, risk=r, params=best.params)
    if act_conf < THRESHOLDS["min_confidence"] or (ent > THRESHOLDS["max_entropy"] and act_conf < 0.8):
        return Decision(best.action, "escalate", "too uncertain that %s will help (P(fix)=%.2f, H=%.2f)" % (
            best.action, act_conf, ent), **common)
    if best.permission not in allowed:
        return Decision(best.action, "escalate", "permission '%s' not granted" % best.permission, **common)
    if r.score >= THRESHOLDS["forbid_risk"]:
        return Decision(best.action, "escalate", "risk %.2f is above the automation limit" % r.score, **common)
    if r.score >= (THRESHOLDS["approval_risk"] if approval_risk is None else approval_risk):
        return Decision(best.action, "needs_approval", "risk %s (%.2f)%s" % (
            r.level, r.score, ", unfamiliar failure" if novel else ""), **common)
    return Decision(best.action, "act", "highest expected utility; risk %s" % r.level, **common)
