"""One-pass hypothesis ranking with the same result as ``knowledge.rank`` + ``knowledge.supported``.

``knowledge.kb_scores`` runs every symptom expression twice (once for the scores, once to see whether all of them are
zero) and ``supported`` runs some a third time. ``decide`` runs each once. The loop calls ``knowledge`` directly, so
this cannot be injected: it exists to measure what the two-line change proposed to the owners in
docs/PERFORMANCE_HANDOFF.md is worth, and to prove that the change alters no decision.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

from ..engineering import knowledge as K


def decide(text: str, neural: Optional[Dict[str, float]] = None, neural_lambda: float = 0.0,
           memory: Optional[Dict[str, float]] = None, memory_lambda: float = 0.0, floor: float = 0.05,
           exclude: Sequence[str] = (), threshold: float = 0.2,
           ) -> Tuple[List[Tuple[str, float]], Optional[Tuple[str, float]]]:
    score = {m.id: m.score(text) for m in K.MECHANISMS}
    logs = {m.id: math.log(m.prior) + (score[m.id] if score[m.id] > 0 else -2.0) for m in K.MECHANISMS}
    logs[K.UNKNOWN] = math.log(0.02) + (2.0 if max(score.values()) == 0 else 0.0)
    for mid in list(logs):
        if neural and neural_lambda > 0:
            logs[mid] += neural_lambda * math.log(floor + neural.get(mid, 0.0))
        if memory and memory_lambda > 0:
            logs[mid] += memory_lambda * math.log(floor + memory.get(mid, 0.0))
    for x in exclude:
        logs.pop(x, None)
    mx = max(logs.values())
    z = sum(math.exp(v - mx) for v in logs.values())
    ranking = sorted(((k, math.exp(v - mx) / z) for k, v in logs.items()), key=lambda kv: -kv[1])
    for mid, p in ranking:
        if mid != K.UNKNOWN and p >= 0.01 and (
                score.get(mid, 0) > 0 or (neural and neural.get(mid, 0.0) >= threshold)
                or (memory and memory.get(mid, 0.0) >= threshold)):
            return ranking, (mid, p)
    return ranking, None
