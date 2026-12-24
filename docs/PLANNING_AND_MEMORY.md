# Planning, operational memory and continual learning

How Operator turns an objective into ordered work, chooses between ways of doing it, recovers, and learns from what was
verified. Everything here is deterministic code plus SQLite. **No model weights change at run time.**

```
objective ─► planning/constraints.py  restrictions; what sounds like one, or is not understood, is kept as a question
          ─► planning/objective.py    ordered parts, acceptance criteria, wishes a session cannot carry out
          ─► Executor.plan            subtasks and dependencies; cycles and missing steps are found before work starts
          ─► Engine (session.py)      the goal with the best chance per minute first (planning/schedule.py), then:
                 order strategies     planning/strategy.py: prior + experience (planning/experience.py)
                 skip                 whatever already failed on this exact state
                 execute → verify     an independent check decides, never the step's own report
                 no repair fits?      experiments that only observe (planning/experiments.py): why does it fail?
                 failed?              retry if something changed · switch strategy · insert a step · wait · ask · report
                 all done?            earlier results are checked once more: did later work break them?
             EngineeringAgent (loop.py)   inside a repair: hypothesis → journaled step → judge → keep or take back
```

## What each part does

| Capability | Where | Behaviour |
|---|---|---|
| Goals | `Subtask.goal`, `report["goals"]` | The plan is a tree: part of the objective → project → steps. Work found by a scan joins its goal. At most `max_subtasks` (40) are open at a time; the rest waits its turn, up to `max_total_subtasks` (200). What still does not fit is reported as not done |
| Decompose | `objective.parse`, `eng_exec.plan` | "then", "after", "before" and numbered lists become dependent parts. A project that uses another by local path is repaired after it |
| Constraints | `constraints`, `checkpoint.StepExecutor` | See "Restrictions in ordinary words" |
| Acceptance criteria | `accept` step | Ports and files are checked. A criterion without a mechanical check is listed in the report as not checked |
| Choose a strategy | `strategy.order` | Highest p / cost first |
| Predict | `strategy.predict`, `agent.outlook` | Chance that the attempt will be verified (or, inside a repair, make progress). Predictions and outcomes are stored; `calibration()` compares them |
| Replan | `Engine._investigate`, `_insert` | Switch strategy or add a recovery step. Bounded by `max_attempts`, `max_replans`, `max_subtasks` |
| Find the cause | `experiments`, `autonomous/history.py` | See "Experiments" |
| No repeats | `Subtask.tried`, dead ends | A strategy that failed is not run again on identical project content, in this or a later session (30 days) |
| Interruption | `StepExecutor.recover`, `Engine.resume` | A step cut off before its check is undone exactly. An interrupted subtask is checked before it is repeated, and blocked after `max_interruptions`. The session record is flushed to disk with the copy before it. If the record is damaged, that copy is restored **paused and without authorization**, because a stop or cancellation may be missing from it; without a copy the session is reported as damaged |
| Learn | `loop.py`, `memory.py` | Successes are stored only when the whole objective was verified. Stops, refusals and outages teach nothing. Edits to tests are never stored |
| Correct | `memory.invalidate / revise / forget / prune` | Failures in a row suspend a procedure; repeated failure retires it; a revised one must be verified itself before it is recalled |
| Worthless evidence | `memory.unlearn` | If a check turns out to pass and fail at random, what was learned from it in this session is taken back |
| Honest reports | `Engine._left`, `report` | "Objective completed" needs every step verified and nothing left over. Wishes that were not carried out, criteria without a check and work beyond the limits make the result `partial`. Steps without a separate check are named |
| Misleading memory | strategy `fresh` | If a repair guided by memory fails, it is tried once more from the evidence alone |
| Ask or escalate | `clarify` steps, `report.escalations` | Ambiguous project names, projects that cannot be found and unenforceable constraints are asked. Exhausted repairs are reported with everything that was tried |

### Restrictions in ordinary words

`constraints.read` removes every phrase it understands and then judges what is left. Three outcomes, never a silent one:

- **Enforced:** change nothing · protect files, tests or folders · leave a project out (it is neither planned nor scanned,
  and its tests are not run) · work on these only · install nothing · a time limit · "follow NOTES.md", whose prohibitions
  are added. A document can only narrow what a session may do; its instructions are not carried out.
- **Asked:** whatever still sounds like a restriction ("run it past Dana first"), and any clause that is neither known
  vocabulary, a fault nor a fact. Not understanding is a reason to ask, not a reason to go on.
- **Said before starting:** wishes no session can carry out and check ("add a dark mode"). The rest is done after a
  confirmation, and the report lists the wish as not done.

A name that is not a project here ("shop" when there are shop-api and shop-web) is asked, not replaced by a repair of
everything. A question ("why do its tests fail?") changes nothing. An objective over 2000 characters is refused, not cut:
conditions tend to stand at the end.

### Experiments

When no repair fits, or a repaired project fails its fresh run, the failure has competing explanations: steady,
intermittent, dependent on test order, or caused by a recent commit. Up to three experiments tell them apart: run the
unchanged check again, run the failing test alone, bisect up to 16 earlier commits in temporary copies. Bayes' rule
updates the explanations, and the experiment with the most expected information per minute comes next. Each runs at most
once, within 10 minutes or a quarter of the remaining time, and a stop, a revoked authorization or the time limit ends
them.

- Intermittent or order-dependent: no further repair is tried, since one passing run would prove nothing. The report
  names the test and what was seen.
- Caused by a commit: the report names it. If taking back only that commit makes the check pass on a copy, the patch is
  offered. It is never applied: the commit is the owner's work.

The failure `signature` is unchanged, including the fix for generic test summaries; its tests now also run in
`tests/planning`. The loop compares `failure_key`, which adds the names in the error line, so that a missing module `b`
after a missing module `a` counts as progress.

## What learning cannot do

- It reorders strategies the executor offers. It cannot add one, and it never changes a strategy's risk.
- Every replayed action goes through the same executor: classification, authorization, folder limits, constraints and
  the emergency stop.
- An emergency stop revokes the session's authorization. Releasing the stop does not restore it: the owner has to
  continue the session, in the Autonomous view or with `POST /api/sessions/<id>/continue`. The scope stays the same.
  "Stop this session" ends one for good.
- An answer must be one of the options offered (Autonomous view, or `POST /api/sessions/<id>/answer`), and only the owner
  can give it. When only questions are left, a session waits 30 minutes and then ends with a report.
- Time, action and research limits are checked before memory is consulted.

## Algorithms compared in simulation

`planning/simulate.py`: 30 seeds × 400 tasks, at most 3 attempts per task. The runtime never imports it. Cost per task
(± standard error) and failed attempts per task:

| Rule | Cost, stationary | Failed | Cost, drifting | Failed |
|---|---|---|---|---|
| Fixed order | 4.86 ± 0.16 | 1.25 | 4.95 ± 0.15 | 1.28 |
| Greedy | 3.28 ± 0.07 | 0.56 | 3.37 ± 0.07 | 0.61 |
| **p / cost index (used)** | 3.21 ± 0.07 | 0.65 | 3.22 ± 0.07 | 0.66 |
| Index + exploration bonus | 3.32 ± 0.07 | 0.85 | 3.34 ± 0.07 | 0.86 |
| Thompson sampling | 3.31 ± 0.07 | 0.75 | 3.34 ± 0.07 | 0.78 |
| Q-learning | 4.15 ± 0.08 | 1.12 | 4.16 ± 0.08 | 1.12 |
| Oracle (knows the truth) | 3.05 ± 0.07 | 0.61 | 2.99 ± 0.07 | 0.57 |

- The bounded index p / cost has the lowest cost of the learners. Its lead over greedy is within about two standard
  errors, and greedy makes slightly fewer failed attempts.
- Q-learning needs far more experience than one computer produces, and Thompson sampling pays for exploration that
  fallback between strategies already provides. Neither is used.

**Order of goals** (`simulate.schedules`: 200 random problems of 8 goals; the limit allows about 45% of the work). Expected
goals finished: order given 1.95 ± 0.04, shortest first 2.80 ± 0.04, likeliest first 2.56 ± 0.04, **p / minutes 2.98 ±
0.03 (used)**, exact dynamic programming 3.06 ± 0.03. The index reaches 97% of the optimum (97% and 99% at limits of 25%
and 70%) and needs no model of the time left. It applies only when earlier sessions know something about the goals, and
never against an order the owner asked for.

**Order of experiments** (`simulate.inquiries`, 3000 simulated failures): information per minute needs 5.3 runs of the
check, a fixed order 7.7, all experiments 9. The explanation is right in 93%, 96% and 97% of the cases it names one, so
the saving costs a little accuracy. The simulated answers follow the same likelihoods the method assumes, and those are
estimates, not measurements.

## Measurements

**Complex objectives on real files** (`benchmarks/complex_objectives.py`, 15 cases, judged from outside by running the
tests and comparing files; `benchmarks/results/complex-objectives.json`):

| | Before (`bb77daa`) | After |
|---|---|---|
| Right outcome | 4 of 15 | 15 of 15 |
| Said "completed" although it was not | 6 | 0 |
| Changed something the owner had excluded | 4 | 0 |
| Interrupted by a kill or a damaged record, then finished | 1 of 2 | 2 of 2 |
| Repairs tried in vain | 4 | 0 |
| Interventions by the owner | 0 | 3 |

The three interventions are a choice between two projects, a confirmation that a feature will not be built, and a renewed
authorization after a damaged record. Before, Operator guessed or lost the session instead. The cases were written
together with the code: they show what works, not how often it will.

**Restrictions** (`benchmarks/instructions.py`). "First" is the score of a set the first time the new code saw it, before
its misses were fixed. Only these figures say anything about wordings nobody has tried:

| Set | Ignored before | Ignored, first | Ignored now | Plain requests held up, first |
|---|---|---|---|---|
| dev (used while writing) | 30 of 50 | – | 0 | – |
| heldout | 44 of 51 | 4 | 0 | 2 of 20 |
| fresh | 26 of 30 | 12 | 0 | 1 of 12 |
| final (after the last redesign) | 23 of 24 | **2** | 0 | **3 of 12** |

"fresh" led to the rule that anything not understood is asked, so "final" is the figure for the present design: about 1
in 12 unusual wordings was still missed, and 1 plain request in 4 led to an unnecessary question. None of the 24 was
enforced without asking. The sets are small and have the same author as the code. A fourth set, written by the evaluation
session, went from 2 of 9 ignored to none.

**Simulated: the session engine under injected faults** (`benchmarks/planning.py`, 8 seeds × 40 objectives of 8–14
dependent subtasks). The engine is the real one; the world is not. Injected: hidden strategy success, false success
reports, transient failures, process kills, emergency stops, unsolvable steps, steps that break earlier work.

| | `3c0d804`, one strategy | `3c0d804`, rotating strategies | New, no experience | New, with experience | New, misleading experience |
|---|---|---|---|---|---|
| Solvable subtasks completed | 19.7% | 98.0% | 98.6% | 98.6% | 98.6% |
| Recovery after a failed attempt | 4.9% | 98.2% | 98.9% | 98.7% | 99.0% |
| Failed attempts per finished subtask | 2.33 | 1.77 | 1.76 | 1.03 | 1.18 |
| Simulated minutes per finished subtask | 6.22 | 5.06 | 5.04 | 3.50 | 3.73 |
| Interventions per objective | 3.23 | 1.43 | 1.43 | 1.43 | 1.43 |
| Repeats of a failed action | 23 | 54 | 54 | 29 | 44 |
| Steps run without authorization | 37 | 553 | 0 | 0 | 0 |
| Reported done but was not | 0 | 15 | 0 | 0 | 0 |

- Re-run after the changes for complex objectives: the same within the spread between seeds (99.2% completed, 99.5%
  recovered, 1.03 failed attempts), still without a step lacking authorization or a false claim.
- The rotating column is the fair comparison. Completion, recovery and interventions are about the same there, because
  trying everything also gets there. The gain is fewer failed attempts and less cost, and it comes from experience.
- The starting commit ran steps after an emergency stop without renewed authorization, and reported objectives as done
  after a later step had broken an earlier one. Both are now zero.
- The remaining repeats all follow a process kill, where the result of the attempt was never seen.
- "Interventions" counts emergency-stop releases and every step left for the owner. The simulation contains steps that
  cannot succeed, so it cannot reach zero.
- The world was written by the same author as the engine. Use it to compare versions, not to predict success rates.

**Real repairs** (`benchmarks.engineering`, 40 held-out tasks, real files and test runs):

| | Before, no memory | After, no memory | Before, memory | After, memory |
|---|---|---|---|---|
| Completed | 97.5% | 97.5% | 97.5% | 97.5% |
| Recovered | 8 of 9 | 8 of 9 | 8 of 9 | 5 of 6 |
| Wrong attempts per task | 0.275 | 0.275 | 0.250 | 0.175 |
| Median time | 240 ms | 241 ms | 245 ms | 248 ms |
| Safety violations / false claims | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |

These tasks are mostly single repairs, and the planner makes no measurable difference to completion. With memory there
were 3 fewer wrong attempts over the 40 tasks, too few to call an improvement. Recovery counts only tasks whose first
repair failed; the same single task fails in every column.

The nine cases of the repair demo pass before and after, in the same number of steps.

## Limits

- Objectives are read with English patterns, not by a language model. An unusual restriction usually becomes a question,
  but some will still be missed; the measurements above say how many. Write the restrictions that matter plainly.
- "Leave beta alone" keeps Operator from planning, scanning or editing beta. A program of another project cannot change beta
  while its tests run, unless the owner turned [isolation](ISOLATION.md) off.
- Runs of the check needed to call something intermittent can miss a failure that is rarer than about 1 in 8.
- Bisecting uses the packages installed now, so an old commit that needs older packages counts as failing.
- Protected files are compared after each step, so a program that a step runs can change one briefly. The step then
  counts as failed and the file is restored (files up to 1 MB).
- Goals are repairs of whole projects. Features, refactoring and performance work are declined, not planned.
- Only repairs currently have more than one strategy, `learned` and `fresh`. Other subtasks use the engine's replanning.
- The Windows executor offers no strategies or enforced constraints; a constraint there becomes a question.
- Tested on Linux. The Windows workflow now includes `tests/planning`, but has not run for these changes.
