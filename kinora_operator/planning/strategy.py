"""Choosing between strategies for one subtask, and predicting whether an attempt will advance the objective.

A strategy is one of the approaches the executor itself offers for a subtask. Learning can reorder them and predict
their outcome; it cannot add one, change what one is allowed to do, or lift a constraint.

The rule. Strategies are tried one after another until one is verified, so the order that minimises expected cost is by
p / cost, highest first (p: chance of a verified success, cost: expected minutes). p is a Beta estimate: the authored
prior counts as ``PRIOR_WEIGHT`` observations, experience is discounted so that recent outcomes weigh more. Risk
divides the value. ``planning.simulate`` compares this rule with Thompson sampling, UCB, plain greedy and Q-learning.
It had the lowest cost of the learners there (greedy makes slightly fewer failed attempts), and it is deterministic, so
a plan can be explained and repeated.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

PRIOR_WEIGHT = 2.0
DEAD_END = 0.1          # factor on p when this strategy already failed on exactly this state


@dataclass
class Strategy:
    name: str
    title: str = ""
    params: Dict[str, Any] = field(default_factory=dict)
    prior: float = 0.5                   # authored chance of success, before any experience
    minutes: float = 1.0                 # authored cost, before any experience
    risk: float = 0.0                    # 0..1; learning never changes it


DEFAULT = Strategy("default", "the usual way")


@dataclass
class Prediction:
    strategy: Strategy
    p: float
    value: float
    trials: float = 0.0
    basis: str = "no experience yet"
    dead_end: bool = False

    def explain(self) -> str:
        return "%s: %.0f%% likely to be verified (%s)" % (self.strategy.title or self.strategy.name, 100 * self.p, self.basis)


def predict(s: Strategy, wins: float = 0.0, losses: float = 0.0, minutes: Optional[float] = None,
            dead_end: bool = False) -> Prediction:
    n = wins + losses
    p = (PRIOR_WEIGHT * s.prior + wins) / (PRIOR_WEIGHT + n)
    basis = "no experience yet" if not n else "worked %.3g of the last %.3g weighted attempts" % (wins, n)
    if dead_end:
        p, basis = p * DEAD_END, "already failed on exactly this state"
    cost = s.minutes if minutes is None else (PRIOR_WEIGHT * s.minutes + n * minutes) / (PRIOR_WEIGHT + n)
    return Prediction(s, p, p / max(0.05, cost) / (1.0 + 2.0 * s.risk), n, basis, dead_end)


def order(options: Sequence[Strategy], experience: Any = None, kind: str = "", context: str = "",
          state: str = "") -> List[Prediction]:
    """Every option, best first. Equal values keep the executor's order. Dead ends go last."""
    out: List[Prediction] = []
    for s in options:
        w, l, mins, dead = 0.0, 0.0, None, False
        if experience is not None:
            w, l, mins = experience.track(kind, context, s.name)
            dead = bool(state) and experience.is_dead_end(kind, context, s.name, state)
        out.append(predict(s, w, l, mins, dead))
    return sorted(out, key=lambda x: (x.dead_end, -x.value))

