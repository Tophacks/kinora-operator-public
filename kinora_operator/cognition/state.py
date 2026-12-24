"""Probabilistic system-state estimation: a per-component hidden Markov filter.

Hidden state: healthy / degraded / failed. Each cycle we predict with a transition
matrix and correct with observation likelihoods. Filtering smooths over flapping
probes (one failed health check does not imply failure) and gives calibrated-looking
but explicitly *heuristic* beliefs: the matrices below are authored assumptions.
"""
from __future__ import annotations

from typing import Dict, Mapping, Optional

STATES = ("healthy", "degraded", "failed")

# P(next | current) per observation interval (~30 s). Heuristic.
TRANSITION = {
    "healthy": {"healthy": 0.97, "degraded": 0.02, "failed": 0.01},
    "degraded": {"healthy": 0.15, "degraded": 0.75, "failed": 0.10},
    "failed": {"healthy": 0.05, "degraded": 0.05, "failed": 0.90},
}

# P(observation is true | state). Heuristic.
OBSERVATION = {
    # Docker/systemd health already debounce (e.g. 3 consecutive failed checks), so a reported
    # failure is strong evidence.
    "health_ok": {"healthy": 0.99, "degraded": 0.30, "failed": 0.02},
    "running": {"healthy": 0.99, "degraded": 0.95, "failed": 0.35},
    "restarted_recently": {"healthy": 0.03, "degraded": 0.30, "failed": 0.55},
    "errors_in_logs": {"healthy": 0.08, "degraded": 0.70, "failed": 0.80},
    "resource_pressure": {"healthy": 0.10, "degraded": 0.40, "failed": 0.30},
}


class HealthFilter:
    def __init__(self, belief: Optional[Mapping[str, float]] = None):
        self.belief = dict(belief) if belief else {"healthy": 0.6, "degraded": 0.2, "failed": 0.2}

    def predict(self, steps: int = 1) -> None:
        for _ in range(max(1, steps)):
            nb = {s: 0.0 for s in STATES}
            for cur, p in self.belief.items():
                for nxt, t in TRANSITION[cur].items():
                    nb[nxt] += p * t
            self.belief = nb

    def correct(self, obs: Mapping[str, Optional[bool]]) -> None:
        nb = dict(self.belief)
        for name, val in obs.items():
            if val is None or name not in OBSERVATION:
                continue
            for s in STATES:
                p = OBSERVATION[name][s]
                nb[s] *= p if val else 1 - p
        z = sum(nb.values())
        if z > 0:
            self.belief = {s: v / z for s, v in nb.items()}

    def step(self, obs: Mapping[str, Optional[bool]], steps: int = 1) -> Dict[str, float]:
        self.predict(steps)
        self.correct(obs)
        return dict(self.belief)

    def most_likely(self) -> str:
        return max(self.belief, key=self.belief.get)
