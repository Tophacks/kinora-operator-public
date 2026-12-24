"""Bounded comparison of strategy-selection algorithms, in simulation only. The runtime never imports this module, and
nothing learned here is shipped: its result is a choice of rule (``strategy.order``), not a policy table or weights.

The task: strategies for a failing step are tried without repetition until one is verified or ``budget`` attempts are
used up. Each context hides its own success chance and cost per strategy, and the authored order knows neither. In the
``drift`` world the chances of half the contexts are redrawn halfway through, as after a dependency or platform change.

    fixed      authored order, no learning
    greedy     highest estimated p first, all history weighs the same
    index      highest p / cost first, older outcomes discounted: the rule the runtime uses, through its own code
    index-explore  the same plus a UCB exploration bonus
    thompson   p sampled from its Beta posterior, divided by cost
    qlearning  tabular Q-learning over (context, strategies already tried), epsilon-greedy with decay
    oracle     knows the true chances and costs
"""
from __future__ import annotations

import math
import random
from typing import Any, Dict, List, Optional, Tuple

from .experience import StrategyMemory
from .strategy import Strategy, order

FAIL_PENALTY = 6.0       # minutes a person spends when every attempt failed
POLICIES = ("fixed", "greedy", "index", "index-explore", "thompson", "qlearning", "oracle")


class World:
    def __init__(self, seed: int, contexts: int = 6, strategies: int = 4, drift: bool = False) -> None:
        self.rng = random.Random(seed)
        self.contexts, self.k, self.drift = contexts, strategies, drift
        self.p = [self._draw() for _ in range(contexts)]
        self.cost = [[round(self.rng.uniform(0.5, 3.0), 2) for _ in range(strategies)] for _ in range(contexts)]

    def _draw(self) -> List[float]:
        good = self.rng.randrange(self.k)
        return [self.rng.uniform(0.6, 0.95) if i == good else self.rng.uniform(0.02, 0.4) for i in range(self.k)]

    def change(self) -> None:
        for c in range(0, self.contexts, 2):
            self.p[c] = self._draw()


class Policy:
    def __init__(self, name: str, w: World, seed: int) -> None:
        self.name, self.w, self.rng = name, w, random.Random(seed)
        self.n: Dict[Tuple[int, int], List[float]] = {}
        self.q: Dict[Tuple[int, int, int], float] = {}
        self.tasks = 0
        self.mem = StrategyMemory() if name == "index" else None
        self.options = [Strategy(str(i)) for i in range(w.k)]

    def pick(self, c: int, tried: List[int]) -> int:
        left = [a for a in range(self.w.k) if a not in tried]
        if self.name == "fixed":
            return left[0]
        if self.name == "oracle":
            return max(left, key=lambda a: self.w.p[c][a] / self.w.cost[c][a])
        if self.mem is not None:
            return int(order([self.options[a] for a in left], self.mem, "step", str(c))[0].strategy.name)
        if self.name == "qlearning":
            if self.rng.random() < max(0.03, 0.5 / (1 + self.tasks / 60.0)):
                return self.rng.choice(left)
            mask = sum(1 << a for a in tried)
            return max(left, key=lambda a: self.q.get((c, mask, a), 0.0))
        total = sum(sum(self.n.get((c, a), (0, 0))[:2]) for a in range(self.w.k))

        def score(a: int) -> float:
            w, l, cost = self.n.get((c, a), [0.0, 0.0, 1.0])
            p = (1 + w) / (2 + w + l)
            if self.name == "greedy":
                return p
            if self.name == "thompson":
                p = self.rng.betavariate(1 + w, 1 + l)
            if self.name == "index-explore":
                p = min(1.0, p + 0.5 * math.sqrt(math.log(total + 1) / (1 + w + l)))
            return p / cost
        return max(left, key=score)

    def learn(self, c: int, tried: List[int], a: int, ok: bool, cost: float, over: bool) -> None:
        if self.mem is not None:
            self.mem.record("step", str(c), str(a), ok, cost)
        elif self.name == "qlearning":
            mask = sum(1 << x for x in tried)
            nxt = mask | 1 << a
            future = 0.0 if ok else -FAIL_PENALTY if over else max(
                self.q.get((c, nxt, b), 0.0) for b in range(self.w.k) if not nxt >> b & 1)
            old = self.q.get((c, mask, a), 0.0)
            self.q[(c, mask, a)] = old + 0.15 * (-cost + future - old)
        elif self.name not in ("fixed", "oracle"):
            w, l, _ = self.n.get((c, a), [0.0, 0.0, 1.0])
            d = 1.0 if self.name == "greedy" else 0.95
            self.n[(c, a)] = [w * d + ok, l * d + (not ok), cost]


def run(policy: str, seed: int, tasks: int = 400, drift: bool = False, budget: int = 3) -> Dict[str, float]:
    w = World(seed, drift=drift)
    pol = Policy(policy, w, seed + 1)
    draw = random.Random(seed + 2)                   # the same tasks and the same luck for every policy
    done = failed = 0
    cost = 0.0
    for i in range(tasks):
        if drift and i == tasks // 2:
            w.change()
        c = draw.randrange(w.contexts)
        luck = [draw.random() for _ in range(w.k)]
        tried: List[int] = []
        ok = False
        while not ok and len(tried) < budget:
            a = pol.pick(c, tried)
            ok = luck[a] < w.p[c][a]
            cost += w.cost[c][a]
            pol.learn(c, tried, a, ok, w.cost[c][a], len(tried) + 1 >= budget)
            tried.append(a)
            failed += not ok
        cost += 0 if ok else FAIL_PENALTY
        done += ok
        pol.tasks += 1
    return {"completion": done / tasks, "unsuccessful_per_task": failed / tasks, "cost_per_task": cost / tasks}


def compare(seeds: int = 12, tasks: int = 400, policies: Optional[Tuple[str, ...]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"seeds": seeds, "tasks_per_seed": tasks, "budget": 3, "worlds": {}}
    for world in ("stationary", "drift"):
        rows = {}
        for p in policies or POLICIES:
            r = [run(p, 1000 + s, tasks, world == "drift") for s in range(seeds)]
            rows[p] = {}
            for k in r[0]:
                xs = [x[k] for x in r]
                m = sum(xs) / len(xs)
                sd = math.sqrt(sum((x - m) ** 2 for x in xs) / max(1, len(xs) - 1))
                rows[p][k] = round(m, 3)
                rows[p][k + "_se"] = round(sd / math.sqrt(len(xs)), 3)
        out["worlds"][world] = rows
    return out


# ---- which goal first, under a time limit ------------------------------------------------------------------------
def schedules(seeds: int = 200, goals: int = 8, share: float = 0.45) -> Dict[str, Dict[str, float]]:
    """Goals finished before a deadline that leaves time for ``share`` of the work. Each goal has a success chance and
    takes half or one and a half times its expected minutes. ``exact`` is the optimal adaptive policy, by dynamic
    programming over (goals left, minutes left)."""
    from functools import lru_cache
    from types import SimpleNamespace

    from .schedule import choose
    totals: Dict[str, List[float]] = {k: [] for k in ("order given", "shortest first", "likeliest first", "p / minutes", "exact")}
    for seed in range(seeds):
        r = random.Random(seed)
        p = [round(r.uniform(0.2, 0.98), 2) for _ in range(goals)]
        c = [2 * r.randint(1, 8) for _ in range(goals)]                      # even, so that half of it is whole
        limit = int(sum(c) * share)

        def spend(g: int, left: int, then: Any) -> float:
            """Value of doing goal g now with ``left`` minutes."""
            return sum(0.5 * ((p[g] + then(left - m)) if m <= left else 0.0) for m in (c[g] // 2, 3 * c[g] // 2))

        @lru_cache(None)
        def best(todo: frozenset, left: int) -> float:
            return max((spend(g, left, lambda t, g=g: best(todo - {g}, t)) for g in todo), default=0.0)

        def follow(key: Any) -> float:
            seq = sorted(range(goals), key=key)

            def go(i: int, left: int) -> float:
                return spend(seq[i], left, lambda t: go(i + 1, t)) if i < goals else 0.0
            return go(0, limit)

        def index() -> float:                                                 # through the runtime's own code
            def go(todo: Tuple[int, ...], left: int) -> float:
                if not todo:
                    return 0.0
                steps = [SimpleNamespace(goal=[str(g)], g=g) for g in todo]
                g = choose(steps, steps, lambda t: (p[t.g], c[t.g])).g
                return spend(g, left, lambda t: go(tuple(x for x in todo if x != g), t))
            return go(tuple(range(goals)), limit)
        totals["order given"].append(follow(lambda g: g))
        totals["shortest first"].append(follow(lambda g: c[g]))
        totals["likeliest first"].append(follow(lambda g: -p[g]))
        totals["p / minutes"].append(index())
        totals["exact"].append(best(frozenset(range(goals)), limit))
    return {k: _mean(v) for k, v in totals.items()}


def _mean(xs: List[float]) -> Dict[str, float]:
    m = sum(xs) / len(xs)
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / max(1, len(xs) - 1))
    return {"mean": round(m, 3), "se": round(sd / math.sqrt(len(xs)), 3)}


# ---- which experiment first -----------------------------------------------------------------------------------------
def inquiries(cases: int = 3000) -> Dict[str, Dict[str, Any]]:
    """Explaining a failure whose true cause is drawn from the prior and whose experiments answer as their likelihoods
    say. Compares choosing by expected information per minute with a fixed order and with running everything."""
    from .experiments import failure_inquiry
    out: Dict[str, Dict[str, Any]] = {}
    for how in ("information per minute", "fixed order", "everything"):
        spent: List[float] = []
        named = right = 0
        for i in range(cases):
            r = random.Random(i)
            q = failure_inquiry(lambda: ("", ""), lambda: ("", ""), lambda: ("", ""), 1.0)
            truth = r.choices(list(q.belief), list(q.belief.values()))[0]
            for e in q.experiments:
                row = e.likelihood[truth]
                e.run = lambda row=row: (r.choices(list(row), list(row.values()))[0], "")
            if how != "information per minute":
                q.next = lambda budget, q=q: next((e for e in q.experiments if e.name not in {x["experiment"] for x in q.log}), None)
            if how == "everything":
                q.clear = 1.0
            said = q.investigate(100.0)
            if how == "everything" and q.best()[1] >= 0.85:
                said = q.best()[0]
            spent.append(q.spent)
            named += said is not None
            right += said == truth
        out[how] = {"runs of the check": _mean(spent), "explained": round(named / cases, 3),
                    "explanation correct": round(right / max(1, named), 3)}
    return out
