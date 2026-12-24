"""The local GGUF model in about half the memory; same file, quantization, temperature, token limit and answers.

What differs from ``LlamaCppProvider``, and why (measurements: docs/PERFORMANCE.md):

    context 4096 instead of 8192   the attention cache is reserved in full, and EfficientPlanner's questions are short.
                                   A longer question reopens the model once with the original size; it is never cut.
    weights read, not mapped       llama.cpp rearranges weights for the processor. With a mapped file the original pages
                                   stay resident beside the rearranged copy; reading keeps only the copy.
    threads                        as many as the CPUs this process may use, not as many as the computer has.
    memory check                   a model that does not fit is reported as unavailable, so the router goes on to the
                                   next tier instead of driving the computer into swapping.
    ``gpu="auto"`` (optional)      offloads the layers if the installed llama.cpp was built for a GPU of any vendor; if
                                   that fails, the model runs on the CPU. Off by default: not measured on a GPU yet,
                                   and other arithmetic can give other answers.
    ``warm_up`` (optional)         loads the model and the unchanging instructions in a background thread, so the first
                                   question does not wait for that. Off unless called: it holds the model's memory.

Tried and left out, because they gained nothing here: fewer threads, flash attention, stopping at the end of the JSON.
"""
from __future__ import annotations

import threading
import time
from typing import Any, List, Optional, Tuple

from . import resources
from ..engineering.providers import Completion, LlamaCppProvider, Message


class TunedLlamaProvider(LlamaCppProvider):
    LARGE = 8192                                       # the context of the original provider

    def __init__(self, model_path: str, n_ctx: int = 4096, n_threads: Optional[int] = None, label: str = "",
                 use_mmap: bool = False, gpu: str = "off", gpu_layers: int = -1) -> None:
        if gpu not in ("off", "auto"):
            raise ValueError("gpu must be 'off' or 'auto'")
        super().__init__(model_path, n_ctx=n_ctx, n_threads=n_threads, label=label)
        self.use_mmap = use_mmap
        self.gpu, self.gpu_layers = gpu, gpu_layers      # -1: all layers
        self.device = "cpu"
        self.gpu_error = ""
        self.reopened = 0

    def available(self) -> Tuple[bool, str]:
        ok, why = super().available()
        if not ok or self._llm is not None:
            return ok, why
        left = resources.memory_left()
        need = resources.model_memory(self.model_path, self.n_ctx)
        if left is not None and need > left and not (self.gpu == "auto" and resources.gpu_supported()):
            return False, "not enough free memory for %s: about %d MiB needed, %d MiB free" % (
                self.label, need // resources.MIB, left // resources.MIB)
        return ok, why

    def _load(self) -> Any:
        if self._llm is None:
            from llama_cpp import Llama
            t0 = time.monotonic()
            kw = {"model_path": self.model_path, "n_ctx": self.n_ctx, "use_mmap": self.use_mmap, "verbose": False,
                  "n_threads": self.n_threads or max(1, int(resources.measure().cpus))}
            self.device = "cpu"
            if self.gpu == "auto" and resources.gpu_supported():
                try:
                    self._llm = Llama(n_gpu_layers=self.gpu_layers, **kw)
                    self.device = "gpu"
                except Exception as e:                               # no device, no driver, not enough video memory
                    self.gpu_error = "%s: %s" % (type(e).__name__, str(e)[:200])
            if self._llm is None:
                self._llm = Llama(**kw)
            self.load_seconds = round(time.monotonic() - t0, 1)
        return self._llm

    def warm_up(self, system: str = "") -> threading.Thread:
        """Load in the background; with ``system``, also compute the instructions every question starts with."""
        def run() -> None:
            if self.available()[0]:
                self.complete([{"role": "system", "content": system}, {"role": "user", "content": "-"}], max_tokens=1)
        t = threading.Thread(target=run, name="kinora-llm-warm-up", daemon=True)
        t.start()
        return t

    def complete(self, messages: List[Message], max_tokens: int = 512, temperature: float = 0.0) -> Completion:
        t0 = time.monotonic()
        c = super().complete(messages, max_tokens, temperature)
        cut = c.ok and self.n_ctx < self.LARGE and c.prompt_tokens + c.completion_tokens >= self.n_ctx
        if cut or (not c.ok and "context window" in (c.error or "") and self.n_ctx < self.LARGE):
            with self._lock:
                if self.n_ctx < self.LARGE:
                    self._llm.close()
                    self._llm, self.n_ctx, self.reopened = None, self.LARGE, self.reopened + 1
            c = super().complete(messages, max_tokens, temperature)
            c.latency_ms = int((time.monotonic() - t0) * 1000)
        return c
