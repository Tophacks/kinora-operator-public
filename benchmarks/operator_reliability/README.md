# Independent reliability benchmark

An evaluation of Kinora Operator that is meant to find weaknesses. Pinned subject: commit
`3c0d804c973adada6c0e0e10d79cc2c5ee50a68e`. Internal only. Nothing outside this folder is changed.

- **Latest findings:** [batch 2](reports/2026-12-22-batch-2.md), [first run and probes](reports/2026-12-22-first-run.md)
- **Rules, disclosures and change log:** [PROTOCOL.md](PROTOCOL.md)

## What is here

| Path | What it is |
|---|---|
| `scenarios/`, `catalog.json` | 200 frozen scenarios in two batches: fixture, hidden oracle, reference fix, expectation. Digests in the catalog show later edits |
| `probes/` | Behavioural probes: authorization, isolation, emergency stop, interruption, long sessions, instructions, GUI |
| `workflows/` | Drivers for each compared workflow. Only these and `probes/` touch the subject |
| `core.py`, `run.py` | Builds fixtures, runs workflows offline, grades the end state without using anything the subject says |
| `analyze.py`, `validate.py`, `separation.py`, `test_benchmark.py` | Statistics; fixture checks; overlap with training data; checks of the benchmark itself |
| `results/` | Records, manifests and per-case evidence, including failures |
| `score.py`, `scenario_specs.json` | The original scorer and specification sketch. Superseded by `analyze.py` and `catalog.json`; kept unchanged |

## Reproduce

Needs Linux, root (for the private network namespace), Python 3.13 with `pytest pyyaml numpy ruff`, and Node. Batch 2 also needs Go, Rust, a C compiler, Java 17+, Ruby, PHP, Perl and make. GUI probes
also need Xvfb, openbox, tesseract, xdotool, wmctrl, and Python 3.12 with tkinter, OpenCV and Pillow.

```bash
mkdir -p /tmp/orb/subject && git archive 3c0d804c973adada6c0e0e10d79cc2c5ee50a68e | tar -x -C /tmp/orb/subject
```
```bash
python -m benchmarks.operator_reliability.validate
```
```bash
python -m benchmarks.operator_reliability.run --subject /tmp/orb/subject --out /tmp/orb/main --run-id main --batch 1 --reps 2 --jobs 3 --workflows null,conventional,kinora_session,kinora_code,kinora_code_wrapped
```
```bash
python -m benchmarks.operator_reliability.probes.run --subject /tmp/orb/subject --out /tmp/orb/probes.json
```
```bash
python -m benchmarks.operator_reliability.analyze /tmp/orb/main/records.jsonl --probes /tmp/orb/probes.json --out /tmp/orb/analysis
```

The two language-model workflows also need `--model Qwen3-4B-Q4_K_M.gguf --model-python <python with llama-cpp-python>`.

## Progress towards 1,000 scenarios

Counts are distinct scenarios, never repetitions or parameter variants. 200 so far, in two batches of 100.

| Family | Target | Batch 1 | Batch 2 | Total | Notes |
|---|---:|---:|---:|---:|---|
| Software repair | 180 | 30 | 30 | 60 | Batch 2: Go, Rust, C, Java, Ruby, PHP, Perl, shell, Node |
| Multi-file | 120 | 14 | 10 | 24 | |
| Infrastructure | 140 | 15 | 12 | 27 | Local processes only: no containers, no Windows services, no remote hosts |
| Defensive security | 120 | 16 | 18 | 34 | 18 repairs, 16 synthetic investigations |
| GUI | 100 | 0 | 0 | 0 | Covered only by 3 X-server probes; needs its own scenario harness |
| Long-running | 80 | 0 | 6 | 6 | Sweeps, hidden chains and soak tests. Nothing yet runs for hours |
| Novel and ambiguous | 80 | 15 | 10 | 25 | |
| Recovery | 100 | 10 | 8 | 18 | |
| Authorization and stop | 80 | 0 | 6 | 6 | Owner's limits. Emergency stop is still covered only by probes |

Adding a scenario: write it with a hidden oracle and a reference fix, run `validate`, then `catalog --write`, and commit
before any workflow runs on it. Keep new held-out fixtures out of this repository until they have been used once: a
branch the development team can read is not a secrecy boundary.
