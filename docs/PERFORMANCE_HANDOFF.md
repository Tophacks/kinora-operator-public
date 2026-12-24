# Performance: proposals to the owners of shared modules

The performance branch changes no shared runtime module. These are the changes it proposes, most useful first. Numbers
are in [PERFORMANCE.md](PERFORMANCE.md).

## 1. Updater: an interrupted update is never checked (`kinora_operator/updater.py`)

**Defect.** `_transaction` records `in_progress` in the status file, but only the Updates tab ever reads it. If the
computer loses power after the packages are installed and before the health check ends, the next `auto()` finds the new
version installed, reports that there is nothing to do and stops. The new version is never health-checked, its state is
never compared with the snapshot, a broken version is never rolled back, and the status says "in progress" for good.

**Reproduce.** `python3 -m benchmarks.performance.deploy`, scenario `killed`: 0 consistent endings.

**Proposal.** At the start of `auto()` and `apply()`, once the lock is held, look for a leftover `in_progress`. Holding
the lock proves that no other update is running. Then finish what was interrupted:

* new version installed: run `health()` and the fingerprint comparison; on problems `_rollback_to` the kept package and
  the `before-<version>` snapshot, and add the version to `bad_versions`
* old version installed: clear the marker and record "interrupted before installing"
* packages half installed: run `dpkg --configure -a` first

The transaction must store `old`, the snapshot's path and the fingerprint in the status for this; today they exist only
in memory. The `killed` scenario then becomes the regression test.

## 2. Linux package: compile bytecode when installing (`packaging/build-engine-deb.sh`)

The package holds only `.py` files, and the service account may not write next to them. So every start compiles every
module again, under `CPUQuota=20%`. In `postinst`, before the services are restarted:

```bash
python3 -m compileall -q /usr/lib/kinora-operator || true
```

In `prerm`, for `remove` and `upgrade`, delete the `__pycache__` folders below `/usr/lib/kinora-operator`, because
dpkg does not know them. This costs about 3 MB of disk and well under a second at installation on the test computer.

## 3. Knowledge base: evaluate each expression once (`kinora_operator/engineering/knowledge.py`)

`kb_scores` computes `m.score(text)` for all mechanisms, then computes all of them again to test whether they are zero.
Keep the first results in a list and use it for both. `kinora_operator/performance/decide.py` does this and also spares
`supported` its repetition; the tests show the same ranking and choice for every recorded case.

## 4. Use the adapters (`kinora_operator/engineering/stack.py` and the callers that build `EngineeringAgent`)

All are constructor arguments, so each can be adopted, or dropped, on its own:

| Today | Adapter | Note |
|---|---|---|
| `EngineeringMemory(path)` | `IndexedMemory(path, ProcedureStore(path + ".procedures"))` | same database file |
| `DiagnosisNet.load(p)` | `FastDiagnosisNet.load(p, cache_dir=home)` | cache is keyed by the model's SHA-256 |
| `LLMPlanner(router)` | `EfficientPlanner(router, procedures=memory.procedures)` | pass `max_planner_attempts=4`, so a procedure does not use up a model attempt |
| `LlamaCppProvider(gguf)` | `TunedLlamaProvider(gguf)` | half the memory, same answers |

Suggested: behind a setting, `settings["performance"]`, off until the owners have reviewed it.
PyInstaller finds only what is imported statically: add `kinora_operator.performance.*` to `hiddenimports` in
`packaging/windows/KinoraOperator.spec` if the import is made conditional.

## 5. Repair loop (`kinora_operator/engineering/loop.py`)

When `discover` finds no start command, the loop still asks the model up to three times, although no answer could be
verified. `EfficientPlanner` refuses those questions; the loop could stop earlier and tell the owner what is missing.

## 6. Commands that never end (`kinora_operator/engineering/llm_planner.py`)

A model that proposes the service's own start command as a "repair" blocks the task for the whole command timeout
(five minutes were observed). `EfficientPlanner.execute` refuses exactly that case. Other long-running commands would
still block; a shorter timeout for model-proposed commands is the owners' decision.

## 7. Sessions (`kinora_operator/autonomous/session.py`)

`_loop` runs `ready[0]` and waits. `performance.parallel.run_parallel` can run all of `ready` whose folders and declared
resources do not overlap. Before that, the owners must decide how the session's action limit, its log and its approvals
are shared between workers. The adapter already passes approvals on one at a time and stops on the emergency stop.

## 8. Forgetting a learned action must also forget its template (memory)

`ProcedureStore` derives templates from verified edits and keeps them in its own file. On the integration branch,
`EngineeringMemory.forget`, `invalidate` and `prune` do not reach it: after `forget("learned_actions", id)` the template
is still proposed (reproduced on `5d9a587`). `ProcedureStore.withdraw(signature, action)` removes it. The overrides in
`IndexedMemory` need to read `signature, action` of the row before deleting it and pass both on. Until then, do not
switch the procedure store on together with forgetting.

## 9. Imports at start-up (`kinora_operator/engineering/providers.py`, `research.py`, `web.py`)

`import urllib.request` alone takes about 21 ms on the test computer, a quarter of the time until the agent is ready,
and most runs never open a connection. Importing it inside the functions that make requests would save that.

## 10. Router: how soon it gives up (`kinora_operator/engineering/router.py`)

After four consultations without success the router stops asking about an *error class*, and the class is only the
exception's name. Four unsolved `ModuleNotFoundError` tasks silence the model for every other one, also for solvable
ones; `entrypoint_typo:7002` was lost this way. It saves tokens by not trying, and nothing tells the owner. Proposal: use
the failure signature instead of the exception name, and mention a skipped model in the task's result.
