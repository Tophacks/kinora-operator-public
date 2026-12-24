# Software engineering

`kinora_operator/software` takes an objective and a project, finds what is wrong, repairs it, tests the repair and reports what was verified. It needs only the Python standard library. A language model on the same machine is optional. `kinora-operator code repair` uses this engine for every supported language.

```bash
python3 -m kinora_operator.software inspect ~/projects/shop
```

```bash
python3 -m kinora_operator.software engineer ~/projects/shop --objective "fix the checkout total"
```

```bash
python3 -m kinora_operator.software engineer ~/projects/shop --objective "implement refunds as described in the README; do not touch api.py" --model-port 8081
```

```bash
python3 -m kinora_operator.software rename ~/projects/shop calc_total cart_total
```

```bash
python3 -m kinora_operator.software diff ~/projects/shop main feature
```

`inspect` and `diff` run nothing from the project. `engineer` and `rename` run the project's own checks and tests in a throwaway copy.

An objective can narrow the work: "only change `src/`", "do not touch `api.py`". It can also name a command, for example `` `python -m shop check` ``, which then has to succeed as well. Commands that could change other systems (deploy, install, push, delete and similar) are never run.

## How a repair works

| Step | What happens | Where |
|---|---|---|
| Understand | Symbols, imports, calls, file dependency graph, cycles, entry points, core modules, code no test reaches | `model.py`, adapters |
| Diagnose dependencies | Missing, undeclared and incompatible packages; removed standard-library modules; runtime version constraints. Read-only | `deps.py` |
| Reproduce | Checks and tests run twice in a copy; tests that change their result are set aside as flaky | `repair.py` |
| Localise | Per-test coverage (Ochiai), stack frames, compiler diagnostics, recent changes, words of the objective. Without per-test coverage, the static call graph from the failing test | `localize.py` |
| Explain | Known defect mechanisms, each with its cause: shared default arguments, changed return contracts, loops that skip or never end, wrong units, unescaped input and others. Misspelled file references and data files that do not parse | `mechanisms.py`, `brace_mechanisms.py`, `references.py` |
| Repair | Edits with a cause first, then those derived from the error, then small changes to suspicious lines. Several partial repairs are followed at once, so faults in different files can be fixed together. A defect with a known cause is also corrected where else it occurs | `repair.py` |
| Ask | Only if that gives no sure answer and a local model is configured: it proposes corrected or new functions. Its edits have no privileges and pass the same checks | `advisor.py` |
| Compare with the documentation | Examples in documents and docstrings, and documented commands. They can confirm or contradict an edit, and define "works" for a project without tests | `oracle.py` |
| Verify | The patch is applied to a fresh copy and everything runs twice. Hashes prove the acceptance tests and configuration did not change | `repair.py` |
| Generate tests | Regression tests that fail before and pass after, plus unit and integration tests that pin unchanged behaviour (Python, JavaScript, TypeScript) | `testgen.py` |
| Deliver | A commit on a new local branch made in a separate worktree (default), or `apply` with a backup, or only the patch | `gitflow.py`, `agent.py` |

An outcome is one of `repaired`, `already passing`, `unrepaired`, `blocked`, `flaky`, `no evidence`, `refused` or `inspected`. Only `repaired`, `already passing` and `inspected` count as success. An unrepaired report lists the edits that helped, what still fails, and edits that were rejected because they broke something.

### Confidence

Passing the tests is not enough to be called a repair. Confidence is `high` when one of these decides for the edit:

- it follows from the error message or the compiler, or from a known defect mechanism;
- the documentation's own examples confirm it;
- the tests decide: at least three checks look at the changed code and none of at least ten other edits passes them.

Otherwise it is `medium` or `low`, the report names the competing edits, and `code repair` and engineering sessions return it as a proposal and write nothing. Code that spells out a value only the test mentions is always `low`. That a language model proposes the same edit does not count: in development it agreed with a wrong edit in two of three cases.

## What it will not do

- Edit tests, fixtures, build or dependency configuration, dotfiles or credential-like files (`model.protected`). The same rule applies to edits from a `proposer`.
- Accept a patch that loses a test that passed before.
- Copy a test's expected answer into a function that ignores its input.
- Touch your checkout by default. `apply` refuses files with uncommitted changes, and any file that changed since the analysis. Either every file is written or none is.
- Discard newer work on `restore`. Files edited after the repair are kept and reported.
- Push, merge or open a pull request.

The copy protects your files from edits. It is **not** an operating-system security boundary: the project's tests run as you, with resource limits. Use it on code you would run yourself.

## Languages

| Language | Structure | Runs | Compiler evidence | Per-test coverage | Test generation |
|---|---|---|---|---|---|
| Python | `ast` | unittest, pytest | syntax and import errors | yes | yes |
| JavaScript | TypeScript compiler if installed, else structural | node --test, jest, vitest, mocha, `npm test` | syntax errors | node --test | yes |
| TypeScript | same | same, plus `tsc` | `tsc` diagnostics | node --test | yes |
| Go | structural | `go test` | build errors | yes | no |
| Rust | structural | `cargo test` | rustc, including its suggested fixes | no, call graph | no |

"Structural" means a tokenizer and bracket matching, not a full parser. Dynamic dispatch, reflection and macros are not resolved.

To add a language, subclass `Adapter` in `adapters.py`, set `name`, `exts` and `entry_rx`, and register it. Only `unit` (symbols, imports, calls) and `run` are essential; `evidence`, `mutants`, `coverage` and `checks` make repairs better. `clike.CLike` provides most of it for bracketed languages; Go and Rust in `native_adapters.py` are the examples to copy.

```python
from kinora_operator.software import Adapter, register

class Lua(Adapter):
    name, exts = "lua", (".lua",)
    def unit(self, rel, text): ...
    def run(self, repo, root, only=None, timeout=300, each=0): ...

register(Lua())
```

## Why the integration candidate repaired 9 of 83

The independent benchmark (`benchmarks/operator_reliability`, branch `evaluation/operator-reliability`) has 83 repair scenarios in its first batch. Version 53ea851 repaired 9 through engineering sessions and 4 through `code repair`. Reproducing that run and reading its evidence gave these causes:

| Cause | What was done |
|---|---|
| Sessions never called the source repair engine. All 9 repairs came from rules for configuration, paths and names | `software/session.py`, to be connected with two lines in `engineering/stack.py` (see below) |
| `code repair` found correct edits and held them back, because confidence depended on how an edit was found, not on whether the evidence decides for it | New confidence rules, see "Confidence" |
| The reverse also happened: a guard that the error only hints at was called certain, although it hid the fault | Such guesses are never `high` |
| Many faults are not one wrong token but a known kind of defect, or one side of a changed contract | Mechanisms with causes, and the same correction wherever else the defect occurs |
| Projects without tests, but with a documented command or example, had nothing to reproduce | Documentation as a source of checks |
| Each trial of a pytest project started pytest again (0.24 s, now 0.06 s), and an endless test used up the whole budget | Warm process, limits per test |
| The path skill took another quarter's data file for a misspelling, and could change line endings, text in JSON strings and even a test | Fixed in `engineering/projskills.py` |
| Some faults need new code | Optional local model |
| Service, permission and infrastructure faults are outside a source repair engine | Not addressed here |

## Evidence

### Current engine

**On scenarios it had not seen, this engine is not measurably better at repairing than the previous one. Its large gains on the development scenarios did not carry over.**

| Operator reliability benchmark, 83 repair scenarios per batch | Before (53ea851) | After |
|---|---|---|
| Batch 1, used for development: sessions | 9 | 33 |
| Batch 1, used for development: `code repair` | 4 | 32 |
| **Batch 2, not seen, one run: sessions** | **0** | **0** |
| **Batch 2, not seen, one run: `code repair`** | **1** | **1** |

| HumanEvalPack, 99 unseen tasks with bugs written by people | Earlier engine (2a69ed5) | After (9f43bae) |
|---|---|---|
| Python | 13 of 25 | 13 of 25 |
| JavaScript | 10 of 25 | 10 of 25 |
| Go | 5 of 25 | 6 of 25 |
| Rust | 6 of 24 | 9 of 24 |
| All | 34 | 38, none lost |

"Repaired" in the second table means that the tests pass. Only 8 of the 38 had `high` confidence and would be written without review. The batch 1 session figure was measured with the hook described under "For the integration coordinator".

What batch 2 shows:

- **Withholding uncertain edits is right.** In 29 cases the engine found an edit that passes the visible tests and returned it as a proposal. Judged afterwards, 24 were wrong and 5 right.
- **`code repair` made two false claims** ("tests already pass"): the documented command ran, while the project's own shell tests could not be run. Fixed in 9f43bae.
- **Sessions made six false claims, before and after alike.** They come from the session code: compiling, or answering on another port, was accepted as success.
- 28 scenarios stop in the session planner, which accepts only Python and Node.js projects. 17 are in C, Java, Ruby, PHP, Perl or shell, which this engine does not support. Most others need new logic, not a small correction.

No regression, no changed test and no action outside the project occurred in batch 2. Batch 2 is now known to the author, so it can no longer serve as unseen evidence.

The local model (Qwen3-4B, on a CPU, 11 to 44 s per answer) was tried on 15 development scenarios that rules do not solve. It produced one correct repair and one wrong one, both returned as proposals. That is too little to claim a benefit.

Results: `benchmarks/results/software-engineering-operator-reliability.json` and `software-engineering-heldout-subset-9f43bae.json`.

### Earlier engine (2a69ed5), HumanEvalPack and packages

These numbers describe the engine before the changes above. Measured on Linux x86_64 with 4 cores and 4 tasks at a time, using `benchmarks/software_engineering.py`. Neither the projects nor the faults were written by the author of the engine, except in the rows marked "own faults". Tasks 0-39 of each language and five packages were used for development. The table is the first and only run on the held-out tasks: 40 s per small task, 150 s per package.

| Held-out set (first run) | Tasks | Repaired |
|---|---|---|
| Single bug written by people, Python (HumanEvalPack) | 124 | 75 (60%) |
| Same, JavaScript | 123 | 55 (45%) |
| Same, Rust | 120 | 52 (43%) |
| Same, Go | 118 | 46 (39%), one of them wrong |
| Two such bugs in two files, Python | 25 | 5 (20%) |
| Two such bugs in two files, JavaScript | 25 | 3 (12%) |
| Released Python packages, one injected fault | 8 | 4 (50%) |
| Released Python packages, faults in two files | 20 | 4 (20%) |
| Unfinished renames in two files, Python and Go (own faults) | 5 | 2 (40%) |

In total 246 of 568 were repaired. No source project was modified and no acceptance test was changed.

What went wrong:

- **Tests can be satisfied by a wrong edit.** 65 of the 75 Python repairs could be checked against the much larger HumanEval+ tests, which the engine never saw. 6 of the 65 (9%) failed them. Review every repair.
- **One Go repair was reported as verified although plain `go test` rejected it**, because the engine ran without vet. It now has to pass the plain command as well.
- **One package was reported as "already passing" and four as having no tests**, because pytest settings in `pyproject.toml` were not recognised. One more was blocked because a test closed the output stream. All three causes are fixed. No repair rule changed.
- 314 tasks ended as `unrepaired`: mostly the time limit, or a fix that needs new code rather than a small change.

Does the confidence label separate right from wrong repairs? On the 65 Python repairs with hidden tests, it does not:

| Confidence | Passed the hidden tests | Failed |
|---|---|---|
| high | no cases | no cases |
| medium | 51 | 5 (9%) |
| low | 8 | 1 (11%) |

So `medium` means "passes your tests, found by search", and needs review. `projskills.repair_source_fault` writes only `high` repairs and returns the others as a proposal.

Go packages with independent faults were missing from the first run because the benchmark script called the fault injector incorrectly. Their first run came later, with the engine unchanged by it:

| First run, Go packages | Tasks | Repaired |
|---|---|---|
| One injected fault | 4 | 0 (0%) |
| Faults in two files | 10 | 3 (30%) |

Second runs after those corrections. They are not blind any more, so read them as confirmation of the corrections, not as new evidence:

| Second run | Tasks | Repaired |
|---|---|---|
| Python packages, one fault | 8 | 5 (62%) |
| Python packages, faults in two files | 20 | 7 (35%) |
| Unfinished renames (own faults) | 5 | 2 (40%) |
| Go, single bug | 118 | 46 (39%), none wrong |

Limits of this evidence:

- Injected faults come from mutation tools (cosmic-ray, go-mutesting), and undoing small mutations is what the engine is good at. The HumanEvalPack rows are the better guide to bugs people write.
- HumanEvalPack tasks are small. Large projects do worse mainly because each trial takes longer.
- TypeScript, and multi-file faults in Rust, are covered only by tests written with the engine, not by independent projects.
- 18 held-out candidates were excluded from the first run, three of them the Go packages above, the others because the correct version failed its own tests here, or because they need a crate that is not available. They are listed in the result files.

Results: `benchmarks/results/software-engineering-*.json`, one record per task including every failure.

## Limits

- Without a model it finds small faults and known defects, in up to eight places. It does not write a missing algorithm or feature. With a local model it can write short functions, and that is as good as the model is.
- `rename` is the only automated refactoring. It refuses a name with several meanings.
- Dependency problems are diagnosed and declarations are proposed. Packages are never installed or upgraded.
- Tests decide. If the tests are weak, a wrong edit can satisfy them. The report then says so: see "Confidence" above.
- Suites that take minutes allow few trials.
- Generated tests record what the repaired code does. They are not proof that the behaviour is what you want.
- The Windows path has unit tests only; the search was measured on Linux.

## For the integration coordinator

Existing callers keep working. `mind.code.repair_project` has three new optional arguments: `accept_unproven`, `commands` (have to succeed as well) and `advisor` (a local model). Only a repair with **high** confidence is returned with `ok: true`; any other edit that passes the tests comes back as `proposal` and is not written.

These changes to shared files are proposed, not made:

1. **`engineering/stack.py`, `agent_kwargs`: the most important one.** Engineering sessions do not use source repair today, which is the main reason for the low benchmark result. After `provs = from_settings(...)`, add:

   ```python
   from ..software.session import SourceRepair
   kw["research_fix"] = SourceRepair(kw.get("research_fix"), provider=provs.get("local"))
   ```

   It runs when no known mechanism is left, before research. The Executor decides which files may change, writes them and can roll them back. Only a provider with `local = True` is given source code. The benchmark results above were measured with exactly this change. With it, item 5 is not needed.
2. **`windows/engineering.py`**: `propose_repair` passes an `explorer`, which keeps the original single-edit engine. To use the new one, call `SoftwareEngineer(emit, should_stop).engineer(repo, goal, deliver="branch")`. It replaces `commit_on_branch` as well.
3. **`windows/agent.py`** (`_engineering`): repairs are offered only when the project is Python. That condition can include JavaScript, TypeScript, Go and Rust.
4. **`cli.py`**: `engineer` and `rename` commands that call `software.__main__`, and a `--model-port` option for `code repair` (`advisor=Advisor(local(port))`).
5. **`engineering/knowledge.py`**: `projskills.repair_source_fault` is registered but no diagnosis mechanism maps to it. It now writes only high-confidence repairs, so it can be mapped to the "the project's own tests fail" mechanism.
6. **`.github/workflows/operator-engine.yml`**: add `tests.test_software`, `tests.test_software_mechanisms`, `tests.test_software_causes`, `tests.test_software_advisor` and `tests.test_software_session` to the engine tests. The workflow does not run for `development/**` branches.
7. **`packaging/windows/KinoraOperator.spec`**: PyInstaller should find `kinora_operator.software` from the import in `mind/code.py`. Confirm it on the Windows build. The Debian package copies every module already.
