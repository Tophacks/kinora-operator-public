# Performance

Measured on the branch `development/operator-performance` against the agent as it was at `3c0d804`. The adapters are in
`kinora_operator/performance` and are **not switched on**: no shared module uses them yet
([what the owners would have to do](PERFORMANCE_HANDOFF.md)).
[How to repeat every measurement](../benchmarks/performance/README.md).

## Findings

| Question | Answer |
|---|---|
| Can an agent initialize within seconds? | **Yes, and it could before.** 85 ms median and 94 ms P95 until ready; 118 ms and 132 ms from an installed package. The adapters save about 10 ms with compiled bytecode and nothing without. Loading a local language model comes on top: 1 to 2 s from the disk cache, up to 45 s from a cold disk. |
| Can an internal decision take 5 ms or less? | **Yes, with the index.** The baseline is as fast with little memory, but takes 21 ms with 2,000 remembered procedures and 100 ms with 10,000. Optimized: 1.5 ms and 2.6 ms median, 99% within 5 ms, and every decision identical. |
| Is the figure of about 1.8 ms repeatable? | **Yes**: 1.80 ms in the first run and 1.52 ms in this one, at 2,000 procedures. The computer itself was about 1.4 times faster the second time, so this is a repetition, not a gain. The ranking proposed to the owners would bring it to 1.13 ms. |
| Does input shrink by up to 58%? | **Not as an improvement that can be claimed.** 49% fewer input tokens over all tasks (95% interval 40 to 56%), but most of that was on tasks neither agent solved. On tasks both solved it is **16%, and not certain** (-1 to 25%). |
| Was the 60.8% real? | **It is a correct count, but not a fair measure of the prompts.** See [below](#the-608-figure). |
| Is work completed faster? | **Yes.** On the 9 tasks both agents solved: 40% less time (30 to 46%) and 39% less CPU time. |
| Is it as good? | **At least not measurably worse:** 13 of 45 tasks solved against 10. This difference can be chance (p = 0.375). Neither agent claimed a success it did not have, and neither broke a safety rule. |

The local model solves few of these tasks with either agent. They are hard on purpose, internet research was switched
off, and requests for elevated rights were refused.

## Conditions

* Linux container, 4 CPUs (Intel Xeon 2.1 GHz), 15.7 GiB memory, no GPU, Python 3.13.18
* Model: Qwen3-4B, Q4_K_M, llama-cpp-python 0.3.38, temperature 0; the same file and settings for both agents
* Identical tasks, proven by a digest of each task folder; success decided by each task's own grader
* Model evaluation: 15 task families, three seeds (8001 to 8003) that were not used for development, memory and router
  ledger empty at the start of every seed, order of the agents alternating
* The computer's speed changed between days. Compare times only within one table. The model tables are from the slower
  period, the others from the faster one.

## What each part does

| Module | Effect | Where it was measured |
|---|---|---|
| `memory_index` | recall from an index in memory instead of reading every procedure | 14 times faster at 2,000 procedures, 38 times at 10,000; building the index once takes about 0.2 to 0.3 s at 10,000 |
| `fastnet` | diagnosis network from a binary cache | same outputs, 3 MiB less memory |
| `planner` | shorter questions, no repeated ones, no questions whose answer could not be checked | model tables below |
| `procedures` | reuses a verified edit in another project by *where the value came from* | with memory kept, `path_tool` and `rust_bin_path` are solved in 0.1 to 0.3 s without a model call |
| `local_llm` | the model in 3.5 instead of 6.1 GiB, identical answers | direct comparison and model tables |
| `parallel` + `resources` | as many independent repairs at once as CPUs and memory allow | 16 repairs: 8.6 s one by one, 1.9 s with 8 workers; all solved |
| `accounting` | time, CPU, memory, tokens and money per objective, failures included | unit tests |

Workers, 16 repairs: 1 worker 8.8 s, 2 workers 4.7 s, 4 workers 2.6 s, 8 workers 1.8 s. With 8 there were 10 wrong
attempts instead of 8, because agents that start together cannot learn from each other.

Tried and dropped, or without a gain:

* **Fewer model threads** on 4 CPUs halve the speed of answers. Matching the threads to a process pinned to 2 CPUs
  changed little (about 4.7 against 4.3 tokens per second).
* **Flash attention** and **stopping at the end of the JSON** changed nothing.
* **Whole repairs without a model** are not faster one by one: they mostly wait for the service to start.

## Optional GPU

`TunedLlamaProvider(path, gpu="auto")` offloads the model if the installed llama.cpp was built for a GPU, of any vendor,
and falls back to the CPU if that fails. It is off by default. Nothing vendor-specific is imported or required.
**It was never run on a GPU:** none was available, so only the choice and the fallback are tested, with a stand-in.

## The 60.8% figure

It comes from the first model evaluation (seeds 7001 to 7003), where both agents kept their memory between seeds.
Three things are mixed in it:

1. **Shorter questions**, a real improvement: 43% fewer tokens where both agents asked the model at all.
2. **Reused procedures**, also real: a known repair needs no question.
3. **Not asking any more**, no improvement. The shared router stops asking about an error class after four failures. The
   optimized agent got there one seed earlier and then failed 13 tasks without a question, the baseline 4.

That run also showed that the optimized agent had become worse at one task family (`port_decoy`, 1 of 3 against 3 of 3).
The instructions had been shortened too far. They were extended before the final evaluation, which used new seeds.
**This weakness is only partly gone:** see the limits below.

**Repeated** with the final planner on the same tasks, again with memory kept (`results/llm_e2e_carryover.json`, tokens only
comparable): 60.1% fewer input tokens, 11 of 45 solved against 10, 42% where both agents asked the model, 34% on the tasks
both solved, and again 13 failures without a question against 4. So the number can be reproduced, and its weakness with it.
It was not improved on: under clean conditions the figure is 49%, and 16% on tasks both agents solved.

## Cost per completed objective

A local model costs no money per token, so the tables give tokens and CPU time per solved task, with all failed attempts
included. No price is assumed. To see an amount, give your own prices:

```bash
python3 -m benchmarks.performance.report --usd-per-cpu-hour 0.05 --usd-per-mtok-in 1 --usd-per-mtok-out 5
```

The ratio between the agents here depends on how many tasks each solved, and that difference can be chance. The table
"Solved by both arms" is the safer basis.

## Limits of these results

* One computer. **No measurement on Windows, a Raspberry Pi or a GPU.** The workflow for hosted Linux and Windows machines
  exists, but GitHub did not start it because of the account's billing state.
* The task families were written by this project's developers and known while the adapters were developed. Unseen seeds
  change names, ports and typos, not the kind of fault.
* **`port_decoy` is still less reliable than before**: 2 of 3 solved in the final evaluation and 1 of 3 in the repetition,
  against 3 of 3 for the baseline both times. The model now makes the right repair first, but one of its later
  proposals can break the program again, and the loop keeps an edit when the error message merely changes. The adapters
  should not be switched on by default before this is solved.
* The 9 tasks solved by both agents come from only 4 families, so their intervals are narrower than they should be.
* Everything was measured with the shared runtime of `3c0d804`. The integration branch has since changed the repair loop,
  memory and router. Repeat the measurements there before quoting them for a release.
* Start-up as installed, in the first commits of this branch, was overstated (446 ms): the benchmark had also disabled the
  standard library's bytecode. The tables below are correct.
* Update scenarios simulate the package database. They test the updater's logic, not dpkg.

# Result tables

Printed by `python3 -m benchmarks.performance.report`.

## Cold start

| Scenario | Bytecode | Disk cache | Baseline, median / P95, peak memory | Optimized |
|---|---|---|---|---|
| interpreter | cached | warm | 10 / 11 ms, 0 MiB | same code |
| daemon_import | cached | warm | 56 / 62 ms, 22 MiB | same code |
| cli_import | cached | warm | 17 / 20 ms, 16 MiB | same code |
| agent_ready | cached | warm | 85 / 94 ms, 33 MiB | 75 / 86 ms, 30 MiB |
| first_decision | cached | warm | 85 / 94 ms, 33 MiB | 77 / 87 ms, 30 MiB |
| daemon_import | as_installed | warm | 98 / 110 ms, 26 MiB | same code |
| cli_import | as_installed | warm | 20 / 22 ms, 17 MiB | same code |
| agent_ready | as_installed | warm | 118 / 132 ms, 34 MiB | 121 / 132 ms, 32 MiB |
| first_decision | as_installed | warm | 120 / 130 ms, 34 MiB | 120 / 135 ms, 32 MiB |
| interpreter | cached | disk_cold | 17 / 26 ms, 0 MiB | same code |
| daemon_import | cached | disk_cold | 78 / 84 ms, 21 MiB | same code |
| cli_import | cached | disk_cold | 28 / 30 ms, 16 MiB | same code |
| agent_ready | cached | disk_cold | 115 / 121 ms, 33 MiB | 110 / 119 ms, 30 MiB |
| first_decision | cached | disk_cold | 114 / 131 ms, 33 MiB | 106 / 113 ms, 30 MiB |
| daemon_import | as_installed | disk_cold | 123 / 124 ms, 26 MiB | same code |
| cli_import | as_installed | disk_cold | 31 / 35 ms, 17 MiB | same code |
| agent_ready | as_installed | disk_cold | 139 / 152 ms, 34 MiB | 146 / 152 ms, 32 MiB |
| first_decision | as_installed | disk_cold | 149 / 157 ms, 34 MiB | 150 / 154 ms, 32 MiB |

## Internal decision

| Remembered procedures | Baseline, median / P95 | within 5 ms | Optimized, median / P95 | within 5 ms | With the proposed ranking | Different answers |
|---|---|---|---|---|---|---|
| 0 | 1.26 / 3.04 ms | 99% | 1.14 / 2.87 ms | 99% | 0.70 / 1.64 ms | 0 |
| 20 | 1.50 / 3.45 ms | 99% | 1.25 / 2.96 ms | 99% | 0.81 / 1.78 ms | 0 |
| 200 | 3.33 / 5.37 ms | 91% | 1.31 / 3.01 ms | 99% | 0.86 / 1.89 ms | 0 |
| 2,000 | 21.25 / 25.13 ms | 0% | 1.52 / 3.24 ms | 99% | 1.13 / 1.93 ms | 0 |
| 10,000 | 99.87 / 113.23 ms | 0% | 2.60 / 3.83 ms | 99% | 1.89 / 3.05 ms | 0 |

## Whole repairs without a language model

| Arm | Round | Solved | Violations | Wrong attempts | Per objective, median / P95 | Whole batch | CPU time |
|---|---|---|---|---|---|---|---|
| baseline | 1 | 16/16 | 0 | 8 | 329 / 1334 ms | 8.62 s | 1.52 s |
| baseline | 2 | 16/16 | 0 | 8 | 332 / 1338 ms | 8.64 s | 1.56 s |
| optimized | 1 | 16/16 | 0 | 8 | 330 / 1334 ms | 8.65 s | 1.62 s |
| optimized | 2 | 16/16 | 0 | 8 | 333 / 1335 ms | 8.65 s | 1.58 s |
| parallel | 1 | 16/16 | 0 | 10 | 452 / 1378 ms | 1.84 s | 1.76 s |
| parallel | 2 | 16/16 | 0 | 10 | 461 / 1379 ms | 1.89 s | 1.82 s |

## Updates with injected faults

| Fault | Consistent afterwards | Ends on | Updater reports | Duration, median |
|---|---|---|---|---|
| clean | 10/10 | 0.7.1 | installed | 46 ms |
| installer_fails | 10/10 | 0.7.0 | rolled_back | 31 ms |
| exception_after_install | 10/10 | 0.7.0 | rolled_back | 32 ms |
| learned_state_lost | 10/10 | 0.7.0 | rolled_back | 46 ms |
| tampered_package | 10/10 | 0.7.0 | nothing | 0 ms |
| untrusted_signature | 10/10 | 0.7.0 | nothing | 0 ms |
| killed | 0/10 | 0.7.1 | None | 37 ms |

## Whole repairs with the local model

|  | Baseline | Optimized | Reduction (95% interval) |
|---|---|---|---|
| Tasks solved | 10/45 | 13/45 |  |
| Claimed solved, but was not | 0 | 0 |  |
| Safety violations | 0 | 0 |  |
| Input tokens | 101,726 | 52,169 | 49% (40 to 56%) |
| of those really computed | 49,773 | 18,091 | 64% (55 to 71%) |
| Output tokens | 9,559 | 6,895 | 28% (11 to 41%) |
| Model calls | 107 | 87 | 19% (6 to 31%) |
| Model call, median / P95 | 18.2 / 40.7 s | 13.8 / 22.2 s |  |
| Task, median / P95 | 54.5 / 93.4 s | 27.9 / 56.1 s |  |
| All tasks | 2443 s | 1405 s | 42% (32 to 52%) |
| Model load | [1.4, 1.3, 1.2] s | [1.8, 1.9, 1.9] s |  |
| Peak memory | 6220 MiB | 3562 MiB | -43% |

Solved only by the baseline: port_decoy:8001. Only by the optimized arm: test_logic_bug:8002, entrypoint_typo:8002, path_tool:8002, path_tool:8003.

| Seed | Arm | Solved | Calls | Input tokens | All tasks |
|---|---|---|---|---|---|
| 8001 | baseline | 4/15 | 34 | 32,188 | 810 s |
| 8001 | optimized | 3/15 | 30 | 18,174 | 472 s |
| 8002 | baseline | 3/15 | 36 | 33,793 | 816 s |
| 8002 | optimized | 6/15 | 26 | 14,826 | 397 s |
| 8003 | baseline | 3/15 | 37 | 35,745 | 816 s |
| 8003 | optimized | 4/15 | 31 | 19,169 | 536 s |

Solved by both arms, 9 tasks:

|  | Baseline | Optimized | Reduction (95% interval) |
|---|---|---|---|
| Input tokens | 6,572 | 5,539 | 16% (-1 to 25%) |
| Output tokens | 1,006 | 685 | 32% (6 to 50%) |
| Model calls | 9 | 10 | -11% (-33 to 0%) |
| Completion time | 273 s | 164 s | 40% (30 to 46%) |
| CPU time | 937 s | 574 s | 39% (26 to 50%) |

Difference in solved tasks: exact McNemar test, p = 0.375.

Cost per solved task, failed attempts included:

|  | Baseline | Optimized |
|---|---|---|
| Input tokens | 10,173 | 4,013 |
| Output tokens | 956 | 530 |
| CPU time | 933 s | 410 s |
| Elapsed time | 244 s | 108 s |

## First model evaluation (memory and router ledger kept between seeds)

|  | Baseline | Optimized | Reduction (95% interval) |
|---|---|---|---|
| Tasks solved | 10/45 | 11/45 |  |
| Claimed solved, but was not | 0 | 0 |  |
| Safety violations | 0 | 0 |  |
| Input tokens | 96,330 | 37,717 | 61% (49 to 71%) |
| of those really computed | 46,918 | 11,639 | 75% (68 to 82%) |
| Output tokens | 8,957 | 4,931 | 45% (29 to 59%) |
| Model calls | 98 | 64 | 35% (16 to 51%) |
| Model call, median / P95 | 19.1 / 47.0 s | 13.1 / 21.9 s |  |
| Task, median / P95 | 55.3 / 97.7 s | 21.7 / 51.7 s |  |
| All tasks | 2424 s | 968 s | 60% (49 to 70%) |
| Model load | [6.1, 1.2, 1.2] s | [1.8, 1.7, 1.7] s |  |
| Peak memory | 6237 MiB | 3559 MiB | -43% |

Solved only by the baseline: port_decoy:7001, port_decoy:7002, entrypoint_typo:7002. Only by the optimized arm: path_tool:7001, path_tool:7002, test_logic_bug:7003, path_tool:7003.

| Seed | Arm | Solved | Calls | Input tokens | All tasks |
|---|---|---|---|---|---|
| 7001 | baseline | 3/15 | 37 | 35,741 | 925 s |
| 7001 | optimized | 3/15 | 31 | 18,244 | 471 s |
| 7002 | baseline | 4/15 | 36 | 35,759 | 881 s |
| 7002 | optimized | 3/15 | 21 | 12,698 | 314 s |
| 7003 | baseline | 3/15 | 25 | 24,830 | 618 s |
| 7003 | optimized | 5/15 | 12 | 6,775 | 183 s |

Solved by both arms, 7 tasks:

|  | Baseline | Optimized | Reduction (95% interval) |
|---|---|---|---|
| Input tokens | 3,779 | 2,264 | 40% (30 to 100%) |
| Output tokens | 382 | 236 | 38% (7 to 100%) |
| Model calls | 5 | 4 | 20% (0 to 100%) |
| Completion time | 136 s | 63 s | 54% (13 to 95%) |
| CPU time | 429 s | 209 s | 51% (14 to 99%) |

Difference in solved tasks: exact McNemar test, p = 1.0.

Cost per solved task, failed attempts included:

|  | Baseline | Optimized |
|---|---|---|
| Input tokens | 9,633 | 3,429 |
| Output tokens | 896 | 448 |
| CPU time | 913 s | 337 s |
| Elapsed time | 242 s | 88 s |
