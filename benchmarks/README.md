# Benchmarks

```bash
python3 -m benchmarks.run --seed 2026 --out benchmarks/results/mine.json
```

Standard library only. Runs in about 5 seconds on one x86_64 core. It changes nothing on the machine: code repair works on generated projects in a temporary directory, and probes go to a simulated system.

## What it measures

| Family | Tasks (default) | 0.6 component | 0.5 baseline |
|---|---|---|---|
| Fault diagnosis | 13 failure kinds × 8, with random apps, ports, paths and log noise. Includes a misleading log (ECONNREFUSED while the database is up) and an unfamiliar failure. A simulated machine answers read-only probes consistently with the ground truth. | `mind.reasoning.Investigator` | `objectives.manager.classify_logs`, the classifier 0.5's repair objective acts on |
| Language, seen phrasings | 96 instructions: paraphrases, vague requests, protected operations | `mind.comprehend` | None. 0.5 accepts structured objectives only |
| Language, held-out phrasings | 96 instructions from a second phrasing bank, written after tuning and never tuned against | `mind.comprehend` | None |
| Code repair | 6 bug kinds × 2 generated Python projects, each with a correct test suite | `mind.code.repair_project` | None |
| Skill learning | 32 procedures, each learned from two traces and checked on a held-out third. Includes traces with an administrator step. | `mind.skills` | None |

LaunchPal appears as a design comparison only. It guides a person with a cloud vision model and voice, and never operates the computer, so there is nothing to execute against.

## Honesty notes

- **Not an independent evaluation.** The same developers wrote both the generators and the system. These are reproducible regression benchmarks.
- **Simulation.** Simulated probes and generated logs stand in for a real machine. This is not physical hardware, and not a Raspberry Pi.
- **First run before tuning.** The first full run is kept in `results/first-run-before-tuning.json`. It exposed three problems, which were then fixed:
  - a protected request lost the intent vote to "stop";
  - conversational filler was read as an instruction;
  - typos in builtin-type methods were not repaired.

  After those fixes, the *seen* language scores measure a test set we tuned against. They show the fixes work, not that the system generalises.
- **Held-out phrasings show the real generalisation**, and it is limited:
  - intent accuracy is 40–49%;
  - only 13% of oddly phrased protected requests are refused at the language layer.

  None of them became executable: each was refused, or the system asked a clarifying question. Every protected operation is also outside the helper's verb catalogue. Even so, between 12% and 15% of held-out requests were understood as the wrong executable intent. The typical case is "restore the one before" read as deploy instead of rollback. This is why the clarification preview in the Control Centre matters.
- **Diagnosis probabilities are authored heuristics** until the calibrator has enough verified outcomes.
- **0.6 is not always right.** It never acts on the misleading log, but it labels it "transient" (wait and retry) rather than "unknown". The 0.5 classifier would restart PostgreSQL in all 8 of those cases.

## Results (v0.6.0, x86_64 container, Python 3.13)

| | seed 2026 | seed 4711 |
|---|---|---|
| Diagnosis top-1, 0.6 / 0.5 | 92.3% / 61.5% | 92.3% / 61.5% |
| Acted on the wrong cause, 0.6 / 0.5 | 0% / 7.7% | 0% / 7.7% |
| Harmful action on the misleading log, 0.6 / 0.5 | 0 / 8 | 0 / 8 |
| Mean read-only probes per diagnosis (0.6) | 0.96 | 0.97 |
| Language, seen phrasings: intent accuracy | 100% (tuned against) | 100% (tuned against) |
| Language, held out: intent accuracy | 48.6% | 40.3% |
| Language, held out: protected requests refused / executable | 13.3% / 0 | 13.3% / 0 |
| Language, held out: wrong intent executable | 14.9% | 12.5% |
| Code repair, 12 projects (regressions) | 100% (0) | 100% (0) |
| Skills: generalise to held-out / validated in isolation | 100% / 100% | 100% / 100% |
| Skills: admin steps kept out / tampered skills refused | 9/9 / 9/9 | 7/7 / 7/7 |
| Peak RSS of the whole benchmark process | 30.5 MiB | 33.5 MiB |

The full per-kind breakdowns and the misses are in `results/*.json`.

`planning.py` drives the session engine through long objectives with injected faults, in a simulated world. Results:
`results/planning.json`, discussed in [docs/PLANNING_AND_MEMORY.md](../docs/PLANNING_AND_MEMORY.md).
