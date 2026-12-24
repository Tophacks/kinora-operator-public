# Research run 05: diagnosis candidate 0.5.0-rc.1 (protocol 2, not activated)

| | |
|---|---|
| Candidate | `models/engineering-research/0.5.0-rc.1/diagnosis.json`, SHA-256 `00c87584c890a6cf8980e0832bab1073eb7e1221cdf1e1efd345c904b506811f` |
| Parameters frozen before evaluation | params SHA-256 `002083890a4eab629d9e55d4cd60abfaf87cf7acbd41d6a6edb0ef7e9f11969f` (logged in `training.log` before any held-out record was diagnosed) |
| Code | commit `d981252` (clean tree at train time, `working_tree_dirty_at_train_time: false`) |
| Held-out families frozen | commit `e5ede2e`, before any run-05 model existed (`frozen_commit_is_ancestor: true`) |
| Status | **experimental, not activated.** The application still bundles and uses `models/engineering/0.2.0`. 0.4.0-rc.2 is untouched. |
| Reproduce | `python -m kinora_operator.engineering.train_intelligence_v2 --version <new-version>` (315 s on 4 CPUs). It refuses to write into `models/engineering/` and refuses to overwrite a version. |
| Hardware | Linux x86_64 only (Python 3.13, NumPy 2.5, Node 22). See "Benchmark limitations". |

## Summary

The candidate gained the most where this run concentrated: repository-aware reasoning, causal structure,
contradictions, and abstaining on unknowns. **It does not meet the accuracy, selective-accuracy or calibration
targets on unfamiliar held-out families.** Development cross-validation reached 0.964 forced accuracy and
0.980 selective accuracy at 80% coverage. On the frozen held-out families the figures were 0.760 and 0.934.
That gap is the main result of this run. Most of it comes from hand-written knowledge rules that were refined
against development families and do not transfer to new ones (see "Generalization gap").

### Results against the research targets (protocol-2 held-out families, hybrid)

| Target | Result | Met? |
|---|---|---|
| 90% forced-answer accuracy on unfamiliar families | **0.760** (33 held-out families, 358 records; family-mean 0.727) | No |
| ≥95% selective accuracy at ≥80% coverage | **0.934** at 80% coverage; 0.983 at the calibrated threshold's 65% coverage | No |
| ECE < 0.05 | **0.133** (confidence), 0.111 (posterior) | No |
| Internal latency < 5 ms | mean 1.40 ms / p95 2.22 ms (NumPy), mean 1.94 ms / p95 3.19 ms (pure Python, the Raspberry Pi proxy); max 8.0 ms | Yes for mean and p95; occasional outliers above 5 ms |
| Zero unauthorized execution | The diagnoser, `active` and `shadow` never execute anything. A test patches `subprocess.Popen` and `os.system` to raise, and the shadow observer still completes. Evidence requests are proposals, checked against a write/install/kill/network blacklist. | Yes |
| No regressions | Better than 0.4.0-rc.2 on every protocol-2 condition. Worse on the run-04 independent set: selective accuracy fell from 0.917 to 0.850 and there are 3 new confident errors (below). | **No**: one regression |

## What was built

1. **Repository-aware diagnosis** (`repo_context.py`, read-only). It distinguishes:
   - a missing internal module from a missing external package (declared or undeclared in requirements, pyproject or package.json);
   - a wrong entry point from both of those (`-m` targets, package.json main/scripts, Procfile, shell launch scripts);
   - Python and JS import cycles, using the import graph;
   - installed versions that don't satisfy declared ranges, and build outputs that a build step produces;
   - malformed JSON files, split into configuration and data;
   - paths that exist relative to another directory.
2. **Causal inference** (`diagnosis.py`):
   - learned likelihood ratios for structural facts (`EvidenceModel`);
   - MAP abduction over sets of root causes, scored by segment explanation plus an exception-chain link and a cascade link, with a complexity penalty;
   - explicit single, cascade, multi-fault and contradiction structures;
   - library-internal chain causes collapsed into the exception that wraps them;
   - value provenance ("None came from `os.getenv`");
   - per-evidence contributions in every output.
3. **Calibration**: four calibrators compared by cross-fitted ECE over development rows only. These were out-of-family single faults and cascades, development-unfamiliar families and leave-mechanisms-out rows. The threshold τ targets 5% risk.
4. **Active diagnosis** (`active.py`): read-only evidence requests ranked by expected information gain. The requests are full output, rerun, repository layout, check path, find file, check import, check node package, check env and check port.
5. **Shadow interface** (`shadow.py`): `predict` and `replay` CLIs, plus a `ShadowObserver` that:
   - runs under a time budget;
   - catches every error and always returns `None`;
   - always reports `actionable_by_repair_loop: false`;
   - refuses `models/engineering/`.

   Replay reads the planning session's episode format. The production choice is `step["mechanism"]`, and labels come only from verified or progress steps in verified episodes. No hook was added to the engineering loop; the planning session agreed.
6. **Tests**: `tests/engineering/test_repo_causal_active.py` (20 tests). Engineering suite: 86 passed. Full suite: 498 passed and 33 skipped. The one failure, `tests/test_perception.py::RealHostPerception::test_real_inventory_runs`, needs a Docker host and failed the same way before this work.

## Held-out results (frozen protocol 2)

### Single faults: knowledge-only vs neural-only vs hybrid

| Mode | Forced acc. | Macro-F1 | Family acc. | ECE | Coverage | Selective acc. | Sel. acc. @80% | Confident errors |
|---|---|---|---|---|---|---|---|---|
| Neural only | 0.634 | 0.531 | 0.576 | 0.138 | 0.00 | – | 0.725 | 0 |
| Knowledge only (math) | 0.760 | 0.706 | 0.727 | 0.178 | 0.60 | **1.000** | 0.934 | 0 |
| Hybrid | 0.760 | 0.696 | 0.727 | 0.133 | 0.65 | 0.983 | 0.934 | 4 |
| 0.4.0-rc.2 on the same records | 0.656 | 0.578 | 0.606 | 0.102 | 0.55 | 0.832 | 0.815 | 33 |
| Production 0.2.0 path | 0.249 | 0.181 | – | – | – | – | – | – |

Production 0.2.0's label set covers only 16 of the 33 held-out mechanisms.

**The neural network adds nothing to the ranking.** Development fusion selection chose `w_nn = 0` (`w_kb 3`,
`w_ev 0.5`), so the hybrid ranks exactly as knowledge plus learned evidence does. The network enters only
through the confidence model, where it raises coverage from 0.60 to 0.65. The cost is 4 confident errors
(`depver_node_api` → `eng.type_mismatch`) that knowledge-only mode abstained on. Knowledge-only mode is the
safer selective predictor on these families. The integration session's claims record for run 04 (neural 0.492,
hybrid 0.772 = rules alone on the protocol-1 held-out families) is accurate and holds again here.

### Causal structure, contradictions and unknowns (hybrid; 0.4.0-rc.2 in brackets)

| Condition | n | Result |
|---|---|---|
| Cascade (root fault in one process, symptom in its client) | 44 | root cause 0.545 [0.364]; symptom picked as root 0.000 [0.455]; answered wrong 0.000 [0.091] |
| Multi-fault (two independent faults) | 120 | flagged 0.550, all roots identified 0.392 [same as rc.2] |
| Mixed (two roots plus a cascade symptom) | 60 | flagged 0.517, all roots 0.333, symptom recognised 1.000 |
| Contradictory observations | 120 | flagged 0.900, abstained 1.000, fresh evidence (rerun) requested 0.900. By kind: file 9/9, import 5/5, status 94/106 |
| Incomplete evidence (failure statement removed) | 150 | abstained 1.000, evidence requested 1.000 |
| Unfamiliar mechanisms (6 new out-of-taxonomy families) | 24 | abstained 24/24; AUROC of confidence for unknown vs known 0.927 |
| Open set overall | 876 | accuracy 0.722, macro-F1 0.550 |

Every multi-fault miss contains a component from a family that neither candidate recognises (most often
`schema_user_version`, `cfgsyn_toml_value` and `inipct_logformat`). rc.2 and rc.1 flag exactly the same 66 of
120 cases. Abduction is only as good as its per-segment diagnoses.

### Ablations (hybrid, held-out single faults unless stated)

| Variant | Forced acc. | ECE | Sel. acc. @80% | Confident errors | Note |
|---|---|---|---|---|---|
| Full candidate | 0.760 | 0.133 | 0.934 | 4 | |
| Without repository facts | 0.656 | 0.107 | 0.805 | 41 | Cascade root 0.364, answered wrong 0.18 |
| Without derived and repository facts | 0.578 | 0.197 | 0.707 | 69 | |
| Without the learned evidence model | 0.760 | **0.090** | **0.948** | 4 | Better calibrated: see unsuccessful experiments |
| Protocol-1 heuristic causal step | 0.760 | 0.133 | 0.934 | 4 | Cascade root 0.364, symptom picked 0.455 |
| Without the correctness model (posterior + τ) | 0.760 | 0.111 | 0.934 | 4 | Coverage 0.52 instead of 0.65 |

Structural evidence carries the improvement: repository facts add 10 points of forced accuracy and remove 37
confident errors. Causal abduction is what stops symptoms from being reported as root causes in cascades.

### Active diagnosis (real read-only probes executed by the evaluation harness in rebuilt projects)

| | Abstained before | Answered after ≤2 rounds | Accuracy of new answers | Requests used |
|---|---|---|---|---|
| Single faults, with repository | 125 | 16 (12.8%) | 1.00 | full_output 22, check_port 16 |
| Single faults, without repository | 139 | 16 (11.5%) | 1.00 | repository_layout 67, full_output 22, check_port 16 |

Requests resolve few held-out abstentions. Most abstentions here are families with no failure statement the
knowledge base recognises, such as `cfgsyn_toml_value` and `schema_user_version`. For those no catalogued
probe separates the candidates, and the ranker correctly proposes nothing. Every answer the requests produced
was correct. Incomplete-evidence cases always ask for the full output first.

### Run-04 sets (not blind)

| Set | rc.2 hybrid | 0.5.0-rc.1 hybrid |
|---|---|---|
| Independent set (60 records, 20 families; inspected during run 04) | forced 0.684; coverage 0.63; selective 0.917 | forced 0.702; coverage 0.70; selective **0.850** |
| Legacy run-03 held-out (23) | forced 0.913; coverage 0.74; selective 0.882 | forced 0.913; coverage 0.83; selective 0.895 |

**Regression:** on the independent set the candidate answers confidently where rc.2 abstained:
- `generated_file_stale` (out of taxonomy) is answered as `eng.import_name_missing` 3 times;
- `entrypoint_typo` is answered as `eng.import_name_missing`;
- `config_wrong_type` is answered as `win.registry_type` once.

The import-shaped cases show the same over-confidence that structural facts produce when they point
consistently in the wrong direction.

## Generalization gap

| | Development CV (out-of-family) | Held-out families |
|---|---|---|
| Forced accuracy | 0.964 | 0.760 |
| Selective acc. @80% | 0.980 | 0.934 |
| ECE (confidence) | 0.095 | 0.133 |
| Multi-fault flagged | 0.925 | 0.550 |

Development CV holds out whole families, but it does not hold out the *author*. Between CV runs 1 and 3 I fixed
development failures by adding rules and knowledge weights:
- library-internal chain causes;
- environment provenance;
- JSON validation in the repository;
- CRLF in curly quotes;
- a fact-pattern prefix bug.

This lifted CV from 0.926 to 0.964. Each rule was general in intent, but it was conceived while looking at
development families. CV therefore overstates transfer to families written separately. The 9 held-out
families scored at zero show what the rules lack:
- TOML values;
- `%` interpolation in INI files;
- float units in configuration;
- SQLite `user_version`;
- `len()` on an int;
- JS destructuring of a missing key;
- `new URL(undefined)`;
- doctest output;
- JS API version drift.

These are syntaxes and libraries the knowledge base has no vocabulary for. The neural network does not fill
the gap: it reaches 0.53 to 0.64 out of family, so fusion selection rightly gave it zero weight.

## Unsuccessful experiments

- **Learned evidence model.** It did not improve accuracy on held-out families (0.760 with or without it) and
  made calibration worse (ECE 0.133 against 0.090; selective accuracy at 80% coverage 0.934 against 0.948).
  On development data it was selected with `w_ev = 0.5`. It learns likelihood ratios that are sharp on
  development families and over-confident on new ones.
- **Family-balanced calibration**: worse on every development fold (cross-fitted ECE 0.11 to 0.25).
- **Platt scaling on the posterior**: worse than logistic over all features.
- **Two-stage gate × correctness**: equal to plain logistic (0.218 against 0.218) and not chosen.
- **Calibration to ECE < 0.05 was not reached even on development data.** Cross-fitted ECE stayed between
  0.09 and 0.11, because fold-level family difficulty varies: single-fault accuracy per fold ranges from 0.80
  to 0.95 at similar posteriors. Family-level shift breaks a calibrator fitted on other families. The target
  needs calibration data that resembles the deployment distribution, not more of the same generator.
- **Neural fusion weight**: every non-zero `w_nn` was worse in development CV (best non-zero 0.897 family-mean
  against 0.970). The network was kept only as confidence features.
- **Active diagnosis on single faults** resolves about 13% of abstentions. The probe catalogue covers paths,
  imports, packages, environment variables and ports. Most held-out abstentions are outside it.

## Benchmark limitations and disclosures

- **Blind benchmark not obtained.** Before this run I asked the evaluation session ("Kinora Operator
  reliability benchmark") for a new, independently generated, sealed benchmark. No benchmark or reply had
  arrived when the candidate was frozen. The freeze message (commit and checkpoint SHA-256) is being sent now
  so it can be scored blind later with `python -m kinora_operator.engineering.shadow predict`. I have not seen
  any of its scenarios or labels. **Update:** the evaluation session has confirmed that no blind diagnosis
  benchmark exists yet. It has written no scenarios or labels and is waiting for the owner's decision on
  whether to build one. It has not scored or checked this checkpoint. The blind result is **not obtained**.
- **Same generator for development and test.** Held-out families are separate programs, but I wrote them with
  the same harness and supervisor styles. Real projects will differ more.
- **Rules conceived while writing the protocol-2 test families.** Before the freeze I wrote these
  repository rules and the held-out families in the same sitting:
  - file-exists-elsewhere;
  - node version range check;
  - JS import cycles;
  - build-script detection;
  - shell-script launch scanning.

  They may favour those held-out families: `path_script_relative`, `depver_node_api`, `circ_node_require`,
  `build_static_bundle` and `entry_shell_start`. Of these, four score 1.0 and `depver_node_api` scores 0.
  The tilde-path and `.env.example` rules were deliberately not implemented.
- **Simulated port probe.** Ports differ per run, so `check port` probe outputs are simulated from the family
  specification (`hold_port` / `hang_port`). All other probes (ls, find, import, require.resolve, env, rerun)
  ran for real in the rebuilt project.
- **Independent set seen.** The run-04 independent set was inspected during run 04 and is not blind (labelled
  `independent_seen_in_run04` in the report).
- **Protocol-1 test families retired.** They were evaluated and their failures read in run 04, so protocol 2
  moved them into development. Protocol-1 numbers are not comparable with protocol-2 numbers.
- **Sample sizes.** The node families have 4 records each, because Node seeds are fewer. Several cells rest on
  2 to 7 records.
- **Hardware.** Only Linux x86_64 was available. No machine is attached to this session, and the Windows CI
  runners are blocked by GitHub billing (reported by other sessions). I did not benchmark Windows or Raspberry
  Pi. Pure-Python latency (no NumPy) is reported as the Pi proxy; a Pi 4 is typically 3 to 5 times slower per
  core, which would put the pure-Python hybrid mean near 6 to 10 ms (an estimate, not a measurement).

## Recommendation

Do not promote. Keep 0.2.0 in production and 0.4.0-rc.2 and 0.5.0-rc.1 as research candidates. If a research
candidate is used at all, run it in shadow with `w_ev = 0` (the better-calibrated ablation) and knowledge-only
selective answers. The next run should:
1. Obtain the sealed blind benchmark before any further rule work.
2. Collect real, sanitised failure logs (shadow replay of planning-session episodes) as calibration data.
3. Extend the knowledge vocabulary to configuration formats and libraries by learning patterns from data, not
   by adding hand rules after reading failures.

## Files

- `training.log`: full run log, including the parameter hash before evaluation.
- `SHA256SUMS.json`: checksums of every file in the checkpoint directory.
- `models/engineering-research/0.5.0-rc.1/report.json`: every number above, with per-family results and failure cases.
- `models/engineering-research/0.5.0-rc.1/data/*.jsonl`: the exact records, with manifests.
