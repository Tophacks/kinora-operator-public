"""What this process may really use, and how to divide it: CPUs, memory, optionally a GPU.

``os.cpu_count()`` and the installed memory overstate a container, a systemd service with ``CPUQuota``/``MemoryMax`` or
a process pinned to some CPUs. ``measure`` reads the effective limits; what a system does not reveal is ``None``, and
nothing is refused because of an unknown value.

``plan`` turns them into numbers: how many independent objectives to run side by side, how many threads the local model
gets, and whether it fits at all. It only allocates. It starts nothing, and it cannot grant a permission.
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

MIB = 2 ** 20
RESERVE = 512 * MIB                  # left to the rest of the system
PER_OBJECTIVE = 256 * MIB            # one agent and the project processes it starts; raise it for heavy builds


@dataclass(frozen=True)
class Resources:
    cpus: float                      # usable CPUs, fractions from quotas included
    memory: Optional[int]            # bytes that can still be taken without swapping
    gpu: bool = False                # the installed llama.cpp can use one


def _read(path: str) -> Optional[str]:
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def _cgroup_dirs(controller: str, proc: str, sys_: str) -> List[Tuple[str, bool]]:
    """(folder, is version 2) of this process's control group and all groups around it."""
    out: List[Tuple[str, bool]] = []
    for line in (_read(os.path.join(proc, "self", "cgroup")) or "").splitlines():
        _, names, path = (line.split(":", 2) + ["", ""])[:3]
        v2 = names == ""
        if not v2 and controller not in names.split(","):
            continue
        base = sys_ if v2 else os.path.join(sys_, controller)
        parts = [p for p in path.split("/") if p and p != ".."]
        out += [(os.path.join(base, *parts[:i]), v2) for i in range(len(parts), -1, -1)]
    return out


def cpu_quota(proc: str = "/proc", sys_: str = "/sys/fs/cgroup") -> Optional[float]:
    found = []
    for d, v2 in _cgroup_dirs("cpu", proc, sys_):
        if v2:
            quota, period = ((_read(os.path.join(d, "cpu.max")) or "").split() + ["", ""])[:2]
        else:
            quota, period = _read(os.path.join(d, "cpu.cfs_quota_us")) or "", _read(os.path.join(d, "cpu.cfs_period_us")) or ""
        if quota.isdigit() and period.isdigit() and int(period):
            found.append(int(quota) / int(period))
    return min(found) if found else None


def memory_left(proc: str = "/proc", sys_: str = "/sys/fs/cgroup") -> Optional[int]:
    """The least of what the system and every surrounding control group still have to give."""
    left = []
    for line in (_read(os.path.join(proc, "meminfo")) or "").splitlines():
        if line.startswith("MemAvailable:"):
            left.append(int(line.split()[1]) * 1024)
    for d, v2 in _cgroup_dirs("memory", proc, sys_):
        limit = _read(os.path.join(d, "memory.max" if v2 else "memory.limit_in_bytes")) or ""
        used = _read(os.path.join(d, "memory.current" if v2 else "memory.usage_in_bytes")) or ""
        if limit.isdigit() and used.isdigit() and int(limit) < 2 ** 60:
            cache = [int(l.split()[1]) for l in (_read(os.path.join(d, "memory.stat")) or "").splitlines()
                     if l.startswith("inactive_file ")]                       # page cache is given back on demand
            left.append(max(0, int(limit) - int(used) + sum(cache)))
    if not left and os.name == "nt":
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in (
                "total", "available", "total_page", "available_page", "total_virtual", "available_virtual", "extended")]
        s = Status()
        s.length = ctypes.sizeof(s)
        if ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(s)):
            left.append(int(s.available))
    return min(left) if left else None


def gpu_supported() -> bool:
    """Whether the installed llama.cpp was built for some GPU (CUDA, Vulkan, Metal, ROCm, ...). No vendor library is
    imported, needed or named; without llama-cpp-python the answer is no."""
    try:
        import llama_cpp
        return bool(llama_cpp.llama_supports_gpu_offload())
    except Exception:                                                # not installed, broken or too old to say
        return False


def measure(gpu: bool = False) -> Resources:
    try:
        cpus = float(len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        cpus = float(os.cpu_count() or 1)
    quota = cpu_quota()
    return Resources(min(cpus, quota) if quota else cpus, memory_left(), gpu_supported() if gpu else False)


def model_memory(path: str, n_ctx: int = 4096) -> int:
    """Upper estimate for running a GGUF file from memory: weights, attention cache and buffers. Measured for
    Qwen3-4B Q4_K_M at 4096: 3.5 GiB resident including Python; this formula gives 3.7."""
    return int(os.path.getsize(path) * 1.1 + n_ctx * 256 * 1024 + 100 * MIB)


def workers(objectives: int, r: Resources, per_objective: int = PER_OBJECTIVE) -> int:
    """Independent objectives to run at once: at most two per CPU, because an objective mostly waits for the service
    it has started, and no more than fit into memory. At least one."""
    fit = max(1, int(2 * r.cpus))
    if r.memory is not None:
        fit = min(fit, max(1, (r.memory - RESERVE) // max(1, per_objective)))
    return max(1, min(objectives, int(fit)))


def plan(objectives: int = 1, model_path: str = "", n_ctx: int = 4096, r: Optional[Resources] = None) -> Dict[str, Any]:
    r = r or measure()
    out: Dict[str, Any] = {"resources": asdict(r), "model_fits": None, "model_threads": max(1, int(r.cpus))}
    left = r
    if model_path:
        need = model_memory(model_path, n_ctx)
        out["model_bytes"] = need
        if r.memory is not None:
            out["model_fits"] = need + RESERVE <= r.memory
            if out["model_fits"]:                                    # the model is shared, its memory is taken once
                left = Resources(r.cpus, r.memory - need, r.gpu)
    out["workers"] = workers(objectives, left)
    return out
