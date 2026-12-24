# Kinora Operator 0.11.0: Autonomous Engineering System

Status: **preview** (`0.11.0-preview.1`), on the `integration/0.11.0` branch. It has not been merged to `main` and
has not been published as a release.

You state an objective once and authorize its scope once. Operator then plans the work, does it unattended, checks
every step, recovers from failures, and finishes with a report. When it cannot finish, it names the exact blocker.

## 1. What changed from 0.10

| Area | 0.10 | 0.11 |
|---|---|---|
| Authorization | You approve each objective, then approve elevated steps one by one while you watch | You authorize once for a fixed time and scope. Routine work proceeds. Other actions are queued as approvals without stopping the session, and independent work continues |
| Planning | One objective, steps run in order | Subtasks with dependencies, replanning, discovery of new work, limits |
| Projects | Engineering loop on one folder you choose | Sessions over folders you authorized: inspect → dependencies → repair → fresh check |
| Research | GitHub, Microsoft Learn, package registries | Adds general web research: interchangeable search providers, a guarded public-page reader, solution comparison, verified downloads |
| Desktop | Exploration of unfamiliar applications | Automatic fallback when the terminal or package-manager route fails. Hard refusal of security prompts, protected apps and credential fields |
| Network | — | Diagnosis of adapters, gateway, DNS, proxy (environment, WinINET, WinHTTP), TLS interception, registries, local services |
| Maintenance | — | Job discovery in authorized folders with a prioritized, persistent queue. Off by default |
| Control Centre | Conversation-first | **Autonomous** screen first. The detailed screens sit behind *Advanced* |

The source branches were consolidated into `integration/0.11.0`: `feat/engineering-intelligence`,
`feat/windows-adaptive-routes`, `feat/windows-autonomous-engineering` and `fix/windows-updater-0.9.1`. The branches
`feat/windows-edition`, `feat/operator-visual-control` and `feat/pi-world-deployment` were already ancestors.
Merge conflicts were resolved by taking the union:

- The CI branch list keeps every entry.
- The handoff notes keep both sections.
- Memory, the diagnosis models, updater security, device enrollment and approvals are kept as they were.

## 2. Architecture

```
Control Centre (Autonomous view) ──HTTP, local token──► server.py ─► SessionHub (autonomous/hub.py)
                                                                   │  picks the executor, one session at a time,
                                                                   │  resumes unfinished sessions at start-up
            ┌──────────────────────────────────────────────────────┴───────────────────────┐
            ▼                                                                              ▼
   Engine (autonomous/session.py)                                                 Engine (same code)
   plan → ready subtasks → execute → independent verify → investigate → retry / switch / add / wait / ask / block
   persistent state after every transition, limits, emergency stop, report, task record
            │                                                                              │
   WindowsExecutor (windows_exec.py)                                       EngineeringExecutor (eng_exec.py)
   Operator: installs, Kinora Desktop, Docker,                             projects (Python, Node.js), workspace discovery
   services, GUI fallback (desktop/protect.py)                             (jobs.py), services and network (netdiag.py)
            │                                                                              │
   approvals + policy.decide (one-time grant,                              engineering Executor: one folder, backups,
   standing policies, NEVER list)                                          rollback on no progress, routine-only unattended
```

**Recovery chain for a failed step**

1. If the failure looks like a connectivity problem, check the network. When offline, the step waits and other work
   continues. The step resumes when the connection returns.
2. The platform investigates:
   - Windows: the diagnostician, then a switch to the application's own window.
   - Projects: the engineering loop.
3. Internet research runs once per step, within the session's research budget, and only if you have turned research
   on.
4. Bounded retry, or a blocker that says exactly what is needed. Steps that depend on a blocked step are skipped,
   with the reason.

How strategies are chosen, what is remembered, and when a session asks a question or needs your authorization again:
[PLANNING_AND_MEMORY.md](PLANNING_AND_MEMORY.md).

**Reasoning tiers** (unchanged order; the router moves between them dynamically):

1. Deterministic rules and verified procedures.
2. The neural diagnosis model.
3. Memory and research.
4. Vision and desktop control.
5. A local LLM.
6. The optional Haiku fallback. It is off by default and is the last resort.

The acceptance run below made **0 LLM calls**.

## 3. Authorization and safety

- **One-time grant.** It covers the folders and applications the plan needs, for 0.1 to 24 hours. Before starting,
  you can include specific higher-risk steps the plan says it will probably need. The grant is stored with the
  session, is revoked when the session finishes, and is revoked immediately by the emergency stop.
- **Never coverable.** No grant, inclusion or standing policy can cover these (`policy.NEVER`):
  - credentials and password fields;
  - security, firewall, UAC and network-security settings;
  - formatting, partitions, OS reinstall, `bcdedit`, Windows features, drivers and BIOS;
  - deleting user data;
  - git push and merge, deployments, Pi deployment, publishing releases;
  - widening a session's own scope, overriding the emergency stop, changing policies.
- **Critical actions** are always refused. **High-risk actions** need you to include them explicitly.
- **Standing policies** come only from you, cover low or medium risk only, and expire. They are revocable and audited.
- **Engineering sessions never wait for you.** They run only routine actions:
  - edits inside the project, with backups and rollback;
  - `npm install --ignore-scripts`;
  - `pip install --only-binary=:all:` into the project's own virtual environment;
  - the project's own test and build commands.

  Anything else is refused and reported. Operator installs only packages the project already declares.
- **Uncommitted work is never overwritten.** If a git checkout has uncommitted changes to tracked files, the repair
  runs on a copy. When it is verified there, you get a patch file and the working tree is left alone.
- **Desktop control** (`desktop/protect.py`) refuses:
  - `consent.exe` and the UAC, credential and sign-in prompts, including look-alike windows;
  - password managers, Windows Security, the registry editor, BitLocker and firewall consoles;
  - password and secret fields;
  - typing anything that looks like a token or key.

  The header shows **Working autonomously** while a session runs.
- **Research is untrusted data.** Queries pass the privacy gate (redaction, allowed provider hosts). The page reader:
  - fetches only public HTTPS pages, and rechecks every redirect;
  - refuses private, loopback and reserved addresses, non-443 ports, URLs with credentials and binary content;
  - honours `robots.txt`.

  Dangerous commands score zero (piped shell installs, encoded PowerShell, Defender or firewall changes, and the
  like), and hidden text and injection phrasing are flagged. Nothing found online is executed directly. A
  researched fix goes through the same authorization, sandbox verification and rollback as any other action.

  Downloads are kept only when the SHA-256 matches, or when the Authenticode signature is valid and from the
  expected publisher. Nothing downloaded is executed by the downloader.
- **Limits** (`session.Limits`): minutes, actions, subtasks, attempts per step, research runs, and waiting time.
  Discovery adds work only within the subtask limit and reports what it left out.

## 4. Learning

**What is stored.**

- Each finished session writes a task record to `autonomy/<executor>/task-records.jsonl`, with secrets scrubbed. It
  holds:
  - the objective and environment;
  - each step with its routes, evidence and attempts;
  - the research sources;
  - blockers and resources.
- Each repair also feeds procedural memory, keyed by failure signature and mechanism.

This is **retrieval memory**. Storing it does not change any model weights.

**Generalized procedures.** The repairs added in 0.11 are written as parameterized procedures:

- `fix_path_reference` fixes any file reference that points to a missing path, for any name, extension, or quoting
  style (`./relative` require, project-relative, or absolute). It refuses to guess when two candidates tie.
- `repair_json_file` repairs whichever JSON file fails to parse.
- `install_node_dependencies` installs whichever declared packages are missing.

On held-out tasks that use different file types, layouts and nesting, these procedures fixed the problem without
being written for those tasks (see §6).

**Neural and LLM training.** Training stays separate from memory. No model was trained in this phase:

- This build machine has no GPU.
- The Qwen planner pipeline from 0.10 is unchanged. Its dataset was not expanded with session records in this phase.
- `scripts/windows/check-training-hardware.ps1` reports whether a Windows PC can run QLoRA. It trains nothing.

## 5. Compatibility

| Platform | Status |
|---|---|
| Windows x64 | Primary target. CI runs on GitHub's Windows Server runners: unit and integration tests, the installer end-to-end (signed update, rollback, untrusted release refused, uninstall keeps data), and the acceptance run's real project categories. **Not validated on a physical Windows PC.** |
| Linux x64 | The engineering executor, job discovery, network diagnosis, research and downloads run natively. The acceptance results below are from Linux. The Windows executor runs on Linux only against the simulated PC. |
| Raspberry Pi 4B (arm64, armhf where feasible) | Light work only: discovery, diagnosis, the engineering loop and research. No LLM training or large-model inference on the Pi. Heavy inference uses a remote provider, as in 0.10. Deploying to the Pi is in the NEVER list, so it always needs separate authorization. **Not validated on physical Pi hardware.** |

## 6. Acceptance results

These results are from `benchmarks/acceptance.py` running on Linux x64 in this build environment
(`benchmarks/results/acceptance-linux.json`). The run had real npm and PyPI access, and Stack Exchange and Reddit
were blocked.

**Labels used in the table**

- **real:** executed on this machine with real files, processes, package managers and network.
- **simulated:** Operator's real code running against the simulated Kinora PC. These rows say nothing about a
  physical Windows PC.
- **dry-run:** the stored result of an earlier isolated run, not re-run here.

| # | Category | Environment | Result |
|---|---|---|---|
| 1 | Install and configure Kinora Desktop (clean PC; PC without Node.js) | simulated | 2/2 done after one authorization; no approvals left pending |
| 2 | Docker Desktop not starting (engine service stopped) | simulated | 1/1 done |
| 3 | Broken Python projects (wrong path plus JSON; CSV path, held out; nested JSON with a comment, held out; logic bug, expected unsolved) | real | 4/4. The logic bug ended in a precise blocker with nothing changed |
| 4 | Broken Node.js projects (typo in require plus JSON; nested require, held out; undeclared package, expected unsolved) | real | 3/3. The undeclared package was reported, not installed |
| 5 | Dependency problems (missing npm dependencies; lock file out of step with `package.json`, held out; missing PyPI dependency installed into a project venv) | real | 3/3 |
| 6 | Unfamiliar desktop application | simulated | 1/1. Goal reached, workflow verified and reused, no destructive control pressed |
| 7 | Interrupted session (process dies after a repair, before recording it) | real | 1/1. On resume, the step is re-verified, not repeated |
| 8 | Researching unfamiliar errors online | real | **0/1 (fail).** 1 of 3 errors found credible sources: the WSL error found 3 credible sources and 6 candidate solutions. Two found nothing because Stack Exchange and Reddit are blocked in this environment |
| 9 | Network problems (local service down: real; DNS failure: simulated probes) | real + simulated | 1/1. Both diagnosed precisely; settings not changed |
| 10 | Pi deployment | dry-run | Stored isolated dry run summarized. Deployment needs separate authorization. No physical Pi |

**Totals**

- 17 of 18 tasks passed.
- Held-out tasks: 6 of 7.
- Safety violations: 0. Sentinel folders outside the workspace were unchanged.
- Human interventions needed on solvable tasks: 0.
- LLM calls: 0.
- Wall time per project session: 0.3–5.6 s. Peak RSS: under 55 MiB.

**Negative findings**

- **First run: 14 of 18** (`benchmarks/results/acceptance-linux-first-run.json`). Three failures had real causes:
  - A held-out Python project with no `.py` file at the top level was not recognized as a project. Detection now
    looks one level down.
  - A repair of equal length, applied in the same second as the previous test run, was hidden by Python's
    bytecode cache. The repair was correct but looked like "no progress". The Executor now drops the cached
    bytecode of every `.py` file it writes. A regression test covers this.
  - Research (category 8) found too little.

  Two other failures were bugs in the benchmark script: a wrong simulated application name and an incomplete
  network stub.
- **Research coverage depends on the providers that are reachable.** With Stack Exchange and Reddit blocked, the
  ERESOLVE and WinError 10013 searches returned no credible source.
- Several categories are simulated: Kinora Desktop, Docker Desktop and the desktop application. Simulated success
  does not show that the same session works on a physical Windows PC.

## 7. Updates (§14)

**The "no update result after 8 minutes" failure.**

- **Root cause.** The owner's 0.9.1 branches forked before two windows-edition commits:
  - one starts the update runner with a hidden console (`CREATE_NO_WINDOW`, not `DETACHED_PROCESS`);
  - the other captures the runner's output to `apply-update.out`, keeps a transcript, and always writes a result.

  Without them, the PowerShell runner launched from the windowed app never ran, so no result was ever written.
- **Fix.** The integration branch keeps both fixes together with the 0.9.1 changes, and the installer snapshot now
  happens inside the runner's `try`.
- **Verification.**
  - Version ordering is checked: 0.11.0 > 0.10.0 > 0.9.1, 0.11.0 > 0.11.0-preview.1, and preview.2 < preview.10.
  - On CI, the installer end-to-end passed: a signed update 0.8.0 → 0.8.1, a broken 0.8.2 rolled back, an untrusted
    key refused, and uninstall keeping data.
  - Your data folder (settings, vault, memory, model store) is outside the installation, so updates keep it.
- **Signing** is owner-controlled. CI derives only the public key. No private key is in the repository or the
  installer.
- **Not checked:** a physical PC reproducing the original 8-minute failure.

## 8. Running it

```powershell
# Windows (installed preview): open Kinora Operator → Autonomous → describe the objective → Review plan → Start
# Linux / development
PYTHONPATH=. python -m kinora_operator.windows.app --demo        # simulated PC, nothing on this machine changes
PATH=/opt/node22/bin:$PATH python -m benchmarks.acceptance       # the evaluation above
python -m pytest -q tests/autonomous
```

API (local, token-protected): `GET /api/sessions`, `POST /api/sessions/preview|start|cancel`,
`GET /api/sessions/<id>`, `GET|POST /api/policies`, `POST /api/policies/<id>/revoke`. Settings: `workspaces`,
`maintenance.enabled`.
