"""Procedural memory whose recall does not slow down with every procedure learned.

``EngineeringMemory.recall`` reads every stored procedure and splits its token list for each decision. ``IndexedMemory``
returns the same votes from an index held in memory:

* for each token, an integer whose bit r says "procedure r contains this token";
* the number of shared tokens of *all* procedures is computed at once by adding those integers bitwise (a carry-save
  adder: plane i holds bit i of every count);
* only procedures that can still reach the best k are scored, in decreasing order of shared tokens, with the same
  arithmetic as the original. The search stops when no remaining procedure can beat the current k-th best.

SQLite stays the single source of truth. The index is built on first use, updated by ``record``, dropped by every other
change this object makes (withdrawing, revising, forgetting, pruning), and rebuilt when another connection changed the
database (``PRAGMA data_version``). A procedure that was withdrawn is therefore never recalled from the index.
"""
from __future__ import annotations

import heapq
import time
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from ..engineering.memory import TEST_FILE, EngineeringMemory, freshness, signature, tokens


class _Index:
    def __init__(self) -> None:
        self.rows: List[Tuple[str, int, str, str, int, int, float]] = []   # signature, token count, mechanism, os, ok, bad, last
        self.at: Dict[Tuple[str, str, str], int] = {}               # (signature, mechanism, os) -> row
        self.by_sig: Dict[str, List[int]] = {}
        self.post: Dict[str, int] = {}
        self.live = 0                                               # active procedures with at least one success

    def put(self, sig: str, toks: str, mech: str, os_: str, ok: int, bad: int, active: bool, last: float) -> None:
        r = self.at.get((sig, mech, os_))
        if r is None:
            r = len(self.rows)
            t = set(toks.split())
            self.at[(sig, mech, os_)] = r
            self.by_sig.setdefault(sig, []).append(r)
            self.rows.append((sig, len(t), mech, os_, ok, bad, last))
            bit = 1 << r
            for w in t:
                self.post[w] = self.post.get(w, 0) | bit
        else:
            old = self.rows[r]
            self.rows[r] = (sig, old[1], mech, os_, ok, bad, last)
        if active and ok > 0:
            self.live |= 1 << r
        else:
            self.live &= ~(1 << r)

    @classmethod
    def build(cls, rows) -> "_Index":
        """Same result as put() for every row, but sets bits in byte arrays instead of copying large integers."""
        ix = cls()
        rows = list(rows)
        size = len(rows) // 8 + 1
        bits: Dict[str, Any] = {}
        live = bytearray(size)
        for r, (sig, toks, mech, os_, ok, bad, status, last) in enumerate(rows):
            t = set(toks.split())
            ix.at[(sig, mech, os_)] = r
            ix.by_sig.setdefault(sig, []).append(r)
            ix.rows.append((sig, len(t), mech, os_, ok, bad, last))
            byte, mask = r >> 3, 1 << (r & 7)
            if status == "active" and ok > 0:
                live[byte] |= mask
            for w in t:
                b = bits.get(w)
                if b is None:
                    bits[w] = r                                      # most tokens occur once: no buffer needed
                else:
                    if type(b) is int:
                        buf = bytearray(size)
                        buf[b >> 3] |= 1 << (b & 7)
                        b = bits[w] = buf
                    b[byte] |= mask
        ix.post = {w: (1 << b if type(b) is int else int.from_bytes(b, "little")) for w, b in bits.items()}
        ix.live = int.from_bytes(live, "little")
        return ix

    def by_overlap(self, q: List[str], least: int) -> Iterator[Tuple[int, int]]:
        """(shared token count, bit set of the live procedures with that count), highest count first."""
        planes: List[int] = []
        for w in q:
            carry = self.post.get(w, 0) & self.live
            i = 0
            while carry:
                if i == len(planes):
                    planes.append(carry)
                    break
                planes[i], carry = planes[i] ^ carry, planes[i] & carry
                i += 1

        def walk(i: int, cand: int, high: int) -> Iterator[Tuple[int, int]]:
            if not cand or high + (1 << (i + 1)) - 1 < least:
                return
            if i < 0:
                yield high, cand
                return
            yield from walk(i - 1, cand & planes[i], high + (1 << i))
            yield from walk(i - 1, cand & ~planes[i], high)
        if planes:
            yield from walk(len(planes) - 1, self.live, 0)


def _bits(x: int) -> Iterator[int]:
    """Positions of the set bits, in time proportional to the bytes plus the bits."""
    for i, b in enumerate(x.to_bytes((x.bit_length() + 7) // 8, "little")):
        while b:
            low = b & -b
            yield (i << 3) + low.bit_length() - 1
            b ^= low


class IndexedMemory(EngineeringMemory):
    MIN_SIM = 0.25

    def __init__(self, path: str, procedures: Any = None) -> None:
        """``procedures``: an optional procedures.ProcedureStore told about edits and finished objectives."""
        super().__init__(path)
        self.procedures = procedures
        self._ix: Optional[_Index] = None
        self._version = -1

    def _data_version(self) -> int:
        return self.db.execute("PRAGMA data_version").fetchone()[0]

    def _index(self) -> _Index:
        v = self._data_version()
        if self._ix is None or v != self._version:
            self._ix = _Index.build(self.db.execute(
                "SELECT signature,tokens,mechanism,os,successes,failures,status,last_ts FROM procedures ORDER BY id"))
            self._version = v
        return self._ix

    # ---- writes: the original statement runs first, then the affected row is copied into the index ----------------
    def record(self, evidence: str, mechanism: str, skill: str, success: bool, env: Dict[str, str]) -> int:
        ref = super().record(evidence, mechanism, skill, success, env)
        if self._ix is not None:
            row = self.db.execute("SELECT signature,tokens,mechanism,os,successes,failures,status='active',last_ts FROM "
                                  "procedures "
                                  "WHERE signature=? AND mechanism=? AND os=?",
                                  (signature(evidence), mechanism, env.get("os", ""))).fetchone()
            self._ix.put(*row)
        return ref

    def mark_obsolete(self, min_failures: int = 3) -> int:
        self._ix = None
        return super().mark_obsolete(min_failures)

    def consolidate(self) -> int:
        self._ix = None
        return super().consolidate()

    def _actions(self) -> Set[Tuple[str, str]]:
        """(signature, stored action) of every learned action that worked and is not withdrawn."""
        if self.procedures is None:
            return set()
        return set(self.db.execute("SELECT signature,action FROM learned_actions WHERE status!='invalid' AND successes>0"))

    def _withdraw(self, before: Set[Tuple[str, str]]) -> None:
        """A template derived from an action goes when the action goes. The same action may be stored for several systems."""
        for sig, action in before - self._actions():
            self.procedures.withdraw(sig, action)

    def invalidate(self, table: str, ref: int, reason: str) -> bool:
        self._ix, before = None, self._actions()
        done = super().invalidate(table, ref, reason)
        self._withdraw(before)
        return done

    def forget(self, table: str, ref: int, reason: str = "") -> bool:
        self._ix, before = None, self._actions()
        done = super().forget(table, ref, reason)
        self._withdraw(before)
        return done

    def unlearn(self, lessons: List[Any], reason: str) -> int:
        self._ix, before = None, self._actions()
        n = super().unlearn(lessons, reason)
        self._withdraw(before)
        return n

    def revise(self, ref: int, mechanism: str, skill: str, reason: str) -> Optional[int]:
        self._ix = None
        return super().revise(ref, mechanism, skill, reason)

    def prune(self, max_rows: int = 5000, idle_days: float = 365.0) -> int:
        self._ix, before = None, self._actions()
        n = super().prune(max_rows, idle_days)
        self._withdraw(before)
        return n

    def record_action(self, evidence: str, action: Dict[str, Any], success: bool, env: Dict[str, str],
                      source: str) -> Optional[int]:
        path = str(action.get("path", "")).replace("\\", "/") if isinstance(action, dict) else ""
        if self.procedures is not None and not (success and TEST_FILE.search(path)):    # same rule as the parent class
            self.procedures.result(action, bool(success))
        return super().record_action(evidence, action, success, env, source)

    def save_episode(self, ep: Dict[str, Any]) -> int:
        if self.procedures is not None:
            self.procedures.finish(bool(ep.get("verified")), (ep.get("env") or {}).get("os", ""))
        return super().save_episode(ep)

    def close(self) -> None:
        if self.procedures is not None:
            self.procedures.close()
        super().close()

    # ---- recall ---------------------------------------------------------------------------------------------------
    def recall(self, evidence: str, env: Dict[str, str], k: int = 8) -> Dict[str, float]:
        ix = self._index()
        if not ix.live:
            return {}
        sig, os_now, now = signature(evidence), env.get("os"), time.time()
        best: List[Tuple[float, str]] = []                           # min-heap of the k best (weight, mechanism)

        def offer(r: int, sim: float) -> None:
            _, _, mech, os_, ok, bad, last = ix.rows[r]
            item = (sim * ((ok + 1) / (ok + bad + 2)) * freshness(last, now) * (1.0 if os_ == os_now else 0.7), mech)
            if len(best) < k:
                heapq.heappush(best, item)
            elif item > best[0]:
                heapq.heapreplace(best, item)
        same = 0
        for r in ix.by_sig.get(sig, ()):                             # the identical failure: similarity 1 by definition
            if ix.live >> r & 1:
                offer(r, 1.0)
                same |= 1 << r
        q = tokens(evidence)
        n = len(q)
        for shared, rows in ix.by_overlap(q, max(1, int(self.MIN_SIM * n))):
            # |q or t| >= |q|, so shared/n bounds the similarity, and the success rate, age and OS factor are at most 1
            if len(best) == k and shared / n < best[0][0]:
                break
            for r in _bits(rows & ~same):
                sim = shared / (n + ix.rows[r][1] - shared)
                if sim >= self.MIN_SIM:
                    offer(r, sim)
        best.sort(reverse=True)
        votes: Dict[str, float] = {}
        for w, m in best:
            votes[m] = votes.get(m, 0.0) + w
        z = sum(votes.values())
        return {m: v / z for m, v in votes.items()} if z else {}
