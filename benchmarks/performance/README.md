# Performance benchmarks

Every benchmark compares **arms** on identical tasks, the same computer and the same quality checks:

* `baseline`: the agent as it was at the starting commit `3c0d804`, with its shipped defaults
* `optimized`: the same loop, executor, approvals and skills, with the adapters of `kinora_operator/performance`

Each result file in `results/` records the computer, Python version, commit, and `shared_runtime_unchanged_since_start`.
While that is `true`, the baseline arm really is the starting commit's code.

| Benchmark | Measures | Time on 4 CPUs |
|---|---|---|
| `startup` | launch to agent ready, fresh process per sample, with and without compiled bytecode, warm and cold disk cache | 1 min |
| `decision` | evidence to repair hypothesis, with 0 to 10,000 remembered procedures | 1 min |
| `loop_e2e` | whole repairs of generated services without a language model; sequential and parallel | 1 min |
| `llm_e2e` | whole repairs with a real local model: tokens, calls, latency, completion time, memory, success | about 8 to 16 min per seed and arm |
| `deploy` | the Linux package's start-up as installed; updates with injected faults | 1 min |

## Reproduce

Run them one at a time on an otherwise idle computer. Python 3.9 or newer; no packages are needed except for `llm_e2e`.

```bash
python3 -m unittest tests.performance.test_adapters
```

```bash
python3 -m benchmarks.performance.startup --arms baseline,optimized --n 20
```

```bash
python3 -m benchmarks.performance.decision --arms baseline,optimized,proposed
```

```bash
python3 -m benchmarks.performance.loop_e2e --arms baseline,optimized,parallel --n 16
```

```bash
python3 -m benchmarks.performance.deploy
```

`startup --disk-cold 5` also drops the page cache before each sample (Linux, root). `deploy` needs Linux with
`dpkg-deb` and `openssl`; it installs nothing on the computer.

The model benchmark needs `llama-cpp-python` (0.3.38 was used, built from source) and the model file
`Qwen3-4B-Q4_K_M.gguf` from `Qwen/Qwen3-4B-GGUF`, SHA-256
`7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5`:

```bash
python3 -m benchmarks.performance.llm_e2e --model Qwen3-4B-Q4_K_M.gguf --arms baseline,optimized --seeds 8001,8002,8003 --fresh
```

It uses the task families of `benchmarks/engineering_suite.py`, including their graders. Internet research is off in
both arms, because third-party servers would make runs differ. Seeds 101 and 102 were used while developing the
adapters. Seeds 7001 to 7003 (first evaluation, memory kept between seeds) revealed a regression; the final evaluation
therefore uses seeds 8001 to 8003 and `--fresh`, an empty memory and router ledger for every seed.

Print all tables from the result files, optionally with prices:

```bash
python3 -m benchmarks.performance.report
```

Success is decided by each task's own grader, never by the agent's claim. The two are counted separately. A task that fails faster is not an improvement: the report therefore has its own table of the tasks
that both arms solved.
