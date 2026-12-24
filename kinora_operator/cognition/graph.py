"""Dependency graph for root-cause localisation and blast-radius estimation."""
from __future__ import annotations

from typing import Dict, Iterable, List, Mapping, Set


class DependencyGraph:
    def __init__(self):
        self.kind: Dict[str, str] = {}
        self.deps: Dict[str, Set[str]] = {}

    def add(self, node: str, kind: str = "component", depends_on: Iterable[str] = ()) -> None:
        self.kind.setdefault(node, kind)
        self.deps.setdefault(node, set())
        for d in depends_on:
            self.kind.setdefault(d, "component")
            self.deps.setdefault(d, set())
            self.deps[node].add(d)

    def merge(self, other: "DependencyGraph") -> None:
        for n, ds in other.deps.items():
            self.add(n, other.kind.get(n, "component"), ds)

    def upstream(self, node: str) -> Set[str]:
        seen, stack = set(), list(self.deps.get(node, ()))
        while stack:
            n = stack.pop()
            if n not in seen:
                seen.add(n)
                stack.extend(self.deps.get(n, ()))
        return seen

    def downstream(self, node: str) -> Set[str]:
        return {n for n in self.deps if node in self.upstream(n)}

    def topo_order(self) -> List[str]:
        """Dependencies first. Raises ValueError on a cycle."""
        order, state = [], {}

        def visit(n, path):
            if state.get(n) == 2:
                return
            if state.get(n) == 1:
                raise ValueError("dependency cycle: " + " -> ".join(path + [n]))
            state[n] = 1
            for d in sorted(self.deps.get(n, ())):
                visit(d, path + [n])
            state[n] = 2
            order.append(n)
        for n in sorted(self.deps):
            visit(n, [])
        return order

    def root_causes(self, p_fail: Mapping[str, float], threshold: float = 0.5) -> List[Dict]:
        """Rank failing nodes by P(local fault) = P(fail) * prod(1 - P(fail of direct deps)).

        A failing node whose dependencies are healthy is the likely origin; a failing node
        beneath a failing dependency is more likely a symptom.
        """
        out = []
        for n in self.topo_order():
            pf = p_fail.get(n)
            if pf is None or pf < threshold:
                continue
            local = pf
            for d in self.deps.get(n, ()):
                local *= 1 - p_fail.get(d, 0.0)
            out.append({"node": n, "p_fail": round(pf, 3), "p_local": round(local, 3),
                        "blast_radius": len(self.downstream(n))})
        out.sort(key=lambda x: -x["p_local"])
        return out

    def to_dict(self) -> Dict:
        return {n: {"kind": self.kind[n], "depends_on": sorted(ds)} for n, ds in self.deps.items()}
