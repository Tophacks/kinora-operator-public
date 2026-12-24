"""Finding out why something fails before trying to change it again.

An ``Inquiry`` holds competing explanations (hypotheses) with a probability each, and experiments that only observe. An
experiment says how likely each of its outcomes is under every hypothesis; Bayes' rule does the rest. The next one is
always the experiment with the largest expected reduction of uncertainty per minute. It ends when one explanation is
clear enough, when no experiment is worth its cost, or when the budget is used up.

Bounded on purpose: an experiment runs at most once, a budget in minutes and a stop signal are checked before each one,
and the caller supplies only observations (the project's own check, on the project or on a copy). A conclusion decides
what to do next and what to tell the owner; it never lifts a constraint.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

FLOOR = 0.01           # no single observation rules an explanation out completely


@dataclass
class Experiment:
    name: str
    title: str
    minutes: float
    likelihood: Dict[str, Dict[str, float]]                    # hypothesis -> outcome -> probability
    run: Callable[[], Tuple[str, str]]                         # -> (outcome, what was seen); outcome "" = inconclusive


@dataclass
class Inquiry:
    belief: Dict[str, float]                                   # hypothesis -> probability
    experiments: List[Experiment]
    clear: float = 0.85
    min_bits: float = 0.05                                     # less expected information than this is not worth a run
    log: List[Dict[str, Any]] = field(default_factory=list)
    spent: float = 0.0

    def __post_init__(self) -> None:
        z = sum(self.belief.values())
        self.belief = {h: p / z for h, p in self.belief.items()}

    @staticmethod
    def entropy(b: Dict[str, float]) -> float:
        return -sum(p * math.log2(p) for p in b.values() if p > 0)

    @staticmethod
    def _chance(e: Experiment, h: str, outcome: str) -> float:
        return max(FLOOR, e.likelihood.get(h, {}).get(outcome, 0.0))

    def posterior(self, e: Experiment, outcome: str) -> Dict[str, float]:
        b = {h: p * self._chance(e, h, outcome) for h, p in self.belief.items()}
        z = sum(b.values())
        return {h: p / z for h, p in b.items()}

    def gain(self, e: Experiment) -> float:
        """Expected information in bits."""
        outcomes = {o for row in e.likelihood.values() for o in row}
        total = 0.0
        for o in outcomes:
            total += sum(p * self._chance(e, h, o) for h, p in self.belief.items()) * self.entropy(self.posterior(e, o))
        return self.entropy(self.belief) - total

    def next(self, budget: float) -> Optional[Experiment]:
        done = {x["experiment"] for x in self.log}
        todo = [(self.gain(e) / max(0.01, e.minutes), self.gain(e), e) for e in self.experiments
                if e.name not in done and self.spent + e.minutes <= budget]
        todo = [x for x in todo if x[1] >= self.min_bits]
        return max(todo, key=lambda x: x[0])[2] if todo else None

    def best(self) -> Tuple[str, float]:
        return max(self.belief.items(), key=lambda x: x[1])

    def investigate(self, budget: float, stopped: Callable[[], bool] = lambda: False) -> Optional[str]:
        """The explanation the evidence supports, or None if it stays open."""
        while not stopped() and self.best()[1] < self.clear:
            e = self.next(budget)
            if e is None:
                break
            outcome, seen = e.run()
            self.spent += e.minutes
            if stopped():                                      # cut short: whatever it returned means nothing
                return None
            bits = self.entropy(self.belief)
            if outcome:
                self.belief = self.posterior(e, outcome)
            self.log.append({"experiment": e.name, "title": e.title, "outcome": outcome or "inconclusive", "seen": seen[:300],
                             "bits": round(bits - self.entropy(self.belief), 3),
                             "belief": {h: round(p, 3) for h, p in self.belief.items()}})
        h, p = self.best()
        return h if p >= self.clear and any(x["outcome"] != "inconclusive" for x in self.log) else None


def failure_inquiry(rerun: Callable[[], Tuple[str, str]], alone: Optional[Callable[[], Tuple[str, str]]],
                    history: Optional[Callable[[], Tuple[str, str]]], minutes: float,
                    belief: Optional[Dict[str, float]] = None) -> Inquiry:
    """Why does this project's check fail although every repair that fits was tried?

        steady         the same input fails the same way, and no working version is known
        intermittent   it fails only sometimes: a passing run proves nothing, and a failing one blames the wrong repair
        order          the failing test passes on its own: another test leaves something behind
        recent         it worked at an earlier commit: a known change broke it
    """
    experiments = [Experiment("rerun", "run the unchanged check again", 3 * minutes, {
        "steady": {"same": 0.98, "varies": 0.02}, "recent": {"same": 0.98, "varies": 0.02},
        "order": {"same": 0.95, "varies": 0.05}, "intermittent": {"same": 0.15, "varies": 0.85}}, rerun)]
    if alone is not None:
        experiments.append(Experiment("alone", "run only the failing test, three times", minutes, {
            "steady": {"fails": 0.98, "passes": 0.005, "varies": 0.01}, "recent": {"fails": 0.98, "passes": 0.005, "varies": 0.01},
            "order": {"fails": 0.02, "passes": 0.96, "varies": 0.02},
            "intermittent": {"fails": 0.2, "passes": 0.25, "varies": 0.55}}, alone))
    if history is not None:
        experiments.append(Experiment("history", "run the check on earlier commits, in a copy", 5 * minutes, {
            "steady": {"never worked": 0.98, "worked before": 0.02}, "recent": {"never worked": 0.02, "worked before": 0.98},
            "order": {"never worked": 0.6, "worked before": 0.4},
            "intermittent": {"never worked": 0.4, "worked before": 0.6}}, history))
    prior = belief or {"steady": 0.55, "recent": 0.2 if history else 0.02, "order": 0.1 if alone else 0.02, "intermittent": 0.15}
    return Inquiry(dict(prior), experiments)
