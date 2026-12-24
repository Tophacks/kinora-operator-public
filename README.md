# Kinora Operator: engineering showcase

Selected documents, results, screenshots and source from Kinora Operator, a private engineering preview of an agent for
authorized computer operation, software diagnosis and repair, and infrastructure maintenance.

This is a partial copy for review, not a runnable or complete distribution. Nothing was run, tested or re-measured to
prepare it. All numbers come from the project's own records.

## Status

- Engineering preview. The documents report no run on real Windows or a physical Raspberry Pi, and no customer results.
- There is **no NVIDIA or Tesla integration**. Mentions of CUDA and NVIDIA GPUs are hardware requirements for local model
  training, and one public NVIDIA data set is used in an evaluation.
- Results are project-run, mostly in Linux containers. They are not independent third-party validation.

Headline repair results for 0.12.0-preview.1, from its [test results](docs/release-0.12.0-preview.1/TEST_RESULTS.md),
on two sets of 83 faults written by a separate evaluation session:

| Measure | Known set | Harder set |
|---|---|---|
| Session: correct repairs | 35 of 83 | 0 of 83 |
| Session: false repair claims | 4 of 39 | 3 of 3 |
| `code repair`: correct repairs | 32 of 83 | 1 of 83 |

The developers had seen the first set's results before improving the engine.

Each document states its own version and date. Keep its distinctions between simulated, real and physical evidence.
[Capability matrix](docs/CAPABILITY_MATRIX.md) describes version 0.6.0, not the latest snapshot.

## Index

| Topic | Where |
|---|---|
| Architecture and diagrams | [Core](docs/ARCHITECTURE.md), [engineering](docs/ENGINEERING_ARCHITECTURE.md), [Windows](docs/WINDOWS_ARCHITECTURE.md) |
| Agentic workflows | [Autonomous agent](docs/AUTONOMOUS.md), [cognitive layer](docs/MIND.md), [planning and memory](docs/PLANNING_AND_MEMORY.md) |
| Software diagnosis and repair | [Software engineering](docs/SOFTWARE_ENGINEERING.md), [engineering intelligence](docs/ENGINEERING_INTELLIGENCE.md) |
| Computer operation and infrastructure | [Computer use and research](docs/COMPUTER_AND_RESEARCH.md), [infrastructure](docs/INFRASTRUCTURE.md) |
| Defensive security | [Design](docs/SECURITY_DEFENSE.md), [evaluation](docs/SECURITY_DEFENSE_EVALUATION.md) |
| Performance | [Report](docs/PERFORMANCE.md), [handoff](docs/PERFORMANCE_HANDOFF.md), [data](benchmarks/performance/results) |
| Evaluation method and results | [Protocol](benchmarks/operator_reliability/PROTOCOL.md), [reports](benchmarks/operator_reliability/reports), [results](benchmarks/results), [measurements](docs/measurements) |
| Research experiments | [experiments/](experiments) |
| Demonstration | [Walkthrough](docs/release-0.12.0-preview.1/DEMONSTRATION.md), [rehearsal log](experiments/operator-demo-training-run-03/demo-rehearsal.log) |
| Limitations and roadmap | [Handoff](docs/HANDOFF.md), [Windows handoff](docs/WINDOWS_HANDOFF.md), [Windows validation](docs/WINDOWS_VALIDATION.md), [test results](docs/TEST_RESULTS.md) |
| Source excerpts | [planning](kinora_operator/planning), [software repair](kinora_operator/software), [performance](kinora_operator/performance), [cognition](kinora_operator/cognition) |

## Screenshots

[docs/images](docs/images) and [docs/updates-tab.png](docs/updates-tab.png) are development screenshots. The device,
health and incident data in them is not evidence of operation on physical hardware.

## Provenance and attribution

- [SOURCE_MANIFEST.tsv](SOURCE_MANIFEST.tsv) lists each copied file with its last source commit, date and author.
  Those commits are in a private repository. Copied files are unchanged.
- The private history includes many commits authored by Claude (an AI model by Anthropic), alongside commits by the
  repository owner. The manifest keeps that attribution.
- Kinora Operator was inspired by LaunchPal, a collaborative ElevenLabs hackathon project (Tophacks, ahnafh26,
  Stickpie). Some documents describe techniques adapted from it. That adapted code and its fixtures are not copied here.
- Some links in the documents point to files that were not published.

No software license or redistribution grant is asserted.
