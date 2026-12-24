# Kinora Operator 0.6: the mind

0.6 adds a local, model-free cognitive layer, `kinora_operator/mind/`, to the 0.5 engine. It also adds multi-machine management (`fleet.py`) and exploration of unfamiliar graphical applications (`desktop/explore.py`).

Nothing in 0.6 calls a network service or a language model. Every probability it shows is an authored heuristic until the calibrator has enough verified outcomes, and the report says which kind it is.

The 0.5 trust boundaries are unchanged:

- The unprivileged agent decides.
- The root helper checks every request against its verb catalogue, the capabilities, the approvals and the emergency stop.
- No part of 0.6 can call an administrator verb, change permissions, or switch the emergency stop off.

## Modules

| Module | What it does | Bounds |
|---|---|---|
| `mind/redact.py` | Recognises secrets: tokens, keys, key=value pairs, and passwords in prose. | Used for every memory write and for the audit log. An instruction that contains a secret is refused. |
| `mind/memory.py` | Cognitive memory in SQLite: semantic facts with provenance, confidence and contradiction tracking; episodes with actions and outcomes, retrieved by TF-IDF similarity; lessons; and forgetting with a half-life, except for pinned items. | Text is scrubbed before storage. Credentials and screenshots are never stored. |
| `mind/kb_seed.py`, `mind/knowledge.py` | A seed knowledge base of components, packages and ports, and about 45 failure mechanisms. Each mechanism has symptom patterns, observation triggers, causal parents, read-only probes and remedies. Admin-supplied JSON extends it. `DocIndex` indexes man pages, `/usr/share/doc` and authorised project directories for retrieval. | Retrieved text is evidence, never an instruction. |
| `mind/reasoning.py` | `Investigator` builds hypotheses from four sources: knowledge (symptoms and triggers), causal parents, structure (dependencies) and experience (similar past episodes). It picks read-only probes by expected information gain per unit cost, and does not act until the leading hypothesis has been checked by a probe of its own. It also does counterfactual comparison of remedies, Pareto/Tchebycheff choice, necessity, and calibration with reliability bins. | Probes are read-only. A generic "unknown" hypothesis is always present, and when it leads, the decision is to escalate. |
| `mind/skills.py` | Versioned skill registry (semver, content hash, history). Built-in skills. Learning from traces: LCS alignment, parameterisation, co-varying values, templates. Composition by goal regression. Validation in an isolated helper (the real validators, with recorded commands). `SkillRunner`. | Only *validated* skills run. A learned skill can never contain an administrator verb; this is checked when learning and again on registration. Retries are capped at 2 and waits at 120 s. Risk is the maximum over all steps and undo steps. A use record that turns bad demotes the skill to "suspect". |
| `mind/comprehend.py` | Turns plain-language objectives into steps. It segments the instruction, classifies intent (patterns plus naive Bayes), extracts entities and constraints ("don't touch the database", "without downtime"), sets acceptance criteria, and asks clarifying questions. | A clause matching a protected operation (formatting, OS reinstall, disabling safeguards, changing architecture) is refused, whatever else it resembles. Destructive and system-wide steps need explicit authorisation in the answer. |
| `mind/code.py` | Software repair in a sandbox: a copy of the project, run with resource limits (CPU, 1 GB address space, file size). It covers syntax repair, name/attribute/import repair, Ochiai fault localisation from per-test coverage, and AST mutants. An edit is accepted only if the tests improve and no previously passing test fails. It applies edits with a backup and can restore them. It also generates configs (systemd, nginx, Dockerfile, compose) and parses build logs. | Never edits outside the project. Never accepts a regression. Reports honestly when it finds no repair. |
| `mind/runtime.py` | `Mind`: what the running agent uses (see below). | Stores are opened only when first needed. |
| `objectives/general.py` | The `general` objective kind: a plain-language instruction runs as an ordinary objective. | Every step goes through `GuardedBroker`, which applies the instruction's own constraints before the helper applies its rules. |
| `fleet.py` | Multi-machine management over SSH: health, services, best-fit placement, rolling deploy with automatic rollback, rescheduling, emergency stop of every member, and offloading code repair to a workstation. | Every member's host key is pinned (no TOFU). The member key is forced to `fleet-serve` (`restrict,command=`), which allows only a short verb allow-list and never an admin verb. Each member's own helper still decides. |
| `desktop/explore.py` | Explores an unfamiliar GUI: a state graph of screens (Jaccard signatures), breadth-first exploration within budgets, and backtracking by Escape, a safe dismiss, or replay. It then turns the shortest path to a goal phrase into a normal workflow. | Never types. Never clicks labels that suggest an irreversible or outward effect. Never acts outside the target application. Respects the emergency stop. |

## How the running agent uses it

```
0.5 loop (unchanged)            fault model -> decision
  | verdict "escalate", or novel signature with confidence < 0.6
  v
Mind.investigate                journal tail (scrubbed) + observations -> hypotheses -> read-only probes
  | at most once per failure signature per hour
  v
Mind.bounded_action             acts only if ALL hold:
                                  - leading hypothesis p >= 0.85 and confirmed by one of its own probes
                                  - the remedy addresses that hypothesis
                                  - it is a validated skill of risk read/low (e.g. restart_service)
                                  - the 0.5 recovery budget (2/h, 5 min cooldown) allows it
                                otherwise the 0.5 escalation stands, now with the investigation attached
  v
helper (unchanged)              validates and runs each step, or refuses
  v
verification (0.5)              outcome -> episode closed, calibrator updated
```

The mind also learns from completed objectives. Each objective's helper calls are traced. When an objective succeeds, its trace is stored as an episode, and once two or more successful traces of the same kind exist, they are generalised into a draft skill named `learned.<kind>`. That draft is validated in isolation before it can be used, and learning is rate-limited to once every 6 hours per kind. Three kinds are never learned from: `general`, `maintain_availability` and `deploy_kinora_world`.

Status (`status.json`) gains a `mind` section with memory counts, validated and draft skills, calibration, and the last investigation.

## Command line (runs as the owner)

```bash
kinora-operator ask "deploy shop on port 8080, then keep it running" --dry-run
```

```bash
kinora-operator ask "deploy shop on port 8080, then keep it running"
```

```bash
kinora-operator ask "restart it" --answer s1.app=shop
```

```bash
kinora-operator code repair ~/projects/api
```

```bash
kinora-operator code repair ~/projects/api --apply
```

```bash
kinora-operator code restore ~/.local/state/kinora-operator/code-backups/<id>
```

```bash
kinora-operator explore "Gadget Manager" --goal "Proxy port" --id gadget-proxy --out gadget-proxy.json
```

```bash
kinora-operator fleet status
```

```bash
kinora-operator fleet deploy shop pi-a pi-b
```

```bash
kinora-operator fleet estop
```

- `ask` without `--dry-run` submits a `general` objective. With `--answer`, it answers a clarification question.
- `code repair` without `--apply` only validates in the sandbox. `--apply` writes the validated edits and backs up the originals.
- `explore` maps the application, writes the discovered workflow, and leaves the map on stdout.

The background agent runs as a sandboxed service user (`ProtectHome=yes`). It cannot read projects in home directories, so code repair there runs through `kinora-operator code` as the owner, using the same engine and the same validation. If a `general` objective asks the agent to repair such a path, it says so instead of failing silently.

## Resource use

- Opening every mind store in a fresh interpreter (KB, memory, registry, calibrator, investigator) takes 0.13 s and 23 MiB of RSS on x86_64.
- An idle agent opens none of them.
- A diagnosis takes a median of about 0.5 ms of CPU, plus the probes it runs.
- Code repair runs the project's tests in a child process, limited by rlimits, and inherits the agent unit's `MemoryMax=128M` when it runs inside the agent.
- Heavy work (large test suites) can go to a workstation fleet member that has opted in. This uses `Fleet.offload_code_repair`; there is no CLI command for it yet.

These are x86_64 measurements. Raspberry Pi figures have not been measured. See [PI_VALIDATION.md](PI_VALIDATION.md).

## What 0.6 does not claim

- **General programming intelligence.** Code repair handles the bug classes it was built for: syntax, names, imports, attributes, single-operator and single-constant mutations, and undeclared dependencies. It reports failure otherwise. No independent evaluation has been done.
- **Robust language understanding.** On held-out phrasings, intent accuracy was 40–49% (see `benchmarks/README.md`). None of the misread or protected requests became executable: each was refused or answered with a clarifying question. Still, 12–15% were read as the wrong executable intent, and the preview exists for that reason.
- **Calibrated confidence.** The calibrator is in place, but no field data has been collected.
- **Physical Raspberry Pi validation of 0.6.**
