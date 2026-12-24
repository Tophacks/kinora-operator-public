# Kinora Operator: engineering diagnosis intelligence, run 06

Date: 2026-12-23. Private research, branch `development/operator-intelligence`.
Candidate: `models/engineering-research/0.6.0-rc.1/` (protocol 3). Baseline: `models/engineering-research/0.5.0-rc.1/` (protocol 2, run 05).

*Numbering:* a parallel session published run 05 and `0.5.0-rc.1` while this run was being evaluated, so this run became
run 06. The baseline evaluated here was retrained in this run; its weights and parameters are identical to the published
checkpoint, only its creation date and data manifest differ (this copy is in commit `ec7f649`). Paths inside
`results.json`, the logs and the checkpoint's `report.json` keep the earlier name.

**Status: experimental, not activated.** The application still loads `models/engineering/0.2.0`, which is unchanged.

## 1. Answer

*Does neural training improve on the mathematical knowledge system?* **Only partly, and not provably in top-1 accuracy.**

- Forced to name one cause, hybrid and mathematical-only tie on new Python/Node/shell families (0.788 each) and on the
  independent benchmark (0.769 each). On four unseen languages the hybrid scores 0.532 against 0.489; the interval of the
  difference includes zero.
- As configured, the hybrid gives many more correct answers than mathematical-only (for example 0.73 against 0.45 of
  families). A post-hoc check (section 5) shows that part of this comes from where each system's threshold landed. **At
  an equal error rate no hybrid-over-mathematical difference is statistically established.**
- Neural-only is not usable: its confidence never separates right from wrong well enough, so it abstains almost always.
- A small *pretrained* text encoder is the strongest neural signal found: +17 points forced accuracy on unseen languages
  (0.532 to 0.704, 95% CI +7 to +29). It did not yet produce more correct *answers* there (0.397 to 0.411).
- On the independent benchmark's specific mechanisms the new candidate is **worse than protocol 2**: it answers correctly
  in 0.56 of cases, against 0.69.

`0.6.0-rc.1` should not be promoted.

## 2. What was built

| Part | File | Idea |
|---|---|---|
| Reading | `semantics.py` | Finds the failure headlines, turns them into plain words, and matches general patterns and project path facts, whatever the language |
| Knowledge + causal reasoning | `knowledge.py`, `diagnosis.py` | Mechanism priors and symptoms, causal abduction (single / cascade / several faults), contradiction checks, evidence requests |
| Network | `neural.py` (`v4` features) | 48-unit MLP over the plain words |
| Neural-symbolic reranker | `diagnosis_v3.py` | 236 parameters shared by all mechanisms. It sees only *relations* between knowledge and network (who fires, margin, agreement), never which mechanism, so it learns when to trust which source. Trained with random knowledge patterns removed |
| Abstention | `diagnosis_v3.py` | One correctness model per mode, fitted on out-of-family, out-of-language predictions, threshold set for 5% error among answers |

Hybrid inference is pure Python: 3.8 ms mean, 5.3 ms p95 (mathematical-only 1.5 ms, neural-only 1.6 ms). With the
pretrained encoder: about 13 ms mean, 39 ms p95, plus a 90 MB model file and two extra dependencies.

## 3. Data separation

Every record comes from a program that was really executed and really failed, or from the authorised, sanitised traces
already in this repository. The split is by failure *family*, never by record.

| Set | Families | Records | Role |
|---|---|---|---|
| Python/Node/shell development | 102 collected | 1,161 | training |
| Ruby, Go, PHP development | 58 | 615 | training |
| Unfamiliar development failures | 13 | 77 | calibration of abstention |
| Historical traces | - | 425 | training |
| `families`: Python/Node/shell, held out | 33 | 358 + derived | evaluation |
| `ecosystems`: Java, Perl, Rust, C, held out | 47 | 406 + derived | evaluation |
| Unfamiliar failures, held out | 12 | 72 | evaluation |
| `reliability`: independent benchmark `edad72b` | - | 159 | evaluation |
| `run04_seen` | 19 | 38 | regression check only; its failures were read after run 04 |

Order of events, each a commit: held-out `families` frozen (`e5ede2e`); `ecosystems` and the benchmark labels frozen
(`4f7ece3`); code and evaluator frozen (`6a1a8d7`); checkpoint frozen (`74d7630`); baseline trained (`ec7f649`); one
evaluation. Identical texts shared with development were removed. Nothing was changed after the results were seen.

## 4. Held-out results

Means over families, with 95% family-bootstrap intervals. "Right" and "wrong" count only the answers the system chose to
give; the remainder is abstention.

**New Python/Node/shell families (33)**

| System | Forced accuracy | Right | Wrong | ECE | AURC |
|---|---|---|---|---|---|
| Neural only | 0.576 [0.39, 0.73] | 0.000 | 0.000 | 0.248 | 0.199 |
| Mathematical only | 0.788 [0.64, 0.91] | 0.455 | 0.000 | 0.108 | 0.044 |
| **Hybrid** | 0.788 [0.64, 0.91] | 0.727 | 0.030 | 0.131 | 0.025 |
| Hybrid + pretrained encoder | 0.788 [0.64, 0.91] | 0.727 | 0.061 | 0.104 | 0.029 |
| Protocol 2 hybrid (0.5.0-rc.1) | 0.727 [0.58, 0.88] | 0.576 | 0.030 | 0.133 | 0.036 |
| Run 04 hybrid (0.4.0-rc.2) | 0.606 [0.45, 0.76] | 0.394 | 0.091 | 0.102 | 0.209 |
| Production 0.2.0 (never abstains) | 0.212 [0.09, 0.36] | 0.212 | 0.788 | 0.253 | 0.566 |

**Java, Perl, Rust, C (47)**

| System | Forced accuracy | Right | Wrong | ECE | AURC |
|---|---|---|---|---|---|
| Neural only | 0.501 [0.36, 0.64] | 0.053 | 0.000 | 0.221 | 0.276 |
| Mathematical only | 0.489 [0.34, 0.64] | 0.245 | 0.017 | 0.269 | 0.203 |
| **Hybrid** | 0.532 [0.39, 0.68] | 0.397 | 0.017 | 0.148 | 0.180 |
| Hybrid + pretrained encoder | 0.704 [0.58, 0.83] | 0.411 | 0.036 | 0.226 | 0.122 |
| Protocol 2 hybrid | 0.392 [0.26, 0.53] | 0.128 | 0.021 | 0.081 | 0.322 |
| Run 04 hybrid | 0.392 [0.26, 0.53] | 0.117 | 0.016 | 0.161 | 0.315 |
| Production 0.2.0 | 0.210 [0.11, 0.33] | 0.210 | 0.790 | 0.152 | 0.489 |

**Independent benchmark, cases with a specific mechanism (52)**

| System | Forced accuracy | Right | Wrong | ECE | AURC |
|---|---|---|---|---|---|
| Neural only | 0.673 [0.54, 0.79] | 0.000 | 0.000 | 0.330 | 0.189 |
| Mathematical only | 0.769 [0.65, 0.88] | 0.288 | 0.038 | 0.079 | 0.099 |
| **Hybrid** | 0.769 [0.65, 0.88] | 0.558 | 0.077 | 0.151 | 0.073 |
| Hybrid + pretrained encoder | 0.827 [0.71, 0.92] | 0.712 | 0.077 | 0.103 | 0.060 |
| Protocol 2 hybrid | 0.750 [0.63, 0.87] | **0.692** | 0.038 | 0.108 | 0.054 |
| Production 0.2.0 | 0.385 [0.25, 0.52] | 0.385 | 0.615 | 0.193 | 0.267 |

A further 93 benchmark cases are plain behaviour defects (label "the test asserts something the code does not do").
There the hybrid scores 0.656 and mathematical-only 0.473.

Production 0.2.0 knows only 26 mechanisms and cannot abstain, so its wrong rate partly measures missing coverage.

**Paired differences, forced accuracy** (95% interval; families better / worse)

| Comparison | New families | New languages | Benchmark |
|---|---|---|---|
| Hybrid - mathematical | 0.000 (0 / 0) | +0.043 [-0.05, 0.14] (5 / 2) | 0.000 [-0.06, 0.06] (1 / 1) |
| Hybrid - neural | +0.212 [0.09, 0.36] (7 / 0) | +0.031 [-0.08, 0.14] (6 / 3) | +0.096 [0.00, 0.19] (6 / 1) |
| Hybrid - protocol 2 hybrid | +0.061 [0.00, 0.15] (2 / 0) | +0.140 [0.00, 0.28] (12 / 3) | +0.019 [-0.04, 0.10] (2 / 1) |
| Encoder hybrid - hybrid | 0.000 (0 / 0) | **+0.172 [0.07, 0.29]** (10 / 1) | +0.058 [0.00, 0.13] (3 / 0) |

There are many comparisons here and no multiplicity correction, so single results near p = 0.05 are weak.

**Ablations of the hybrid, forced accuracy (new families / new languages / benchmark)**

| Variant | |
|---|---|
| Full | 0.788 / 0.532 / 0.769 |
| Without the new general knowledge | 0.758 / 0.498 / 0.808 |
| Without repository context | 0.667 / 0.528 / 0.769 |

Repository context matters where projects have structure. General knowledge helps the first two sets and slightly hurts
the benchmark. Without it, the hybrid leads mathematical-only by 0.03 / 0.11 / 0.10 (intervals reach or approach zero):
the network helps most where hand-written knowledge is missing.

**Other training seeds (4).** Hybrid: 0.79-0.82 / 0.54-0.59 / 0.75-0.77. The reported seed is the lowest of the five on
new languages. Correct answers vary more (0.61-0.79 on new families), because the threshold moves with the seed.

## 5. Is the hybrid better, or just less cautious?

Written after the results were seen (`posthoc.py`). Both systems get the most permissive threshold that keeps
wrong answers within the same budget; the table shows correct answers.

| Wrong answers allowed | New families: math / hybrid | New languages: math / hybrid | Benchmark: math / hybrid / protocol 2 |
|---|---|---|---|
| 0% | 0.545 / 0.667 | 0.138 / 0.340 | 0.269 / 0.250 / 0.404 |
| 2% | 0.545 / 0.667 | 0.333 / 0.397 | 0.269 / 0.346 / 0.519 |
| 5% | 0.545 / 0.727 | 0.418 / 0.397 | 0.385 / 0.519 / 0.731 |

The hybrid is ahead in seven of nine cells, but **every interval for hybrid minus mathematical includes zero**. Against
protocol 2 the gain on new languages is solid (all three intervals above zero). On the benchmark protocol 2 is ahead
at every budget, though those intervals include zero.

## 6. Abstention, causes, contradictions (hybrid)

| Evidence | New families | New languages |
|---|---|---|
| Unfamiliar failure: abstained | 24 / 24 | 48 / 48 |
| Incomplete evidence: abstained | 100% | 100% |
| Contradictory evidence: abstained | 90% | **63%** |
| Two faults: flagged as several | 82% | 75% |
| Two faults: both roots named | 41% | 20% |
| Cascade: root named (forced) | 55% | 60% |
| Cascade: answered wrongly | 9% | 17% |

Mathematical-only is more cautious on contradictions (98% / 70%) and never answered a cascade wrongly. The hybrid buys
its extra answers partly here.

The 5% error target among given answers was met on record level for new families (1.5%) and new languages (4.0%), and
**missed on the benchmark (12%)**. Calibration error stays above 0.1 on all three suites.

Active evidence requests were re-evaluated only for protocol 2 (0.5.0-rc.1): after asking, 71% of incomplete cases were
answered with 98% accuracy, and 64% of contradictory cases with 96%. Protocol 3 inherits the code but was not measured.

## 7. Known failures

`results.json` lists every failing family with evidence. Systematic ones:

- **Confidently wrong:** `depver_node_api` (a changed package API read as a type error), `c_missing_header` (read as a
  missing folder), and benchmark cases where behaviour defects mention time-outs (INF-019, NOV-024, REC-017).
- **Rust** is weakest (0.33). Five of twelve families are pulled towards "missing environment variable".
- **Contradictions in new languages** are flagged only 24% of the time, because the status check knows few of their
  success and failure phrases.
- **False "several faults"** on plain benchmark cases (7), a regression that protocol 2 does not show.

## 8. Limits on these conclusions

- The same developer wrote the `ecosystems` families, the reading code and the patterns. The families were frozen first
  and their evidence was not read, but shared assumptions are possible. The word list for headlines includes general
  terms such as "undeclared".
- General knowledge was written from Ruby/Go/PHP development evidence, so accuracy on those languages is optimistic and
  is not reported as a result. Fusion and calibration were therefore selected with it switched off.
- `reliability` is the already published operator benchmark, adapted to diagnosis. It is **not** the sealed blind
  benchmark that run 05 requested, which does not exist yet.
- Benchmark labels were assigned from scenario titles only, before any prediction. They allow several answers in places
  and have not been reviewed by a second person.
- 33, 47 and 52 families give wide intervals. Differences under about 10 points cannot be resolved.
- The Python/Node/shell held-out families were also evaluated by the parallel run 05, for protocol 2 only.
- The evaluation harness had a caching bug: a record could be given another record's repository once earlier data had
  been freed. It was found and fixed after this evaluation. Re-scoring with the fix changed no answer in 19,470
  predictions, and retraining with it reproduced the parameters to about four decimals, so no number here changed. Six
  confidences of the protocol 2 mathematical arm vary by up to 0.005 between processes (hash order).
- Protocol 2's own held-out numbers were visible in its training log before this evaluation. Protocol 3 was already
  committed and was not changed.
- Linux only. No physical Windows or Raspberry Pi validation, and no human-labelled field traces.
- **These held-out suites are now spent.** Their failures have been read, so the next run needs new ones.

## 9. Next steps

1. Distil or ship the pretrained encoder. It is the only change with a clear accuracy gain on unfamiliar languages.
   Recalibrate it on more languages so the gain reaches answers.
2. Find why protocol 3 lost benchmark answers to protocol 2. The false "several faults" are the first suspect.
3. Collect outside-authored, human-labelled failures as the next held-out set.
4. Not met for activation: calibration error up to 0.1, no confident systematic errors, Windows validation, repair
   skills for the extended mechanisms, owner review.

## 10. Reproduce

```bash
python -m kinora_operator.engineering.train_intelligence_v3 --version my-run --out models/engineering-research --data models/engineering-research/0.6.0-rc.1/data
```

```bash
python -m kinora_operator.engineering.evaluate_v3 --model models/engineering-research/0.6.0-rc.1 --protocol2 models/engineering-research/0.5.0-rc.1 --data experiments/operator-intelligence-run-06/data --out /tmp/rescore
```

```bash
python experiments/operator-intelligence-run-06/posthoc.py
```

Omit `--data` to execute the corpus again (needs Ruby, Go, PHP, Java, Perl, Rust and C toolchains); counts can then differ
slightly. The encoder arm needs `--encoder FOLDER` with `sentence-transformers/all-MiniLM-L6-v2` (Apache-2.0, ONNX file
SHA-256 `6fd5d72f...46452`, checked on load), `onnxruntime` and `tokenizers<0.23`. It is not included here. Training took
206 s and evaluation 246 s on 4 CPUs. Seeds: 2028 for the candidate, 1-4 for the repeats, whose checkpoints are not kept.

Files: `results.json` (all metrics, failures, manifests), `predictions.json`, `data/` (**never train on it**),
`posthoc.json`, `training.log`, `evaluation.log`, `SHA256SUMS.json`.
