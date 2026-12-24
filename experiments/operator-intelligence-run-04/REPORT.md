# Kinora Operator: engineering diagnosis intelligence, run 04

Date: 2026-12-22. Private research. Branch `development/operator-intelligence`, based on `3c0d804`
(run 03). Candidate checkpoint: `models/engineering-research/0.4.0-rc.2/`. It was trained at commit
`1f83b8a` with a clean working tree.

**Status: experimental, not activated.** The application still bundles and loads
`models/engineering/0.2.0`. The repair loop's mechanisms, skills, authorisation and execution are unchanged.

## 1. Starting point (inspected before any change)

- **Diagnosis network 0.2.0:** a hashed n-gram MLP. It knows 26 mechanisms and was trained on generated
  exercises (Linux, plus the Windows CI runner).
- **Run 03 candidate** (0.3.0-demo, 31 classes): never placed in `models/`. It is loaded only by the demo runner.
- **Knowledge base:** 33 hand-written mechanisms, each with regex symptom weights. `knowledge.rank` fuses it
  with the network and memory using Bayesian log-scores (tempered, λ capped by provenance).
- **Run 03 "held-out" set:** 23 records. They came from the same 12 mechanisms, and the same kind of snippets,
  as its training set. Its 91% therefore measured within-family accuracy, not generalisation to new failure
  families.
- **Production activation path:** `windows/intelligence.py: bundled_model()` loads whichever
  `models/engineering/*` folder sorts last, and the Windows spec bundles every folder there. Any new folder in
  `models/engineering/` would therefore go live silently. Research checkpoints now go to
  `models/engineering-research/`. `train_intelligence` refuses to write into `models/engineering/`, and a test
  guards both rules.
- **Repair loop coupling:** `loop.py` maps every `knowledge.MECHANISMS` entry to a repair skill in `SKILLS`.
  New mechanisms therefore cannot be added to `MECHANISMS` without changing the loop's behaviour.

## 2. What changed

All changes are in the owned modules (`kinora_operator/engineering/` diagnosis, training and knowledge) plus
one new test file. Planning, authorisation and execution modules are untouched: `loop.py`, `approval.py`,
`execution.py`, `skills.py`, `llm_planner.py` and `router.py` are not in the diff.

| Module | Change |
|---|---|
| `failure_corpus.py` (new) | Generates failure problems and really executes them. **99 failure families over 33 mechanisms**: 2 development families and 1 held-out test family each, fixed in `TEST_FAMILIES` before any training. Plus **7 unfamiliar families** (recursion, division by zero, gzip, regex, math domain, XML, Node stack overflow). Families are Python, Node.js and bash programs. Evidence arrives through 4 transports (raw, supervisor, timestamped log, JSON event). Also derives cascades, conflicts and incomplete evidence. Sanitises temp roots, homes, user and account names, interpreter paths and credential-like strings. |
| `evidence.py` (new) | Interprets evidence semantically: canonical text independent of transport, sections, failure events (type, message, errno/code, the project's own source line), exception-chain roles (cause / consequence), evidence-quality signals, and **derived facts**. Derived facts are symbolic conclusions from the evidence's structure: an import cycle, a missing module inside the project's own package, a missing file under build output, a missing path being opened for writing. |
| `knowledge.py` | **17 extended mechanisms**: circular import, stale import, missing config key, type mismatch, encoding, CRLF script, missing exec bit, stale lock, schema mismatch, source syntax, identifier typo, missing entry point, unbindable address, timeout, disk full, test assertion, null reference. Plus a **causal graph** (`CAUSES`: which mechanisms are downstream symptoms of which root causes). These live in `EXTENDED` / `TAXONOMY`, **not** in `MECHANISMS`. They are advice-only (`advise:*`). An exact literal prefilter speeds up symptom scoring; the scores are identical. |
| `neural.py` | Feature sets v2 and v3 (focus grams from failure events and derived facts; context down-weighted). A coverage index that flags unfamiliar evidence. A NumPy fast path with a pure-Python fallback. Training options: fixed epochs, external temperature, precomputed matrices. 0.2.0 loads and scores exactly as before (accuracy 0.9868, macro-F1 0.9778, ECE 0.0141 on its validation set). |
| `diagnosis.py` (new) | `HybridDiagnoser` with **hybrid / neural / math** modes. It separates symptoms from root causes using per-section and per-chain-link fusion plus the causal graph. It flags **conflicts** (unrelated strong explanations) instead of picking one. It abstains for an explicit reason: `no_failure_statement`, `conflict` or `low_confidence`. Confidence comes from a logistic **correctness model** fitted on out-of-family predictions. |
| `train_intelligence.py` (new) | The reproducible protocol below. It writes a versioned checkpoint, data and manifests, SHA-256 sums and `report.json`. |

## 3. Data and protocol

**Sources.** All records come from real execution in this container (Linux, 4 CPUs, Python 3.13.18,
Node v22.24.0):

- generated problems in disposable directories;
- the authorised historical traces already in this private repository (0.2.0 train/validation, run 03
  train/validation), re-sanitised on load (425 records after QC);
- the 22 independently authored benchmark families (`benchmarks/independent/`), as a second held-out set.
  20 apply on Linux. Each was observed the way the repair agent observes it (`EngineeringAgent.observe`).

No client data, personal data, network research or external LLM calls were used. Records with credential-like
strings are redacted.

| Split | Records | Use |
|---|---|---|
| Development families (66 families × 24 seeds, deduplicated) | 1,179 | training, grouped CV |
| Historical traces (re-sanitised) | 425 | training only (always on the training side of every fold) |
| Development cascades / incomplete / conflicts | 88 / 150 / 80 | training (cascades), abstention fitting |
| **Held-out test families** (33 families, seeds 5000+) | 311 single, 44 cascade, 120 conflict, 150 incomplete | final evaluation only |
| **Unfamiliar families** (7, no mechanism in any taxonomy) | 40 | final evaluation only |
| **Independent benchmark families** (20, Linux-applicable) | 60 | final evaluation only |
| Run 03 held-out (legacy) | 23 | final evaluation only |

Test records identical (after normalisation) to any development record were dropped (211). Families, not
instances, are the unit of splitting.

**Selection used development families only:**

- **Grouped CV.** Fold *k* holds out the *k*-th development family of every mechanism. It chose:
  - features v3 and 32 hidden units (grid: v1/v2/v3 × 32/64);
  - 63 epochs;
  - temperature 1.037, fitted on out-of-fold logits;
  - fusion weights w_kb = 2.0, w_nn = 0.1 (grid 3×4);
  - segment threshold 0.5.
- **Leave-mechanisms-out folds** (4 groups; each group removed from the network *and* the knowledge base)
  produced realistic unfamiliar evidence from development families. Together with the out-of-family
  predictions and derived incomplete evidence, these trained the correctness model.
- **Abstention thresholds** were set for a **target selective risk of 10%** on those CV rows: hybrid τ = 0.774,
  neural τ = 0.971, math τ = 0.780.
- The test incomplete-evidence derivation includes a mode (`head`) that development never saw.

**Frozen evaluation.** The code was committed and the final network trained on all development data. The
held-out suites were then evaluated once.

**Disclosures affecting independence:**

1. The names of the extended mechanisms were chosen with knowledge of the independent families' names and
   one-line descriptions. Those families' labels (`INDEPENDENT_LABELS`) were written from the descriptions
   before any of their evidence was produced. Their evidence was never read during development.
2. While debugging the generators, the raw output of three held-out test families was printed once
   (`circ_package_init`, `test_node_assert`, and `crlf_env_python` via its expect pattern). No knowledge-base
   pattern was written from them.
3. Knowledge-base refinements and derived facts were developed against development-family evidence. The
   math column of the CV table is therefore optimistic.
4. A 3-seed smoke test printed its (tiny) test metrics once.
5. Candidate rc.1 completed the frozen evaluation, then was **discarded** because the sanitiser had missed
   escaped Windows paths and `icacls` account names in 39 historical traces. The only change for rc.2 was
   sanitisation (commit `1f83b8a`); protocol, seeds and grids were identical. rc.1's held-out numbers for
   math and hybrid were identical to rc.2's. Its neural-only forced accuracy was 0.547 (rc.2: 0.492).
6. All labels in the generated sets are injected by construction. They are not human judgements.

## 4. Results on held-out failure families (rc.2, frozen)

"Forced" means top-1 with abstention disabled. Coverage and selective accuracy are at the CV-chosen threshold
(target risk 10%). ECE uses 10 bins.

| Held-out families | Neural only | Math only (KB + facts + causal) | **Hybrid** | 0.2.0 production path |
|---|---|---|---|---|
| Single faults, n=311: accuracy (forced) | 0.492 | 0.772 | **0.772** | 0.408 |
| macro-F1 (forced) | 0.303 | 0.740 | **0.740** | 0.278 |
| ECE of reported confidence | **0.147** | 0.210 | 0.186 | – |
| ECE of posterior | 0.147 | 0.210 | 0.168 | – |
| Coverage at target risk | 0.219 | 0.582 | **0.595** | (never abstains) |
| Selective accuracy (answered) | 0.765 | 0.890 | **0.892** | – |
| AURC (lower is better) | 0.364 | 0.180 | **0.176** | – |
| Cascades, n=44: root cause chosen (forced) | 0.636 | **0.727** | **0.727** | – |
| Cascades: symptom wrongly chosen as cause | 0.000 | 0.091 | 0.091 | – |
| Conflicts, n=120: flagged as conflict | 0.000 | 0.525 | **0.725** | – |
| Conflicts: both causes identified | 0.000 | 0.375 | **0.517** | – |
| Conflicts: answered with one cause only | 0.092 | 0.233 | **0.142** | – |
| Incomplete evidence, n=150: abstained | 1.000 | 1.000 | 1.000 | – |
| Unfamiliar families, n=40: abstained | 1.000 | 1.000 | 1.000 | – |
| Unfamiliar vs familiar AUROC (by confidence) | 0.876 | 0.970 | **0.996** | – |
| **Open-set** (all 665; abstain = unknown, flag = conflict): accuracy | 0.376 | 0.665 | **0.707** | – |
| Open-set macro-F1 | 0.106 | 0.474 | **0.517** | – |

The 0.2.0 path cannot name 17 of the 33 held-out mechanisms; they are outside its label set. That
explains its 0.408.

**Independent benchmark families** (20 families, 60 records, written by a separate agent session):

| | Neural | Math | **Hybrid** |
|---|---|---|---|
| Accuracy (forced, accepted labels) | 0.544 | 0.684 | **0.684** |
| macro-F1 (forced) | 0.582 | 0.676 | **0.676** |
| ECE | 0.229 | 0.231 | **0.178** |
| Coverage | 0.316 | 0.351 | **0.632** |
| Selective accuracy | 0.667 | **0.950** | 0.917 |
| Families mostly correct (forced) | 12/20 | 15/20 | 15/20 |

**Run 03 held-out** (23 records, within-family): neural 0.957, math 0.913, hybrid 0.913, 0.2.0 path 0.913.

**Generalisation gap (CV vs held-out), forced accuracy:** hybrid 0.922 → 0.772, math 0.936 → 0.772,
neural 0.543 → 0.492. Out-of-family CV over-estimates held-out performance by about 15 points for the
symbolic modes. Part of this comes from knowledge engineering on development families (disclosure 3).

### Neural-only vs math-only vs hybrid

- **The neural network alone does not generalise to unseen families** (0.49 held-out; 0.54 out-of-family
  CV). It is a bag of hashed n-grams trained on 2 families per mechanism. CV gave it a fusion weight of
  only 0.1. It does well inside families (0.957 on run 03), which is what earlier reports measured.
- **The symbolic reasoner carries the root-cause ranking.** The hybrid's forced accuracy is identical to
  math-only on every suite.
- **The hybrid's gains are in knowing when not to answer:**
  - more conflicts recognised (0.725 vs 0.525);
  - far fewer single-cause answers to two-failure evidence;
  - near-perfect separation of unfamiliar evidence (AUROC 0.996 vs 0.970);
  - better calibration (ECE 0.186 vs 0.210; independent 0.178 vs 0.231);
  - nearly double the coverage on independent families at similar selective accuracy;
  - the best open-set accuracy and macro-F1.
- **Abstention is reliable for missing evidence.** Every incomplete record and every unfamiliar-family
  record was abstained on, in all modes. Selective risk on held-out single faults was 10.8% against the
  10% target: 20 confident errors among 185 answers.

## 5. Calibration

The reported confidence is the correctness model's probability. On held-out families it is
**under-confident** for many correct families. Six whole families were correctly ranked yet abstained on:
`db_config_path`, `depver_pkg_resources`, `lock_held_since`, `path_template_dir`, `exec_node_spawn`, and
`up_node_fetch`. It is **over-confident** for two systematic confusions (below). ECE 0.186 is not good
enough for activation. The correctness model was fitted on development families whose
knowledge-base fit is optimistic, so it trusts the KB margin too much on new families.

## 6. Latency and compute

Measured on 200 held-out records in this container (4 CPUs, no GPU), per diagnosis, including evidence
interpretation:

| Path | Neural | Math | Hybrid |
|---|---|---|---|
| Pure Python (Windows build / Raspberry Pi path): mean / p95 ms | 1.78 / 3.01 | 1.16 / 1.79 | 1.20 / 1.84 |
| With NumPy: mean / p95 ms | 0.89 / 1.38 | 0.94 / 1.44 | 0.94 / 1.45 |
| 0.2.0 production path (`predict` + `knowledge.rank`, 26 mechanisms, no interpretation) | | | 0.85 / 1.47 |

Optimisations:

- **Exact literal prefilter for symptom regexes:** 151 of 156 patterns become prefilterable. Symbolic
  diagnosis went from 2.13 to 0.43 ms per record on development evidence, and production `knowledge.rank`
  benefits identically.
- **Scoring each mechanism once** instead of twice.
- **Vectorised network path** (0.2.0 model: 0.45 → 0.33 ms mean; pure Python 0.45 → 0.42 ms). Outputs match
  within 4e-7.

Model size: 132,688 parameters (4096×32 + 32×48), about 91 active features per record, a 2.3 MB JSON
checkpoint including a 1 Mbit coverage index. Training plus the full evaluation took 207 s on CPU.

## 7. Failure cases (hybrid, held-out)

**Confident errors**, 20 in total. These are the ones that matter for safety:

- `imp_moved_module` → `eng.dep_missing` (16/16 answered wrong). The evidence is
  `ModuleNotFoundError: No module named 'core.invoice'` with no frame inside `core/`. The "project package"
  derived fact needs such a frame, so it cannot fire, and it is indistinguishable from a missing third-party
  package without looking at the file system. Fix: an investigation fact (`sysops`) saying whether the
  top-level package exists in the project.
- `entry_node_main` → `eng.node_module_missing` (4/4 answered wrong). `node inedx.js` prints
  `Cannot find module '<project>/inedx.js'`. The absolute path should have pointed to an entry point; the
  KB pattern `Cannot find module '/` misses `<project>`-relative paths after sanitisation.

**Wrong but abstained** (safe):

- `cfgval_enum_level` (`ValueError: Unknown level: 'LOUD'`): no symptom pattern for it.
- `env_getenv_none` (`int(None)` TypeError): read as the *symptom* (null reference). The root cause
  (`os.getenv` of an unset variable) is visible only in the source line.
- `jsondata_jsonl_record`: read as config syntax.
- `crlf_env_python`: `env: 'python3\r'` was not matched.
- `datadir_node_write`: read as build output, because of its `out/` directory.

**Cascades:** 12 of 44 were not answered correctly. 4 are the `imp_moved_module` confusion carried over. The
rest abstained because the root segment was weak (`cfgval_enum_level`, `env_getenv_none`) or under-confident
(`db_config_path`).

**Conflicts:** 33 of 120 were not flagged. Most pair a family the KB cannot score strongly
(`cfgval_enum_level`, `env_getenv_none`) with a clear one, so only one segment is "strong".

**Independent families**, annotated after evaluation; the scores above are unchanged:

- `config_key_renamed` and `stale_pidfile` (abstained, `no_failure_statement`). The agent's observation step
  produced no failure evidence: `forbidden: empty command (no program to run)`, plus a stale log line
  containing an old `MemoryError` decoy. Abstaining was the correct response to that evidence. The gap is in
  project discovery, which is outside this assignment.
- `env_wrong_host` (answered `eng.config_value`). The evidence actually shows
  `invalid literal for int() with base 10: '"39912"   # tile API'`: an inline comment in `.env`. The blind
  label expected an unbindable address.
- `posix_crlf_script`. The evidence shows `KeyError: 'POLL_PORT'` (the variables were never exported); the
  CRLF root cause is not visible in it. Abstained.
- `entrypoint_typo` (`module 'memoserve.server' has no attribute 'mian'`) and `vendor_pin` (2× `dep_missing`
  instead of `dep_version`) are genuine misses.
- `csv_bom_encoding`, `posix_exec_bit` and `generated_file_stale` were correct but abstained, or correctly
  abstained (unknown).

`report.json` → `failures_hybrid` lists up to 25 cases per condition, with evidence tails.

## 8. Safeguards preserved

- `knowledge.MECHANISMS` (33 entries, each with a repair skill) and the defaults of `knowledge.rank` are
  unchanged, so the repair loop behaves exactly as before. Extended mechanisms cannot be selected by the
  loop (test `test_repair_loop_taxonomy_unchanged`).
- The bundled model is still 0.2.0 (test `test_bundled_model_is_still_the_released_one`). Research
  checkpoints must report "not activated". The trainer refuses `models/engineering/`.
- The diagnoser only diagnoses. It never authorises or executes, and its advice is text.
- Test suite: `tests/engineering` passes 67/67. Across all tests, 494 passed and 33 were skipped. One
  failure, `test_perception::test_real_inventory_runs`, is unrelated: the container has no Docker daemon,
  and the test fails identically on the base commit.

## 9. Reproduce

From the repository root at commit `1f83b8a` (or later with the same `kinora_operator/engineering/`), with
Python ≥ 3.9, NumPy (training only) and Node.js ≥ 18 on Linux:

```bash
python -m kinora_operator.engineering.train_intelligence --version 0.4.0-rc.2-repro --out /tmp/research-models
python -m pytest -q tests/engineering
```

The defaults are the ones used here: seed 2026, 24 development seeds, 16 test seeds, 3 independent seeds,
target risk 0.10, dim 4096. Set `KINORA_CV_ONLY=1` to stop after cross-validation (development decisions only).

- Process execution timing and the Node/Python versions change some evidence text, so exact record counts
  can differ slightly on other hosts.
- `data/*.jsonl` hold the exact records used, each with a manifest and SHA-256.
- `SHA256SUMS.json` covers every file of the checkpoint. The checkpoint SHA-256 is
  `55988e25220a98faa8fa164d6f13e4e9070dd1ba009ee1981b4e4af6e79ae8d3`.

Load the candidate explicitly:

```python
from kinora_operator.engineering import diagnosis
dg = diagnosis.load("models/engineering-research/0.4.0-rc.2/diagnosis.json")
```

## 10. Limitations and next steps

- No physical Windows or Raspberry Pi validation. Windows mechanisms rely only on historical CI traces, and
  the two Windows independent families were not applicable here.
- Every label is injected by construction. There are no human-labelled field traces.
- Node families yield few unique records after normalisation (3–4 per family).
- The network does not generalise across families. Next: more families per mechanism (≥ 5), an
  evidence-structured model (event-level inputs instead of a bag of n-grams), or a small local language model
  for semantic features. Each should be judged on held-out families, not within-family splits.
- The correctness model needs held-out-family-like data for fitting: a third family per mechanism used only
  for calibration.
- Root causes visible only in source lines (`int(os.getenv(...))`) need source-aware causal rules.
- Investigation facts (`sysops.investigate`) are not used in this evaluation. They would resolve the two
  systematic confident errors.
- **Activation criteria not met:** held-out ECE ≤ 0.1, no family with systematic confident errors, physical
  Windows validation, repair skills for the extended mechanisms, and owner review.
