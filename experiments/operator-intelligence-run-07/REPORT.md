# Kinora Operator: engineering diagnosis intelligence, run 07 (pretrained encoder)

Date: 2026-12-23. Private research, branch `development/operator-intelligence`.
Candidate: `models/engineering-research/0.7.0-rc.1/`. The protocol was fixed beforehand in `PROTOCOL.md` (`cb25e30`).

**Status: experimental, not activated.** The application still loads `models/engineering/0.2.0`, which is unchanged.

## 1. Answer

*Does a small pretrained text encoder improve on the knowledge system alone?* **Yes for accuracy; probably, but not firmly,
for the number of safe answers.** On 60 failure families in six languages nothing had been built on:

| Primary test, hybrid with encoder against mathematical only | Encoder | Mathematical | Difference (95%) |
|---|---|---|---|
| Forced accuracy | 0.778 | 0.513 | **+0.266** [0.14, 0.40], better on 21 families, worse on 4 |
| Correct answers with at most 5% wrong | 0.697 | 0.446 | **+0.251** [0.05, 0.40] |

Both intervals exclude zero, so the criterion set in advance is met. Two limits matter as much:

- **The second result depends on the training seed.** The candidate scored highest of four seeds there. The others reach 0.51,
  0.56 and 0.64, and only one of those three is significant. Forced accuracy holds for all four (+0.22 to +0.29).
- **The shipped threshold is too cautious.** It gives 34% correct and 1.7% wrong answers, no more correct answers than run 06's
  candidate (35%, 3.3% wrong). The 0.697 above needs a threshold set on the test data, which a deployment cannot do.

## 2. What was built

- **The encoder without its costs** (`encoder.py`). all-MiniLM-L6-v2 (Apache-2.0) now runs in plain NumPy, with its own
  tokenizer and weights stored as 8-bit integers. Checked against ONNX Runtime and the reference tokenizer on 368 texts: identical
  tokens, float vectors equal to 7 digits, 8-bit vectors with mean cosine similarity 0.9996 (lowest 0.998). **21 MB instead of 90 MB, and no
  new dependency.** The file is checked by SHA-256. Without it, or without NumPy, the diagnoser falls back to mathematical mode.
- **Fusion and confidence fitted only on honest families** (`train_intelligence_v4.py`): families that neither the knowledge
  base nor its general patterns were written from. Run 06 also calibrated on families the knowledge base already knew.
- **Familiarity as evidence** (`diagnosis_v4.py`): how close a failure is to the nearest known family.
- **Three structural corrections:** a test runner's summary is no longer counted as a second fault, a second fault needs its
  own support, and a stated failure with exit status 0 is a contradiction in any language.

## 3. Data separation

| Set | Families | Records | Role |
|---|---|---|---|
| All earlier development data, plus run 06's spent held-out families | 240 + 25 unknown + historical traces | 3,114 | development |
| Lua, R, Tcl, Elixir, OCaml, Octave | 60 | 457 + derived | held out, primary |
| New Python / Node | 15 | 87 + derived | held out, regression check |
| Mechanisms in no taxonomy | 6 | 44 | held out |
| Reliability benchmark | - | 159 | spent in run 06; not trained on, but see below |

Order: families and protocol frozen (`cb25e30`), code frozen, checkpoint frozen (`4a913d0`), one evaluation. Only reproduction
counts of the held-out families were looked at before. The benchmark is weaker evidence this time: the false "second fault" was
found by reading its failures.

## 4. Results

Means over families. "Right" and "wrong" are the answers given at the shipped threshold; the rest is abstention.

**Six unseen languages (60 families)**

| System | Forced accuracy | Right | Wrong | Right with at most 5% wrong | ECE |
|---|---|---|---|---|---|
| Mathematical only | 0.513 [0.39, 0.64] | 0.004 | 0.000 | 0.446 | 0.183 |
| Encoder network only | 0.685 [0.58, 0.79] | 0.000 | 0.000 | - | 0.283 |
| Hybrid, word network | 0.602 [0.48, 0.72] | 0.071 | 0.010 | 0.483 | 0.149 |
| **Hybrid, encoder** | **0.778** [0.68, 0.87] | 0.342 | 0.017 | **0.697** | 0.175 |
| Run 06 (0.6.0-rc.1) | 0.621 [0.50, 0.74] | 0.354 | 0.033 | 0.504 | 0.088 |
| Run 05 (0.5.0-rc.1) | 0.221 [0.12, 0.33] | 0.017 | 0.000 | 0.060 | 0.079 |
| Production 0.2.0 (never abstains) | 0.098 [0.03, 0.18] | 0.098 | 0.902 | - | 0.213 |

The hybrid beats both of its parts, so the combination matters: +0.27 on mathematical only and +0.09 on the encoder alone.
Against the word network the encoder adds +0.18 [0.08, 0.28] forced accuracy.

**Regression checks**

| System | New Python/Node (15): forced, right, wrong | Benchmark, specific mechanisms (52): forced, right, wrong |
|---|---|---|
| Mathematical only | 0.800, 0.200, 0.000 | 0.769, 0.250, 0.000 |
| **Hybrid, encoder** | 0.950, 0.687, 0.000 | 0.788, 0.673, 0.077 |
| Run 06 | 0.800, **0.800**, 0.000 | 0.769, 0.558, 0.077 |
| Run 05 | 0.733, 0.550, 0.067 | 0.750, **0.692**, 0.038 |

The benchmark answers lost in run 06 are nearly all recovered. On familiar languages the new candidate ranks better but answers
less often than run 06.

**Evidence conditions, unseen languages** (run 06 in brackets)

| Evidence | Result |
|---|---|
| Contradictory: abstained | 100% [73%] |
| Incomplete / unknown mechanism: abstained | 100% [100%] / 44 of 44 [44 of 44] |
| Two faults: both causes named | 41% [17%] |
| Two faults: flagged as several | 46% [53%]; on Python/Node **30% [73%]** |
| Two faults: answered as one cause | 6% [11%] |
| Cascade: root named | 70% [61%]; answered wrongly 4.5% [7.6%] |

The contradictions are generated in the form the new rule looks for, so 100% is optimistic. Most double faults that are no longer
flagged end as low-confidence abstentions: safe, but less informative.

**Speed:** 13.4 ms mean, 22 ms p95 (word network 2.1 ms, mathematical 1.0 ms). This misses the earlier 5 ms target.

## 5. Known failures

- **Underconfident on new languages.** Most failing families have the right cause ranked first and abstain. Calibration error is
  0.175, worse than run 06.
- **One family is confidently wrong:** `ex_module_dep`, a missing package that Elixir reports as an undefined function.
- **Weakest language:** Tcl (0.63).
- `lua_arith_type`, `tcl_dict_key` and `ml_assert` are not recognised as stating a failure at all.

## 6. Limits on these conclusions

- The same developer wrote the test families, the knowledge and the model. The families were frozen first and not read, but
  shared assumptions are possible. No sealed outside benchmark exists yet.
- The faults are small injected programs, not field traces. Linux only.
- The encoder was pretrained on public web text and has probably seen such error messages. That is the point of using it, but it
  means "unseen language" holds for this project's training, not for the encoder.
- These held-out families are now spent.

## 7. Recommendation

The encoder is worth keeping: this is the first neural component to improve accuracy clearly and repeatedly. **Do not promote
0.7.0-rc.1 yet.** In order:
1. Fix the threshold: fit it on single failures and on compound evidence separately, and average several seeds into one network to
   remove the seed dependence. Test on new families.
2. Obtain a sealed benchmark written by someone else.
3. Validate on physical Windows, and decide whether 13 ms and 21 MB suit the smallest target device.

## 8. Reproduce

```bash
python -m kinora_operator.engineering.train_intelligence_v4 --version my-run --encoder models/engineering-research/0.7.0-rc.1/encoder.npz
```

```bash
python -m kinora_operator.engineering.evaluate_v4 --rehearsal --model models/engineering-research/0.7.0-rc.1 --data experiments/operator-intelligence-run-07/data --out /tmp/rescore
```

Re-scoring changed none of 8,855 answers. Training took 471 s with other jobs running, evaluation 110 s. Seeds: 2029 for the
candidate, 1 to 3 for the repeats, whose checkpoints are not kept (`posthoc_seeds.py`). Running the corpus again without `--data`
also needs the Ubuntu packages lua5.4, lua-socket, lua-cjson, r-base-core, tcl, elixir, erlang-eunit, ocaml-nox and octave.
`encoder.npz` can be rebuilt with `python -m kinora_operator.engineering.encoder convert`.
