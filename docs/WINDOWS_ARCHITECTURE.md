# Kinora Operator for Windows: architecture

Version 0.8.0, engineering preview. The code is in `kinora_operator/windows/`. The Raspberry Pi edition
(`kinora_operator/`, version 0.7.x) keeps its own entry points, packages and updater. Both editions share the
cognitive engine, and the Windows edition does not fork it.

## What is reused and what is new

| Concern | Shared code (unchanged in behaviour) | Windows layer |
|---|---|---|
| Hypothesis ranking, information-gain probe selection, counterfactuals, calibration | `mind.reasoning` (`Investigator`, `Calibrator`) | `diagnose.py`: Windows failure mechanisms, probes and remedies |
| Episodic, semantic and procedural memory | `mind.memory.CognitiveMemory`, `mind.knowledge.KnowledgeBase` | `agent.py` stores diagnoses, repairs and installs |
| Secret redaction | `mind.redact` | `vault.py`: DPAPI per-user vault |
| Tamper-evident audit log | `privilege.audit.AuditLog` (hash chain) | every approval, elevation, setting and update is appended |
| Code repair in a sandbox | `mind.code` (`Sandbox`, `repair_project`) | `engineering.py`: new branch in a separate worktree, never merged |
| Graphical perception, exploration, workflows | `desktop.observe`, `desktop.explore`, `desktop.gui_agent`, `desktop.workflow` | `gui/`: UI Automation, Windows OCR, SendInput backend |

The shared modules have only small, additive portability hooks: an optional `pwd` import, `O_NOFOLLOW` read
through `getattr`, a Windows directory-junction fallback, an injectable accessibility provider and OCR engine,
UI Automation static text used when OCR is off, and number-free evidence matching. With these hooks the Pi suite
still passes: 339 passed and 18 skipped in this container.

## Components

```
UI (ui/index.html, app.js, app.css)    LaunchPal dark palette, command bar, conversation, approvals, tasks
   │  loopback HTTP, per-run token in the URL fragment, X-Kinora-Token header
server.py (LocalServer)                 Host/Origin checks, JSON-only POST, 64 KB limit, strict CSP, no-store
   │
agent.py (Operator)                     objectives → steps → execution; pause/resume/cancel; approvals; memory
   ├─ nlu.py                            deterministic intent and entity parsing, clarifying questions
   ├─ diagnose.py (Diagnostician)       collect → hypothesise → probe → remedy → verify → keep or undo
   │    └─ knowledge.py                 40 failure mechanisms (symptom regexes, probes, remedies)
   ├─ install.py (Installer)            requirements, compatibility, trusted sources, verify, recover
   ├─ kinora_setup.py                   MingleWorld checkout, .env.local, Desktop config, Supabase
   ├─ engineering.py                    sandboxed build/test/repair; commits to a new branch only
   ├─ gui/ (WindowsGui)                 open, explore, learn and replay workflows in desktop applications
   ├─ updater.py (WindowsUpdater)       Ed25519-signed manifests, update runner with rollback
   ├─ approvals.py, estop.py, guard.py  owner approvals, emergency stop, injection flagging
   └─ elevation.py (ElevationBroker)    fixed catalogue of admin operations, single-use approvals, UAC
system.py (WindowsSystem)               what Operator can observe and change (user level only)
sim.py / scenarios.py                   simulated Windows PC for tests and benchmarks (always labelled)
```

## Diagnosis loop

`Diagnostician.resolve` does not restart services blindly. Each round works as follows:

1. **Evidence.** It collects observations scoped to the target's dependency closure. Kinora World depends on
   Supabase, which depends on Docker, which depends on WSL, so a stopped unrelated service is not evidence.
   Event-log lines, port owners, HTTP health results, tool versions, config parse errors and the output of
   earlier attempts are all evidence.
2. **Hypotheses.** Mechanisms whose symptoms match are scored by `mind.reasoning.Investigator`. The
   probabilities are heuristic: they come from authored priors and likelihoods, not from measured frequencies.
   The UI labels them that way, and `Calibrator` records outcomes so they can be compared later.
3. **Probes.** It picks the probe with the highest expected information gain, for example the owner of
   port 3000, a `/api/health` request, `docker info` or `wsl --status`.
4. **Remedy.** It proposes the top hypothesis's remedy with its risk, undo and evidence. Changes need the
   owner's approval, and administrator changes go through the broker and UAC.
5. **Verification.** It runs the target's real health check. A remedy that does not verify is undone, unless:
   - its output revealed a deeper cause ("npm is not recognized" while starting Supabase). The change is undone,
     the deeper cause is investigated first, and the remedy may be retried later.
   - it fixed the cause it aimed at and the next problem appeared ("Docker started; World still times out").
     The change is kept and a new round begins.
6. **Bounds.** At most 6 rounds and 6 changing attempts. Each remedy with the same parameters is tried once in
   round 1 and at most twice overall. A start-up time limit stops further waiting: the timed-out start is rolled
   back and not counted as verified.

## Safety boundaries

- **Least privilege.** Operator runs as the user. Administrator work is limited to the `elevation.CATALOGUE`:
  start, stop or restart a service, set a service's start type, machine-scope winget install or uninstall,
  machine environment variables and PATH, and enabling WSL or VirtualMachinePlatform. Each needs a matching,
  unexpired, single-use owner approval, and each runs in a separate elevated helper started through UAC.
  Protected services such as Defender, the firewall, the event log and RPC are refused even when approved.
- **Emergency stop.** Ctrl+Shift+X in the window, or the header button. While it is engaged, nothing changes: the broker
  refuses, the GUI controller does not launch or click, and the updater does not install.
- **Credentials.** Kept in the DPAPI vault and never written to memory, logs, the audit trail or the UI. Values
  are redacted wherever they appear.
- **Untrusted text.** Text from websites, logs, documents and other applications' windows is wrapped by
  `guard.untrusted`. Instruction-like passages are flagged to the owner and never acted on.
- **Backups and rollback.** Every file change is backed up first and restored if verification fails. Every
  service or process change records its undo.
- **No silent scope growth.** Settings changes go through an allow-list (`agent.EDITABLE`) and are audited.
  Learned GUI workflows run through the same closed-loop agent, under the same safeguards.
- **Engineering.** Work happens in a throwaway copy and lands on a new branch in a separate worktree. Nothing is
  pushed or merged, and the owner's checkout and uncommitted changes are never touched.

## Graphical control (`gui/`)

- `backend.py`: GDI/PIL capture across all monitors, `EnumWindows`, window activation, `SendInput` for pointer,
  keys and Unicode typing, the clipboard, and launching only Start Menu shortcuts or built-in accessories.
  It never runs arbitrary command lines.
- `uia.py`: UI Automation through comtypes. Control names, kinds, states and boxes come from the application
  itself and are marked verified. Actions use control patterns (Invoke, Toggle, SelectionItem, ExpandCollapse,
  Value) before falling back to synthetic clicks.
- `ocr.py`: Windows' built-in `Windows.Media.Ocr`, called through the WinRT bridge, for applications with poor
  accessibility. No OCR package is installed.
- `__init__.py` (`WindowsGui`):
  - `launch` is approval-gated.
  - `explore` uses the shared `Explorer`. It only uses navigation controls, never types, and never presses
    controls labelled delete, reset, send, buy, install and so on.
  - The shortest path to a goal becomes a workflow, which is saved only after a closed-loop replay from the
    start screen reaches the goal.
  - Learned workflows are reused and re-verified on each use.
  - Maps and workflows are stored under `%LOCALAPPDATA%\Kinora\Operator\maps`. Screenshots are never stored.

## Packaging and updates

- PyInstaller one-folder build (`packaging/windows/KinoraOperator.spec`) and Inno Setup 6
  (`installer.iss`). The installer is per-user by default (`%LOCALAPPDATA%\Programs\Kinora Operator`), with a
  Start Menu entry and optional start with Windows (HKCU Run). The user does not need Python.
- User data in `%LOCALAPPDATA%\Kinora\Operator` (settings, memory, maps, vault, audit) is separate from the
  program. Updates never touch it. Uninstalling keeps it unless the owner explicitly asks, and silent
  uninstall never removes it.
- Updates:
  - `manifest-windows.json` is signed with Ed25519, using a pure-Python RFC 8032 implementation checked against
    OpenSSL. The trusted public keys ship inside the app.
  - The installer's SHA-256 and size must match the signed manifest.
  - A generated PowerShell 5.1 runner installs the update, checks `--version` and the headless API, and
    reinstalls the previous version if either fails. Failed versions are marked bad and not offered again.
  - Every run leaves `updates\apply-update.log` and Setup logs.
- The release key is the owner's. `packaging/windows/make-release.py` signs a release, and CI uses only a
  throwaway key that is discarded with the run.
