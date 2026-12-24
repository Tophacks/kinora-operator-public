"""Bayesian fault diagnosis with outcome learning.

Model: mutually exclusive fault hypotheses H with prior P(H) and, for each binary
evidence variable E, P(E=true | H). Evidence variables are treated as conditionally
independent given H (naive Bayes). Unknown evidence (None) is skipped, never imputed.

Author-supplied numbers are *heuristic priors*. When a diagnosis is later confirmed
(a remedy aimed at H fixed the problem) the model updates Beta/Dirichlet pseudo-counts,
so learned values gradually replace authored ones. `provenance()` reports how much of
each number is learned versus assumed.
"""
from __future__ import annotations

import math
from typing import Dict, List, Mapping, Optional, Tuple

Evidence = Mapping[str, Optional[bool]]


class FaultModel:
    def __init__(self, name: str, priors: Mapping[str, float],
                 likelihoods: Mapping[str, Mapping[str, float]], prior_strength: float = 4.0):
        if abs(sum(priors.values()) - 1) > 1e-6:
            raise ValueError("priors must sum to 1")
        for ev, row in likelihoods.items():
            missing = set(priors) - set(row)
            if missing:
                raise ValueError("likelihood %s missing hypotheses %s" % (ev, sorted(missing)))
            if not all(0 < p < 1 for p in row.values()):
                raise ValueError("likelihoods must be strictly between 0 and 1")
        self.name = name
        self.hypotheses = list(priors)
        self.authored_priors = dict(priors)
        self.authored_lik = {e: dict(r) for e, r in likelihoods.items()}
        self.strength = prior_strength
        # learned pseudo-counts
        self.h_counts: Dict[str, float] = {h: 0.0 for h in priors}
        self.e_counts: Dict[Tuple[str, str], List[float]] = {}  # (evidence, h) -> [true, total]

    # ---- inference -------------------------------------------------------
    def prior(self, h: str) -> float:
        n = sum(self.h_counts.values())
        a = self.strength * 5  # Dirichlet concentration for the authored prior
        return (a * self.authored_priors[h] + self.h_counts[h]) / (a + n)

    def likelihood(self, e: str, h: str) -> float:
        p0 = self.authored_lik[e][h]
        t, n = self.e_counts.get((e, h), (0.0, 0.0))
        p = (self.strength * p0 + t) / (self.strength + n)
        return min(0.995, max(0.005, p))

    def posterior(self, evidence: Evidence) -> Dict[str, float]:
        logw = {h: math.log(self.prior(h)) for h in self.hypotheses}
        for e, v in evidence.items():
            if v is None or e not in self.authored_lik:
                continue
            for h in self.hypotheses:
                p = self.likelihood(e, h)
                logw[h] += math.log(p if v else 1 - p)
        m = max(logw.values())
        w = {h: math.exp(x - m) for h, x in logw.items()}
        z = sum(w.values())
        return {h: w[h] / z for h in self.hypotheses}

    def explain(self, evidence: Evidence, h: str, top: int = 4) -> List[Tuple[str, float]]:
        """Evidence items ranked by log-likelihood-ratio support for h versus the alternatives."""
        post = self.posterior(evidence)
        out = []
        for e, v in evidence.items():
            if v is None or e not in self.authored_lik:
                continue
            ph = self.likelihood(e, h)
            others = [(self.likelihood(e, g), post[g]) for g in self.hypotheses if g != h]
            z = sum(w for _, w in others) or 1.0
            po = sum(p * w for p, w in others) / z
            if not v:
                ph, po = 1 - ph, 1 - po
            out.append((("%s=%s" % (e, "true" if v else "false")), round(math.log(ph / max(po, 1e-9)), 3)))
        out.sort(key=lambda x: -abs(x[1]))
        return out[:top]

    # ---- learning --------------------------------------------------------
    def learn(self, evidence: Evidence, confirmed: str, weight: float = 1.0) -> None:
        if confirmed not in self.h_counts:
            return
        self.h_counts[confirmed] += weight
        for e, v in evidence.items():
            if v is None or e not in self.authored_lik:
                continue
            c = self.e_counts.setdefault((e, confirmed), [0.0, 0.0])
            c[0] += weight if v else 0.0
            c[1] += weight

    def provenance(self) -> Dict[str, object]:
        n = sum(self.h_counts.values())
        return {"model": self.name, "confirmed_cases": n,
                "learned_fraction_of_prior": round(n / (self.strength * 5 + n), 3) if n else 0.0,
                "note": "authored values are heuristic; learned counts come from verified remediation outcomes"}

    def state(self) -> Dict:
        return {"h": self.h_counts, "e": {"%s|%s" % k: v for k, v in self.e_counts.items()}}

    def load_state(self, st: Optional[Dict]) -> None:
        if not st:
            return
        for h, v in st.get("h", {}).items():
            if h in self.h_counts and isinstance(v, (int, float)) and v >= 0:
                self.h_counts[h] = float(v)
        for k, v in st.get("e", {}).items():
            e, _, h = k.partition("|")
            if e in self.authored_lik and h in self.h_counts and isinstance(v, list) and len(v) == 2:
                self.e_counts[(e, h)] = [float(v[0]), float(v[1])]


def entropy(dist: Mapping[str, float]) -> float:
    """Normalized Shannon entropy in [0,1]; 1 = maximally uncertain."""
    ps = [p for p in dist.values() if p > 0]
    if len(dist) < 2:
        return 0.0
    return -sum(p * math.log(p) for p in ps) / math.log(len(dist))


def top(dist: Mapping[str, float]) -> Tuple[str, float]:
    h = max(dist, key=dist.get)
    return h, dist[h]
