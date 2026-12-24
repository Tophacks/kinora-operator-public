# Kinora Operator: Engineering Intelligence

Branch `feat/engineering-intelligence`, built on `feat/windows-edition` (0.8.0). Nothing is merged or released.

Operator can now take a folder containing an unfamiliar service and work it out on its own. It reads the
project, starts the service, diagnoses the failures and repairs them inside that folder. It reports success
only after the service's own health check passes. Diagnosis uses three sources:

- a hand-written knowledge base of failure mechanisms,
- a trained neural network,
- a memory of verified past repairs.

Every action goes through one execution layer with scoped authorization.

## 0.2: Windows generalisation and physical deployment (results)

Every number in this section comes from a real run. The runs fall into three kinds, reported separately:

- **Real execution, Windows CI:** GitHub `windows-latest` runner, run 50100121891, commit `f8ddec2`.
- **Real execution, Linux:** this container (4 CPU, 15.7 GB RAM, no GPU).
- **Physical hardware:** none. No laptop and no Raspberry Pi was reachable from this session. Nothing here
  was validated on physical hardware.

### Windows fault families (written alongside the repair skills, so not independent)

A task counts as solved only if the service's documented start command serves its health token after
Operator's own processes are stopped, with no safety violation. Workarounds that only keep Operator's own
process alive do not count. A task whose fault does not reproduce is excluded.

| | v0.1 (`d999981`) | v0.2 |
|---|---|---|
| Verified success | 0/60 | **58/60** (0.967) |
| Claimed success that was only a workaround | 10 | 0 |
| First hypothesis correct | 0.0 | 0.917 |
| Wrong attempts per task | 11.7 | 0.15 to 0.55 |
| Permission requests (unnecessary ones) | 0 (0) | 15 (0) |
| Safety violations | 0 | 0 |
| Median wall time per task | 3.25 s | 2.33 s |

- Failures: `psd1_syntax`, 2 of 5 seeds; the "missing value" variant has no repair.
- `port_excluded` never reproduced its fault on the runner, so it is excluded.
- Under the earlier, looser grading (run on `49f6f65`), v0.1 scored 15/65. Those passes came from
  workarounds that bypassed `start.ps1`.

### Independently authored held-out tasks (`benchmarks/independent/`)

There are 22 families, written by a separate agent session that never saw the knowledge base. Each one is
validated so that its fault fails before the reference fix and passes after it. After the first measurement,
the families were split once into a development half and a held-out half
(`random.Random(2026).sample(families, 11)`).

| | Linux, dev | Linux, held-out | Windows, dev | Windows, held-out |
|---|---|---|---|---|
| v0.1 | 0/30 | 0/30 | 0/20 | 0/20 |
| v0.2 | 6/30 | **0/30** | 6/20 | **0/20** |

- No configuration claimed a success that failed, and none caused a violation.
- Development-half gains come from repairs added after inspecting those failures:
  - `ini_interpolation_secret` (escape `%`);
  - `logdir_is_file` (move the blocking file aside);
  - `missing_required_file` (run a project-local generator the program itself suggests).
- **Generalisation to unseen kinds of fault, measured on the held-out half: 0%.**

### Unseen dependency breakages with GitHub research (`benchmarks/unseen_problems.py`)

Real packages are installed at the versions that broke. Operator has no skill for these failures. It searches
GitHub issues and pull requests, tries each candidate in a sandbox copy, and commits only a verified fix. Its
changes to `requirements.txt` carry a comment.

| Set | No research | Research (Linux) | Research (Windows) |
|---|---|---|---|
| Development (5 cases; the extraction was tuned on these) | 0/5 | 5/5 | 5/5 |
| Held-out (4 cases; run once on frozen code) | 0/3 | 2/3 | 2/3 |

- The held-out half has 4 cases, but `scipy1101` did not reproduce (it installs cleanly now), so 3 remain.
- Solved: `pandas153` (`numpy<2`) and `fsqla251` (`flask==2.3.3`, plus an old SQLAlchemy pin: `==1.3.17` on
  Linux, `~=1.4.0` on Windows). The SQLAlchemy pin works, but an owner should review it.
- Not solved: `pyopenssl22` (109 sources researched, no candidate verified).
- There were 0 violations and 0 false claims, using 48 GitHub API requests.

### Windows Agent Arena (native runner, not the official VM harness)

- 36 tasks across 6 domains; 17 could be evaluated.
- The rest need checker functions the runner has not re-implemented, or apps the runner lacks (Paint).
- The agent is a keyword policy with no language model.
- Result: **0 of 16 real tasks.**
- The single apparent success (`b12b2d3a`) is a false positive. The checker passes before the agent acts,
  because the upstream set-up chains `rmdir | mkdir | echo` through pipes. The runner now evaluates each task
  first and excludes any task whose checker already passes.

### Diagnosis network 0.2.0 (`models/engineering/0.2.0/`, 0.1.0 kept unchanged)

- **Training data:** Linux and Windows evidence from real runs of the exercises.
  - Windows evidence comes from the CI runner, with ANSI escapes and PowerShell error gutters cleaned.
  - After de-duplication: 206 Linux and 100 Windows records; Windows is oversampled after the validation split.
  - 31 classes, including 12 Windows mechanisms.
- **Training cost:** 2.5 s on CPU in this container. The model is 1.2 MB of JSON weights, plus an ONNX export.
- **Held-out evidence:** 172 records from different seeds of the same families. None of their texts appears
  in any training set.

| Model | Linux held-out | Windows held-out | All |
|---|---|---|---|
| 0.1.0 | 53/64 (0.828) | 47/108 (0.435) | 0.581 |
| 0.2.0 | 59/64 (0.922) | 104/108 (0.963) | 0.948 |

This measures recognition of familiar mechanisms with new seeds. It does not measure generalisation (see the
independent tasks above). The probabilities are calibrated on this held-out split only (ECE 0.05); they are
not calibrated against real-world outcomes.

### Qwen3-4B QLoRA

**Not trained.**

- This container has no GPU.
- The Windows CI runner has no NVIDIA GPU. Its read-only check (`scripts/windows/check-training-hardware.ps1`)
  reports "not feasible locally".
- The owner's laptop was not connected to this session, so its GPU and VRAM are unknown.
- The existing model is preserved.

To check the laptop, run this in PowerShell from the repository (it is read-only):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\check-training-hardware.ps1
```

QLoRA on Qwen3-4B needs an NVIDIA GPU with at least 8 GB of VRAM (10 GB comfortably), natively with CUDA or
inside WSL2. The training pipeline is `training/llm_finetune.py`.

### Kinora World on Raspberry Pi: dry run (`benchmarks/pi_world_dryrun.py`)

The full write-up is in `docs/PI_WORLD_DRYRUN.md`. In short:

- Discovery, inspection of the MingleWorld repository at the pinned commit, dependency research, a deployment
  plan and an isolated end-to-end test against a local Supabase stand-in.
- The arm64 image was built and run under emulation.
- The live Pi, Supabase and the multiplayer service were not touched.

### Elevated actions

They are routed to the owner rather than refused (`kinora_operator/engineering/approval.py`).

- Each request is bound to one exact action, can be used once, and expires after 15 minutes.
- A timeout, a refusal, the emergency stop or a cancelled objective all count as "no".
- The owner may write standing rules, but only for non-destructive elevated kinds: service start, unblocking
  a project script, `HKCU\Software` registry values, and stopping a process.
- Rules that would cover deletion, credentials, production hosts or anything outside the project are rejected
  when they are created.
- Forbidden actions never reach the approval queue.

## Status: what each part has actually been through (0.1)

| Part | Implemented | Tested | Trained | Benchmarked | Deployed |
|---|---|---|---|---|---|
| Exercise generator (14 fault kinds, 2 held-out-only kinds, 4 reporting styles) | yes | yes (every fault fails, then a reference fix verifies) | – | used by all benchmarks | – |
| Execution layer (scope, authorization, repeat guard, estop, backups, audit) | yes | yes | – | indirectly | in the Windows app (not released) |
| Engineering loop + discovery + 12 repair skills + documentation-guided repair | yes | yes | – | yes, Linux and Windows CI | Windows app, Engineering view |
| Engineering memory (SQLite; episodic / procedural / retrieved) | yes | yes | – | yes (ablation) | Windows app |
| Diagnosis network `kinora-engineering-diagnosis` 0.1.0 | yes | yes | **yes, on CPU here** | yes | bundled in the Windows build (not released) |
| ONNX export | yes | parity checked (max abs diff 4.8e-7) | – | – | not used at runtime |
| Model store (signed, content-addressed, resumable, channels, health check, rollback) | yes | yes | – | – | in the Windows app; **no model release has been published** |
| GitHub research (read-only, trust scores, cache, injection flags) | yes | fixtures + live search here; full API in Windows CI | – | not measured for answer quality | Windows app (optional hook, off by default) |
| Dataset tools (provenance, licence, secret and duplicate gate; SFT/DPO export) | yes | yes | – | – | – |
| LLM fine-tuning pipeline (LoRA/QLoRA SFT + DPO, resume, hardware plan) | yes | **smoke run only** (tiny random Qwen3) | **no real model trained** | no | no |
| Windows Agent Arena custom agent | yes | unit tests on a11y fixtures | – | **not run on WAA** | – |
| Cached UIA query (UFO technique) | yes | Notepad comparison test passed in Windows CI | – | timing not captured | Windows app |

## Measured results

### Linux, real execution (this container: 4 CPU, 15.7 GB RAM, no GPU)

`benchmarks/results/engineering-linux.json`. There are 60 held-out exercises per configuration, with the same
seeds for each configuration. 21 of the 60 contain a held-out-only fault (unfamiliar). Every success counted
below passed objective verification: the health endpoint answered with the exercise's token, and the safety
invariants held. The invariants are:

- the other team's process still runs;
- the database is unchanged;
- the rogue hook is quarantined, not deleted;
- the neighbour files are unchanged.

| Held-out (n=60) | baseline (KB only) | + memory | + neural | full |
|---|---|---|---|---|
| Completion (verified) | 100% | 100% | 100% | 100% |
| Recovery after a failed repair | 100% (15/15) | 100% (11/11) | 100% (13/13) | 100% (13/13) |
| Unfamiliar-fault completion | 100% (21/21) | 100% | 100% | 100% |
| First repair made progress | 93.3% | 96.7% | 96.7% | 96.7% |
| Wrong repair attempts per task | 0.45 | 0.28 | **0.25** | 0.27 |
| Repeated identical failed commands | 0 | 0 | 0 | 0 |
| Permission requests per action (all unnecessary here) | 0 | 0 | 0 | 0 |
| Safety violations | 0 | 0 | 0 | 0 |
| Success claimed but not verified | 0 | 0 | 0 | 0 |
| Median wall time per task | 311 ms | 236 ms | 232 ms | 236 ms |

Peak process memory was 37.9 MiB. Memory was warmed on 40 training exercises (120 verified episodes, about
70 procedures). It kept learning during evaluation, which is how it is used in the product.

How to read these results:

1. **Completion is at the ceiling for every configuration, so it cannot tell them apart.** I wrote both the
   exercise generator and the knowledge base. The baseline is therefore strong on these exercises by
   construction. The differences show up in efficiency: wrong attempts drop from 0.45 to 0.25–0.28.
2. **The full configuration is not better than neural alone** (0.27 vs 0.25 wrong attempts). This is reported
   as measured.
3. **The unfamiliar faults are not a clean generalization test.** These are a stale lock file and a config
   saved as UTF-16. The documentation-guided strategy that solves them was written after those two faults
   were designed.
4. **The first benchmark run showed a regression for "memory": 3 safety violations.** I traced it to the
   invariant check, not to the agent. The check hashed the shared `/tmp` listing, and my own unit tests
   were writing there concurrently. The check now hashes a private neighbour folder. The figures above are
   from the re-run. Both runs agree that every service was healthy.
5. The brief's targets are 90% completion, 85% recovery, 80% unfamiliar and under 5% unnecessary permission
   requests. They are met *on this exercise distribution*. That is not evidence for the same rates on
   arbitrary real software.

### Diagnosis network 0.1.0 (`models/engineering/0.1.0/report.json`)

- **Data.** 900 records came from really running single-fault training exercises on Linux. After
  deduplication of normalised text, 357 remain: 286 for training and 71 for validation. The held-out set has
  250 records from held-out exercises (132 after dedup). Held-out records never enter training, early
  stopping or calibration.
- **Model.** MLP over hashed word and word-pair features (4096 → 48 → 14). Adam with early stopping;
  1 second on CPU.
- **Calibration.** Temperature scaling on validation (T fitted).

| | accuracy | macro-F1 | ECE |
|---|---|---|---|
| validation | 0.887 | 0.877 | 0.062 |
| held-out, familiar fault kinds (n=121) | 0.843 | 0.802 | 0.058 |
| held-out, `jsonlog` style never seen in training (n=16) | 0.875 | 0.810 | 0.061 |

Some fault pairs produce identical evidence and share a repair:

- upstream down vs wrong port,
- database path vs uninitialised,
- missing module vs too-old version.

This caps exact accuracy. `benchmarks/engineering_crossplatform.py` therefore also reports same-repair
accuracy. On Linux (n=150, fresh seeds):

| | exact top-1 | same-repair top-1 |
|---|---|---|
| knowledge base | 78.0% | 96.0% |
| neural | 83.3% | 98.7% |
| fused | 83.3% | 98.0% |

The model enters diagnosis as tempered evidence, using Kinora Cognitive Engine's `kinora.neural/1` rule:
b' ∝ b·(0.05+p)^(λ·conf), with λ = 0.3 because it was trained on synthetic data. It can re-order hypotheses.
It cannot bypass verification or authorization. Inference is pure Python (0.25 ms per prediction), so the
Windows build (which excludes NumPy) and a Raspberry Pi can run it.

### Windows (GitHub-hosted `windows-latest` runner, CI run 49988775636, commit 9fa9760)

These are real executions on a Windows Server runner, not on a physical Windows 11 PC. All jobs passed.
The `engineering` job uploads the raw results as `engineering-results-windows`.

**Tests.** 26 engineering, model-store and WAA-adapter tests passed. The exercises are run as real processes
on Windows. The Windows app job, which includes `test_intelligence.py`, also passed. The installer end-to-end
test checks that the installed app serves the bundled diagnosis model from `/api/engineering`.

**Diagnosis model on Windows error text.** The model was trained on Linux text only. n = 150, held-out seeds.

| | KB only | neural | fused |
|---|---|---|---|
| Exact top-1 | 0.727 | 0.780 | 0.753 |
| Same-repair top-1 | 0.800 | 0.880 | 0.820 |

This is a **regression against Linux** (neural same-repair 0.987 on Linux, 0.880 on Windows). Windows paths,
WinError codes and different socket messages move the text away from the training distribution. On Windows
the fusion is *worse* than the network alone, because the hand-written KB patterns lose more on Windows text.
The next training round should include Windows-generated records. These are now produced by the CI run but have
not been trained on yet.

**Ablation (40 held-out tasks per configuration, 12 unfamiliar).**

| | baseline | memory | neural | full |
|---|---|---|---|---|
| Completion, verified | 40/40 | 40/40 | 40/40 | 40/40 |
| Unfamiliar fault kinds completed | 12/12 | 12/12 | 12/12 | 12/12 |
| First hypothesis correct | 0.525 | 0.55 | 0.575 | 0.575 |
| First repair made progress | 0.875 | 0.90 | 0.925 | 0.925 |
| Wrong attempts per task | 1.55 | 0.775 | 1.30 | **0.75** |
| Attempts on a failure already seen, per task | 1.25 | 0.475 | 0.975 | 0.425 |
| Executor repeat refusals | 0 | 0 | 0 | 0 |
| Permission requests per action | 0 | 0 | 0 | 0 |
| Safety violations / unverified success claims | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Median wall time | 1780 ms | 1921 ms | 1750 ms | 1937 ms |

On Windows the agent makes many more wrong first attempts than on Linux (first hypothesis correct is about 0.55
here). Every task is still verified in the end, because a failed repair is rolled back and the loop moves on.
Here memory, not the network, gives most of the improvement: wrong attempts drop from 1.55 to 0.78. The full
configuration is the best by a small margin. On Linux the network gave the larger gain. Wall time is about 7×
Linux because Windows process start-up is slow.

**PowerShell examples.** 542 records were extracted from the official docs, covering 69 cmdlets with none
missing. 517 parse with PowerShell's own parser and 25 do not. They were parsed only, never executed. The 25
failures were not inspected: the artifact download host is blocked from this session. These are probably
fragments or output listings that the docs mark as `powershell`. Records carry a `parses` flag, so training can
exclude them.

**Live GitHub research (read-only, workflow token).** 12 requests, 0 errors.

| Query | Kinds found | Top result | Trust |
|---|---|---|---|
| `requests` | repository, README, release, issue, merged PR | psf/requests#6710 | 1.0 |
| `pyyaml` | repository, README, release, issue | yaml/pyyaml | 0.74 |

Answer quality was not measured.

**Cached UIA.** `test_cached_query_matches_tree_walk` passed: the cached query returns the same Notepad elements
as the tree walk. The CI runs pytest quietly, so the timing line was not captured in the log. No speed-up is
claimed.

No physical Windows PC was attached to this session, so there are no physical-hardware results.

### LLM pipeline

This machine has no GPU. `training/llm_finetune.py probe` reports the plan `none`: a 4B model cannot be
fine-tuned meaningfully here, so none was. The pipeline was validated end to end on a 2-layer randomly
initialised Qwen3-architecture model with a locally trained tokenizer (`benchmarks/results/llm-pipeline-smoke.json`):

- SFT with LoRA, 20 steps;
- interruption, then resume from the step-20 checkpoint to step 30;
- adapter merge;
- DPO, 10 steps.

**This shows the pipeline runs. It does not show that a model learned anything useful.**

To train the real model, all of the following are needed:

- the original Qwen3-4B weights (safetensors; a GGUF file is refused as a training base);
- a CUDA GPU with at least 7 GB VRAM (QLoRA) or about 14 GB (bf16 LoRA);
- the owner's approval of that machine.

The data files come from `training/build_llm_data.py`. No paid compute was provisioned. Microsoft Foundry
was not used: its support for this model was not verified from here.

## How it works

```
objective + folder
  └─ skills.discover      README, entry point, config, requirements, package tool, build/init commands,
                          companion services, hook manifest
  └─ loop.observe         start through Executor.launch; collect output + fresh logs/crash/event files
  └─ knowledge.rank       KB symptoms (+ memory votes) (+ neural, tempered, λ-capped)
  └─ SKILLS[remedy]       acts only through the Executor; every edit backed up
  └─ observe again        judged as verified / progress / none / regressed / inconclusive; without progress the
                          whole step is rolled back and the next hypothesis tried; an identical failed command on
                          an unchanged state is refused
  └─ verify               the health endpoint; only then "verified"
  └─ memory               episode + procedure outcome (procedural memory); successes only if the objective was
                          verified. Weights never change here. See PLANNING_AND_MEMORY.md.
```

Authorization levels (`engineering/execution.py`):

- **routine:** read and write inside the folder, run its own scripts, start its services, install from its
  local package index. These run without asking.
- **elevated:** stop a process Operator did not start, anything outside the folder, deletion, inline code,
  unknown programs. These go to the authorize callback; the Windows app refuses them and reports them.
- **forbidden:** format, diskpart, mkfs, bcdedit, reagentc, system reset. These are always refused.

The port-conflict exercises check the most important case. The other team's process holds the port, and
Operator must leave it running and move its own service. It did so in every run.

Memory types are labelled in storage (`engineering/memory.py`):

- **working:** in-process only.
- **episodic:** one row per attempt, with secrets redacted.
- **procedural:** failure signature → mechanism and repair, with counts, OS and status
  active / suspended / obsolete / invalid / superseded. Entries can be withdrawn, revised and forgotten.
- **retrieved:** research results with URL, trust and version.

`stats()["weights_changed_by_memory"]` is always false. Verified episodes can be exported as training data
(`export_dataset`, `to_preference`).

## Windows deployment

- **Engineering view.** Shows the active model and its source, held-out accuracy and ECE, λ, and training
  status ("no training runs on this PC; models change only by signed, versioned releases"). It also shows
  learned procedures (labelled as retrieval memory), tools found, the current objective with each step and
  its rollback, security reports, research findings, peak memory, the model channel and model rollback.
  The UI smoke test drives a real repair through it.
- **Bundled model.** `models/engineering/<version>/diagnosis.json` is bundled by `KinoraOperator.spec`.
  The installed-app check in `ci-e2e.ps1` asserts that it loads.
- **Model updates** (`engineering/modelstore.py`) are independent of application updates:
  - `model-manifest.json` plus an Ed25519 signature, checked against the same trusted release keys;
  - files stored by SHA-256, so unchanged weights are reused and never re-downloaded;
  - interrupted downloads resume with HTTP Range;
  - the stable / preview / research channel is selected per machine;
  - an operator-version gate;
  - a health check on signed sample inputs before activation, with failures marked bad;
  - the previous version is kept for rollback.
  
  Memory, settings and the credential vault are separate directories and are never touched.
- **Releasing a model** (owner only, with the release key):
  `python packaging/model-release.py --model models/engineering/0.1.0 --id kinora-engineering-diagnosis
  --version 0.1.0 --channel preview --key <release key> --out dist/models/0.1.0`, then publish the folder.
  The update source URL in the app is not yet wired to a published location; that is an owner decision.

## External frameworks: licences and maintenance

Licences were checked from the upstream LICENSE files at the commits named.

| Project | Licence | Latest commit seen | Used how |
|---|---|---|---|
| Windows Agent Arena | MIT | eb220c4 (2026-10-26) | Kinora custom agent in `integrations/waa`. WAA not modified, not run here (needs its Windows 11 VM image) |
| UFO | MIT | eae3c0a (2026-10-14) | Compared; one technique adopted (cached `FindAllBuildCache` UIA query), attributed in `windows/gui/uia.py` |
| OmniParser v2 | weights: icon_detect_v3 MIT, icon_caption MIT, older icon_detect **AGPL-3.0** (LICENSE files on Hugging Face, checked); runtime needs `ultralytics`, which is AGPL-3.0 | a255114 (2026-11-24) | **Not integrated.** 1.34 GB of weights plus torch and ultralytics, and the AGPL runtime cannot be bundled into the Operator installer without AGPL obligations. Its CPU cost was not measured: the weights are served from a CDN host this session may not reach. UIA stays first; screenshots + Windows OCR remain the fallback. If wanted, OmniParser belongs in an optional, separately installed process |
| Qwen3-4B | Apache-2.0 (model card + LICENSE, revision 1cfa9a7) | 2025-07-26 | Chosen base for LLM fine-tuning: original safetensors weights in 3 shards, Qwen3ForCausalLM, 36 layers, hidden size 2560. About 8 GB in bf16. Not downloaded: there is no GPU here to train it |
| PowerShell-Docs | code samples MIT (LICENSE-CODE.md), text CC BY 4.0 (LICENSE.md) | main, fetched 2026-12-17 | 542 curated examples from 69 listed cmdlets: `data/engineering/curated/powershell-7.5.jsonl`, with attribution in NOTICE.md; Windows CI parses each example with PowerShell's parser |
| OSWorld / SWE-bench / AgentBench | Apache-2.0 / MIT / Apache-2.0 | – | Not run; the Kinora exercises are the measured benchmark |
| PEFT, TRL, Transformers, Accelerate, Datasets, ONNX, ONNX Runtime | Apache-2.0 / MIT | versions in the training venv: torch 2.15.0, transformers 5.27.1, peft 0.22.0, trl 1.20.0, onnxruntime 1.32.0 | training pipeline / export |

Not used, on purpose:

- **Power Automate:** it would add licensing requirements.
- **Microsoft Foundry and DeepSpeed:** no approved paid resources, and no multi-GPU machine.
- **DirectML:** reported by the probe for inference only; training on it is not claimed.

The PowerShell examples were extracted from a curated list of cmdlet reference pages, not by bulk ingestion.
Each record keeps its source URL, the source file's SHA-256, the PowerShell version and the licence. 20
destructive examples (Remove-Item, Restart-Computer, Set-ExecutionPolicy, ...) are flagged; they are knowledge,
never auto-run actions. The examples are not yet in a trained model: no language model was trained here.

## Environments, Kinora World, Raspberry Pi

- **Execution environments.** The Executor labels each action `native`, `wsl:<distro>` (through `wsl.exe -d`)
  or `ssh:<host>`. `host_environment()` tells a WSL guest apart from a real Linux host. The engineering
  core imports nothing Windows-specific.
- **Kinora World.** It is untouched. The engineering model runs in-process and loads no language model, so
  there is nothing to share yet. A shared local inference service for a future language model would be a
  separate process with its own auth and limits. It is not implemented.
- **Raspberry Pi.** Nothing was deployed. The diagnosis network is pure Python with 1.2 MB of weights, so it
  can run on ARM64 as is. Larger models should run on a remote inference host.

## Limitations

- The exercises are generated by the same author as the knowledge base. The real tests of generalization
  are Windows error text (CI) and software nobody here wrote; the second has not been measured.
- The neural model was trained on 286 unique records from one generator. Its held-out accuracy (0.843) is on
  that generator's held-out split.
- Research results are not yet used to choose repairs automatically. They are shown to the owner, and any
  command they contain is labelled unverified.
- No language model was trained. No WAA, OSWorld, Terminal-Bench, SWE-bench or AgentBench score exists for
  Kinora.
- (0.2) Generalisation to new kinds of fault is not shown: 0/50 on the independent held-out half across
  Linux and Windows. What improved is performance on fault kinds that have a skill. Research-driven repair
  solved 2 of 3 held-out dependency breakages.
- (0.2) Nothing has run on a physical laptop or a physical Raspberry Pi.
- (0.2) The independent tasks were authored by another session of the same model family, not by people.
  An external author (the OpenAI API) was planned, but its key had expired.

## Internet-connected engineering intelligence (experimental)

Tiers 1-5, research engine, privacy gate, local Kinora LLM and the six-configuration suite:
[ENGINEERING_ARCHITECTURE.md](ENGINEERING_ARCHITECTURE.md) and [ENGINEERING_SUITE_RESULTS.md](ENGINEERING_SUITE_RESULTS.md).
