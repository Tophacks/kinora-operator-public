"""The diagnosis network without the cost of parsing it as JSON at every start.

``FastDiagnosisNet`` computes the same sums in the same order as ``neural.DiagnosisNet``, so its outputs are equal.
Weights live in two flat ``array('d')`` buffers instead of 200,000 Python float objects. With ``cache_dir`` the
parsed weights are kept in a binary file named after the SHA-256 of the model file; the model file itself is still
read and hashed at every load, so a changed, updated or rolled-back model never meets a stale cache, and a damaged
cache file is ignored and rewritten.

Only the v1 feature set of the released models is implemented here. For any other model (the research checkpoints use
v3) ``load`` returns the ordinary ``DiagnosisNet``: slower, but never a wrong answer.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import struct
import sys
import tempfile
from array import array
from operator import mul
from typing import Any, Dict, List, Optional

from ..engineering.knowledge import normalize
from ..engineering.neural import CONTRACT, DiagnosisNet, features

MAGIC = b"KNRFAST1"


class FastDiagnosisNet(DiagnosisNet):
    def __init__(self, meta: Dict[str, Any], w1: array, b1: List[float], w2t: array, b2: List[float]) -> None:
        self.meta, self._w1, self.b1, self._w2t, self.b2 = meta, w1, list(b1), w2t, list(b2)
        self.labels = meta["labels"]
        self.T = float(meta.get("temperature", 1.0))
        self._h = len(self.b1)
        self._cols = [w2t[k * self._h:(k + 1) * self._h] for k in range(len(self.b2))]
        self._hash: Dict[str, int] = {}
        self.featurize, self.coverage, self._np = features, None, None      # attributes the parent class defines

    # the nested-list views the training and export code uses
    @property
    def W1(self) -> List[List[float]]:
        return [self._w1[i:i + self._h].tolist() for i in range(0, len(self._w1), self._h)]

    @property
    def W2(self) -> List[List[float]]:
        return [[c[j] for c in self._cols] for j in range(self._h)]

    def _features(self, text: str) -> Dict[int, float]:
        """neural.features, remembering the hash of each word and word pair."""
        dim, memo = self.meta["dim"], self._hash
        toks = normalize(text).split()
        if len(memo) > 50_000:
            memo.clear()
        out: Dict[int, float] = {}
        for g in toks + ["%s %s" % ab for ab in zip(toks, toks[1:])]:
            h = memo.get(g)
            if h is None:
                h = memo[g] = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=4).digest(), "big") % dim
            out[h] = out.get(h, 0.0) + 1.0
        for k in out:
            out[k] = 1.0 + math.log(out[k])
        n = math.sqrt(sum([v * v for v in out.values()])) or 1.0
        return {k: v / n for k, v in out.items()}

    def logits(self, text: str) -> List[float]:
        h, w1, n = self.b1, self._w1, self._h
        for i, v in self._features(text).items():
            h = [a + v * w for a, w in zip(h, w1[i * n:i * n + n])]
        h = [a if a > 0.0 else 0.0 for a in h]
        return [b + sum(map(mul, h, c)) for b, c in zip(self.b2, self._cols)]

    # ---- loading -------------------------------------------------------------------------------------------------
    @classmethod
    def load(cls, path: str, cache_dir: Optional[str] = None) -> DiagnosisNet:
        with open(path, "rb") as f:
            raw = f.read()
        digest = hashlib.sha256(raw).digest()
        cached = os.path.join(cache_dir, "diagnosis-%s.bin" % digest.hex()[:24]) if cache_dir else None
        if cached:
            net = cls._read(cached, digest)
            if net is not None:
                return net
        blob = json.loads(raw)
        meta = blob["meta"]
        if meta.get("contract") != CONTRACT:
            raise ValueError("not a %s model" % CONTRACT)
        if meta.get("features", "v1") != "v1" or blob.get("coverage"):
            return DiagnosisNet.load(path)
        w1 = array("d", [v for row in blob["W1"] for v in row])
        w2 = blob["W2"]
        w2t = array("d", [row[k] for k in range(len(blob["b2"])) for row in w2])
        net = cls(meta, w1, blob["b1"], w2t, blob["b2"])
        if cached:
            net._write(cached, digest)
        return net

    def _write(self, path: str, digest: bytes) -> None:
        head = json.dumps({"meta": self.meta, "b1": self.b1, "b2": self.b2, "w1": len(self._w1), "w2": len(self._w2t),
                           "byteorder": sys.byteorder}).encode()
        body = struct.pack("<I", len(head)) + head + self._w1.tobytes() + self._w2t.tobytes()
        tmp = None
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".diagnosis-")
            with os.fdopen(fd, "wb") as f:
                f.write(MAGIC + digest + hashlib.sha256(body).digest() + body)
            os.replace(tmp, path)
        except OSError:                              # a read-only or full disk only costs the speed-up
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    @classmethod
    def _read(cls, path: str, digest: bytes) -> Optional["FastDiagnosisNet"]:
        try:
            with open(path, "rb") as f:
                data = f.read()
            if data[:8] != MAGIC or data[8:40] != digest or hashlib.sha256(data[72:]).digest() != data[40:72]:
                return None
            n = struct.unpack("<I", data[72:76])[0]
            head = json.loads(data[76:76 + n])
            if head["byteorder"] != sys.byteorder or head["meta"].get("contract") != CONTRACT:
                return None
            w1, w2t = array("d"), array("d")
            at = 76 + n
            w1.frombytes(data[at:at + 8 * head["w1"]])
            w2t.frombytes(data[at + 8 * head["w1"]:])
            if len(w1) != head["w1"] or len(w2t) != head["w2"]:
                return None
            return cls(head["meta"], w1, head["b1"], w2t, head["b2"])
        except (OSError, ValueError, KeyError, struct.error):
            return None
