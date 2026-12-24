"""Which of several independent goals to work on first.

A goal counts only when its last step is verified, and a session has a time limit. With success chances p and expected
minutes c, finishing goals in the order of p / c (highest first) maximises the expected number of finished goals for an
exponentially distributed deadline and is close to the best order for a fixed one; ``planning.simulate`` compares it with
exact dynamic programming on small problems. Work in progress is favoured by itself: its remaining minutes shrink.

Order the owner asked for ("then", "after", dependencies) is a constraint of the plan and never reaches this function.
Without experience all values are equal, and equal values keep the order of the objective.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Sequence, Tuple


def choose(ready: Sequence[Any], open_steps: Sequence[Any], estimate: Callable[[Any], Tuple[float, float]]) -> Any:
    """The ready subtask whose goal has the highest chance per remaining minute. ``estimate(step)`` -> (p, minutes)."""
    if len(ready) < 2:
        return ready[0]
    rest: Dict[Tuple[str, ...], List[Any]] = {}
    for t in open_steps:
        rest.setdefault(tuple(t.goal), []).append(t)
    seen: Dict[Tuple[str, ...], float] = {}

    def value(t: Any) -> float:
        key = tuple(t.goal)
        if not key:
            p, c = estimate(t)
            return p / max(0.01, c)
        if key not in seen:
            p, c = 1.0, 0.0
            for x in rest.get(key, [t]):
                q, m = estimate(x)
                p, c = p * q, c + m
            seen[key] = p / max(0.01, c)
        return seen[key]
    best = ready[0]
    for t in ready[1:]:
        if value(t) > value(best) * 1.05:                      # a difference this small is noise: keep the owner's order
            best = t
    return best
