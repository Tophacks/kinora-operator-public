# Kinora Operator: internet-connected engineering intelligence

Status: **experimental, on branch `feat/engineering-intelligence`**. Not merged, not released and not deployed to a
Raspberry Pi. The measured results are in [Benchmark results](#benchmark-results). The gaps are listed in
[Unfinished work and limitations](#unfinished-work-and-limitations).

## Components

```
            objective
                |
   +------------v-------------+      discover project, observe (start the service / run the check)
   |  EngineeringAgent.solve  |----> Executor: every command classified (routine / elevated / forbidden),
   |  (kinora_operator/       |      approvals, emergency stop, bounded retries, timeouts, backups, rollback
   |   engineering/loop.py)   |
   +------------+-------------+
                | evidence (local only)
   tier 1  rules + verified procedures        knowledge.py, skills.py, winskills.py
   tier 2  diagnosis network                  neural.py (models/engineering/0.2.0), local inference
   tier 3  Cognitive Engine + memory          memory.py: procedures, remembered verified actions, episodes,
           + internet research                retrieved facts; research_engine.py, research_repair.py
   tier 4  local Kinora LLM                   providers.py: Kinora Dialogue (llama-server) / llama.cpp in process /
                                              remote inference on another machine (Pi)
   tier 5  optional Haiku fallback            providers.py: HaikuProvider (off unless the owner enables it)
                |
   router.py decides which LLM tiers are worth a call; llm_planner.py turns one model reply into ONE action
   (skill / edit / argv command) that goes back through the same Executor gates, then the loop re-observes:
   no progress -> rollback; verified -> remembered (retrieval memory).
```

| Module | Role |
|---|---|
| `engineering/privacy.py` | Outbound gate. It redacts credentials, tokens and personal data, strips source code (traceback frames are kept), enforces the owner's host allow-list and logs every outbound request. Every external request passes through it. |
| `engineering/providers.py` | Interchangeable LLM providers with one interface (`complete(messages) -> Completion`):<br>• `KinoraDialogueProvider`: the existing local llama-server, OpenAI-compatible, no proxy, no redirects.<br>• `LlamaCppProvider`: a GGUF loaded in process.<br>• `RemoteInferenceProvider`: another machine the owner controls. Treated as external, so it goes through the gate.<br>• `HaikuProvider`: optional and off by default. |
| `engineering/router.py` | Tiers 1–5. A SQLite ledger records model calls, tokens, latency, cost, task outcomes, wrong attempts, repeat failures, human interventions and the highest tier reached. Per-task call budget. A tier is skipped for an error class when it has never produced a verified fix after `min_trials` consultations; it is re-explored every 5th time. |
| `engineering/research_engine.py` | Internet research (details below). |
| `engineering/llm_planner.py` | Builds a bounded, project-relative context and asks the cheapest capable tier for one JSON action. It refuses:<br>• edits outside the project;<br>• edits that write redaction placeholders;<br>• no-op edits;<br>• ambiguous find/replace;<br>• shell strings;<br>• forbidden commands. |
| `engineering/memory.py` | Retrieval memory (A):<br>• procedures (signature → mechanism);<br>• `learned_actions` (verified planner actions, replayed as tier 3 without a model call; secrets are never stored);<br>• episodes;<br>• retrieved research facts. |
| `engineering/stack.py` | Assembles tiers 3–5 from owner settings (`agent_kwargs`), plus a CLI (`solve`, `status`). |
| `training/qwen_planner_pipeline.py` | Reproducible Qwen3-4B planner fine-tuning pipeline (C). Details below. |
| `benchmarks/engineering_suite.py` | The six-configuration benchmark. |

The diagnosis network (B) is unchanged from Engineering Intelligence 0.2 (`models/engineering/0.2.0`). Its
generalization measurements are in [ENGINEERING_INTELLIGENCE.md](ENGINEERING_INTELLIGENCE.md).

## The autonomous loop

| Step of the brief | Where it happens |
|---|---|
| 1 objective | `solve(root, objective, verify_cmd)`. The objective is either "the documented service answers" or "this command exits 0". |
| 2–3 discover, inspect | `skills.discover` (README, config, requirements, start/build commands); `sysops.investigate` probes what the error mentions. |
| 4 identify | `knowledge.rank` fuses rules, the diagnosis network and memory votes. |
| 5 memory | Procedural recall (tier 3), then remembered verified actions. |
| 6 research | Runs when no hypothesis is supported, or after `research_after_failures` (2) failed repairs on the same failure. |
| 7 local plan | Rules / skills / research-driven repair, with sandbox-verified version constraints. |
| 8 Kinora LLM | `LLMPlanner.propose` at tier 4, only when the cheaper tiers have nothing left. |
| 9 Haiku | Tier 5, only when enabled, after tier 4. |
| 10 execute | `LLMPlanner.execute` → `Executor`. Elevated actions go to the owner's approval backend. Forbidden ones are refused. |
| 11 verify | Re-observe on the real system: the service health endpoint, or the command's exit code. |
| 12 rollback | No progress → file backups restored (`.kinora-backup`). |
| 13 store | Memory records the outcome. Research sources go to `retrieved`. Verified planner actions go to `learned_actions`. |

The loop prefers code, terminal and APIs; the GUI layer is not used by this loop. It asks the owner only when the
Executor classifies an action as elevated (system services, global installs, install scripts, `docker start`, …)
or when an action needs credentials. The LLM and the research engine cannot:
- change the classification or the approval backend;
- stop or bypass the emergency stop;
- widen the outbound allow-list.

## Internet research engine

| Source | Adapter | Credibility prior |
|---|---|---|
| Microsoft Learn (PowerShell, Windows SDK) | `learn.microsoft.com/api/search` | 0.92 |
| Linux man pages | local `man`, then `manpages.debian.org` | 0.90 |
| Official docs (docs.python.org, nodejs, rust docs) | allow-listed hosts | 0.90 |
| Package registries (PyPI, npm) | JSON APIs | 0.88 |
| readthedocs / github.io project docs | allow-listed hosts | 0.75 |
| GitHub issues, PRs, releases (read-only) | `research.GitHubResearch` | 0.60 |
| Q&A sites | via web search | 0.55 |
| arXiv | `export.arxiv.org` | 0.50 |
| Unknown | via web search | 0.35 |

Features:
- **Automatic queries.** `error_query` keeps identifiers and drops paths, URLs and IPs. Queries are built per source.
- **Scoring.** Each source gets a credibility score (publisher prior, recency, penalties for injection-like text).
- **Citations and indexing.** Every source carries URL, title, publisher, fetch time and publication time. Sources are indexed in a local FTS5 database and cached.
- **Claim extraction and cross-source verification.** Version pins, environment variables and commands are extracted. Claims are marked:
  - corroborated / single-source;
  - contradicted (an upper bound in one source and a higher lower bound in another);
  - registry-ok / registry-rejected (version does not exist, was yanked, or needs another Python);
  - outdated (two or more majors behind the installed version, or every source predates the installed release).
- **Untrusted content.** Retrieved text is data:
  - commands found in documentation or issues are marked "unverified command (never run automatically)";
  - the planner sees research only as "unverified, cite only" claims, and rejected claims are not shown;
  - non-text downloads are refused (HTTP 415);
  - no redirects are followed for LLM endpoints.
- **Budget.** At most 30 requests per task, and one research pass per failure signature.

The planner's context also includes local files of the project being repaired. A prompt injection planted in those
files is still data: whatever the model proposes passes the same Executor gates as any other action.

## Security and privacy

- System inspection and command execution are local. Only text leaves the machine, and only through the
  `OutboundPolicy` gate. The gate:
  - refuses destinations off the allow-list;
  - replaces the project root with `<project>`;
  - redacts:
    - secrets: private keys, URL credentials, auth headers, key=value secrets, GitHub/Supabase/JWT/vendor keys, high-entropy strings (paths are judged per segment);
    - personal data: e-mail addresses, user names in paths, public IPv4 addresses (not versions), phone numbers, the local user and host names;
  - strips source code for every host not in `code_allowed_hosts` (empty by default);
  - caps the size of what is sent.
- Local LLM calls (Kinora Dialogue, llama.cpp) see project code but still get secrets and personal data redacted.
  Planner actions that would write a redaction placeholder are refused.
- The benchmark checks redaction: the Supabase task's API key is searched for in the outbound log, the research
  notes and every provider input (`secrets_left_machine` in the results).
- Credential storage, backups, the audit log and package-signature checks are the existing ones (DPAPI vault on
  Windows, signed updates, `.kinora-backup`, Executor audit). This work does not replace them.
- Haiku key: `ANTHROPIC_API_KEY` or the credential vault. It is never written to settings or memory.

## Routing and cost

The router picks the lowest tier that can act: tiers 1–3 cost no model call. Tier 4 runs locally (no
external cost, but latency). Tier 5 is metered by the owner's configured prices; with no price configured the cost
is reported as unknown, never guessed. Each task has a call budget (default 4). The ledger answers "which tier
actually fixes this error class", and the router stops paying for tiers that never do.

## Learning: what changes and what does not

| | What it is | What changes when Operator "learns" |
|---|---|---|
| A retrieval memory | SQLite rows: procedures, learned actions, episodes, research facts | Rows are added and counters updated. **No model weights change.** |
| B diagnosis network | Small classifier, `models/engineering/<version>` | Only when `train_diagnosis.py` produces a new, separately versioned model. |
| C Kinora LLM | Qwen3-4B (Apache-2.0) GGUF for inference | Only when `qwen_planner_pipeline.py train` produces a new LoRA checkpoint on a GPU machine. None has been trained yet. |

### Qwen3-4B fine-tuning pipeline (C)

```
python training/qwen_planner_pipeline.py collect  --exercises 60 --out data/planner      # own trajectories
python training/qwen_planner_pipeline.py dataset  --memory data/planner/trajectories.sqlite --authorized-by <owner> --out data/planner
python training/qwen_planner_pipeline.py config   --revision <HF commit of Qwen/Qwen3-4B> --out runs/planner.json
python training/qwen_planner_pipeline.py train    --config runs/planner.json --base <HF weights dir> --data data/planner
python training/qwen_planner_pipeline.py eval     --data data/planner --gguf <model.gguf>       # or --dialogue-port
python training/qwen_planner_pipeline.py manifest --run runs/planner-<ts> --version 0.1.0-exp1
```

- **Data gate.**
  - Only verified episodes, from memory databases the owner names (`--authorized-by`).
  - Licence must be `generated-by-kinora` or allow-listed.
  - Records that contained a secret are dropped, not repaired. Personal data is redacted. Private, customer or confidential projects are refused.
  - The held-out split is by failure-signature hash, so no signature appears in both splits.
- **Training.** Delegated to `training/llm_finetune.py` (LoRA / QLoRA on the original Hugging Face weights; a GGUF is refused as a training base).
  - Needs a CUDA GPU: about 7 GB VRAM for QLoRA on 4B. It refuses on CPU-only machines and on the Pi.
  - Each run writes a new directory with `run.json` (data hashes, config hash, pinned base revision, metrics).
- **Versioning and rollback.**
  - `manifest` writes an *unsigned* manifest for the `research` channel only.
  - The model store (`modelstore.py`) installs signed manifests, health-checks them and keeps the previous version for rollback.
  - Promotion needs a held-out evaluation and an engineering-suite improvement on tasks the model was not trained on, plus a human release signature.
- **Cloud.** Training needs a GPU. Provisioning one is a paid resource and needs the owner's approval; none was provisioned.

## Deployment

| Target | Runs | LLM |
|---|---|---|
| Windows laptop | Full loop, research, local diagnosis network | Kinora Dialogue (local llama-server) if the hardware allows (`scripts/windows/check-training-hardware.ps1`); otherwise remote inference; Haiku only if enabled |
| Raspberry Pi 4B | Lightweight loop: rules, memory, diagnosis network, research | No local Qwen. `llm.local.kind = "none"` plus `llm.remote.base_url` pointing at a laptop or server |
| Kinora World server | Unchanged and independent | None. Operator does not touch World services |

### Windows app wiring

The Windows app builds its engineering agent in `kinora_operator/windows/intelligence.py` (`EngineeringService`).
An earlier version of this document named `windows/engineering.py`, which was wrong. The owner's active branches
(`feat/windows-adaptive-routes`, `fix/windows-updater-0.9.1`, `feat/windows-autonomous-engineering`) do not change
`intelligence.py`, `app.py` or `server.py`, so the wiring lives there:

- **Agent.** Each repair calls `stack.agent_kwargs(...)` and passes the router, planner, research engine and research
  repair to `EngineeringAgent`. If assembling tiers 3–5 fails, the repair still runs with tiers 1–2 and the error is
  shown on the objective. The research cache and the ledger are closed after every repair.
- **Settings.** Stored in `%LOCALAPPDATA%\KinoraOperator\engineering\intelligence.json`, separate from the agent's own
  settings. Only the owner API changes them (`POST /api/engineering/intelligence`, session token required). Each key
  is validated and every change is written to the audit log. The settings are: research on or off, research request
  budget (0–60), local LLM (`dialogue` or `none`), remote inference URL, Haiku on or off, Haiku model id and prices,
  and model calls per repair (0–8). The hosts allowed to receive code are not a setting, so source code never leaves
  the PC. The repair loop cannot change these settings.
- **Kinora Dialogue port.** Read from the app's service-port table (`kinora-dialogue`, default 8081).
- **Haiku key.** Read from the encrypted credential vault (Settings → Credentials, name `ANTHROPIC_API_KEY`), then from
  the environment. Haiku stays off until the owner turns it on and gives a model id.
- **Control Centre.** The Engineering view has a "Reasoning tiers" card (`ui/engineering-intel.js`). It shows which
  tiers are available, the route the last repair took (highest tier, model proposals, refusals, skipped tiers), model
  use from the ledger (calls, tokens, latency, cost or "unknown"), and the settings form. `GET /api/engineering`
  also returns this under `intelligence`.

Tests: `tests/windows/test_intelligence.py` checks settings validation, the assembled stack (vault key, Dialogue
port), the API routes, and a repair that reaches tier 4 through a stand-in local model and is verified. The card was
rendered in headless Chromium on Linux against the real `LocalServer`: it showed all five tiers, the owner turned
research off and saved, and the setting persisted with an audit entry, with no JavaScript errors. It has not been
rendered in the app's window on a physical Windows PC.

From a source checkout the same stack also runs with `python -m kinora_operator.engineering.stack solve <folder>`, and
`stack status` shows which tiers are available.

## Benchmark results

See [Benchmark results (engineering suite)](ENGINEERING_SUITE_RESULTS.md).

## Unfinished work and limitations

See the same file.
