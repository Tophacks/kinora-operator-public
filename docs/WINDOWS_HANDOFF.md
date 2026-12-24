# Windows edition 0.8.0 — preview handoff

Windows development continues from `feat/windows-edition` at
`f7f435185757923e88c21a1200f3b7138eb2ba43`, which incorporates the 0.7 shared
Operator engine at `131018c5e8785f3148d9f6dd60af4d9530b9ae3c`. The Raspberry Pi
packages, MingleWorld and CognitiveEngine are not changed by this continuation.

The Windows workflow builds a **private, unreviewed x64 preview**. On a green
run, download `UNREVIEWED-kinora-operator-windows-installer` from the Actions
run, extract it, and launch `KinoraOperator-0.8.0-x64-Setup.exe`. No Python
installation is needed. It installs per user; action-specific UAC and single-use
owner approvals remain required for privileged operations. The existing neutral
dark minimal GUI and logo have been preserved; the installer and EXE now use
a multi-resolution Windows icon derived from the existing UI mark.

Keep the default "Ask me before every change" setting initially. Starting
Operator does not install any dependencies automatically. On Home, ask it to
"Kinora World is not starting" or "How is this PC doing?" and review the
evidence before approving a repair. Local Windows operation does not require
a Raspberry Pi. Hosted World deployment and persistent AI authority are distinct
features and are not validated by these Windows tests. Do not enter live secrets
or connect production systems until the preview's security review is complete.

## Continuation fixes
- Approval polling reads now share the same mutex as writes, preventing the
  WinError 5 race in the failed Windows CI scenario S5; atomic JSON replacement
  retries transient Windows sharing errors for a bounded interval.
- Accept PowerShell UTF-8 BOM on state/settings reads. Bundled updater keys
  resolve from PyInstaller's internal data directory, and a failed refresh
  clears stale offers.
- Snapshot the older installer outside the cache before installing the next
  version, and always stop the temporary health-check process. Delay exit just
  long enough to acknowledge an update request.
- Generate native app and setup icons during the existing build. No new runtime
  dependencies or upstream repository changes.

## Verification and limitations
The prior Windows Actions run 49945534909 had 43 passes, one failure, and one
skip in the first test step; the installer was skipped. The original scenario
benchmark was simulated and **not** physical Windows validation.

The continuation adds regression checks for concurrent approval polling,
transient file contention, BOM settings/state, packaged public-key lookup,
invalid refresh, and snapshot order. Run the following on Windows:

```powershell
python -m pytest -q tests/windows/test_windows_core.py tests/windows/test_server.py tests/windows/test_updater_windows.py
python -m pytest -q -rs tests/windows/test_windows_real.py
powershell -ExecutionPolicy Bypass -File packaging/windows/build.ps1 -OutDir dist/review
powershell -ExecutionPolicy Bypass -File packaging/windows/ci-e2e.ps1
```

Real Windows CI (including install/update/rollback/uninstall) and a manual
interactive Windows 11 laptop smoke test are distinct acceptance gates.
Artifacts are explicitly unsigned/unreviewed previews; release signing
requires the owner's release key and an independent security review. Do not
merge to main or publish a release merely because a test run is green.

## Later continuation (graphical control, CI end-to-end, documents)
- Graphical control on Windows: UI Automation (`gui/uia.py`), Windows' built-in OCR (`gui/ocr.py`), SendInput
  and capture (`gui/backend.py`), all plugged into the shared Observer/Explorer/GuiAgent. Operator can learn
  an unfamiliar application ("Find the Proxy port setting in Fabrikam Sync Manager"). It uses navigation
  controls only, never presses destructive controls, flags instructions shown inside the application, and
  saves a learned workflow only after replaying it successfully. Validation scenario S7 covers this.
- The update runner now starts with a hidden console. Before this, a detached PowerShell launched from the
  windowed app never ran. It logs to `updates\apply-update.out` and `apply-update.log`, gives Setup a
  `/LOG`, waits only for the processes it started, with time limits, and always records a result.
- CI run 49978568899 passed end to end: install, signed update, rollback of a broken update, refusal of an
  untrusted key, and uninstall that keeps user data. See [WINDOWS_VALIDATION.md](WINDOWS_VALIDATION.md),
  which keeps simulated, CI and physical results apart, and [WINDOWS_ARCHITECTURE.md](WINDOWS_ARCHITECTURE.md).
- Benchmark: `PYTHONPATH=. python3 -m benchmarks.windows --runs 5` writes
  `benchmarks/results/windows-simulated.json`.

### Owner steps before anyone else installs it
1. Create the Windows release key and keep the private half offline. Put the public PEM in
   `packaging/release-keys/`. Without it the installed app cannot accept any update.
2. Install the CI artifact on a physical Windows 11 PC and work through the "Not validated" list in
   WINDOWS_VALIDATION.md, starting with Docker Desktop, WSL, Supabase and Kinora Desktop.
3. Arrange an independent security review of the elevation broker, the local API and the update runner.
4. The executable and installer are not Authenticode-signed, so SmartScreen will warn. Get a code-signing
   certificate before any wider distribution.

## 0.9.0 autonomous engineering preview

Owner-facing commands: `Check Kinora and fix any problems`, `Check Fabrikam Sync Manager`,
`Read my code`, `Inspect source in "C:\\Projects\\MingleWorld"`, `Repair failing tests in repository`.

Settings now includes autonomous objectives, Observer, and explicitly registered project folders.
A single objective grant lasts 30 minutes, is not persisted, and is revoked on pause, cancel, emergency
stop, or relevant settings changes. Individual tickets still bind exact broker actions; Windows UAC remains.
Only known scoped package IDs, service starts and bounded local engineering operations qualify; unrelated
software, repo enrollment, destructive operations, secrets and Windows feature changes ask separately.
Registered source inspection is static and bounded; it skips secret-like names, dependency folders,
links/reparse points, and large/binary files. Reports contain paths, symbols, imports and goal-match line
references. Unfamiliar apps are discovered via process, PATH, Windows service, registry and registered code
evidence; presence is not health, and no unsupported repair is claimed. Repair is still deterministic,
limited to supported Python repair strategies, and requires a clean Git checkout plus passing tests before
committing specific edited files on an isolated local branch. No push, merge or deployment.

Execution requires trusted project code. A disposable copy is **not an OS sandbox**. The current version
cannot guarantee arbitrary software repair, instant interruption of already-running external scripts,
or general-purpose model-level semantic code understanding. Existing signed updater end-to-end timeout
from 0.8 remains a separate issue; manual installation is the supported preview path until the full
Windows update lifecycle has passed.

## 0.10.0 adaptive route learning preview

Based on Windows 0.9.0 commit `5baa5f62a224b8b2b218f8575b8094442a3a8f8d`.
New local experience graphs distinguish verified success, observed progress, blocked routes and failed trials.
A bounded three-edge discounted reachability estimate, smoothed direct outcomes, exploration bonus, risk,
and latency guide ranking of currently eligible alternatives. The first encounter retains authored order.
Only observed actions are stored as edges; state/action IDs are hashes of structured observations or
candidate identities, not raw code, logs, credentials, prompts or paths. Memory is bounded, local and
persists between runs; denied, skipped, cancelled and timed-out actions are not positive lessons.
No learned edge can authorize an operation, bypass an approval, execute an arbitrary command, or change
a protected service. High-risk action slots are not promoted.

Python code repair now has an optional Windows-owned exploration policy in the existing deterministic
repair engine. A bounded depth-two search tries combinations of neutral, non-regressing changes to
different source files when individual candidates cannot make progress. Each candidate is tested in a
disposable copy, test paths and credential-like names are excluded from edits, and full-suite passing
with a positive test count is required before a terminal lesson is recorded. The clean-checkout,
isolated Git branch workflow still requires authorization and re-tests the branch. No push or merge.
Python interpreter discovery now distinguishes the frozen Windows executable from an installed interpreter.
The shared mind.code exploration hook defaults to None; the Pi runtime is not deployed or updated.

Settings → Adaptive learning displays local route/outcome counts and has an optional Kinora Dialogue
toggle. The optional adapter sends only candidate catalogue names to the loopback OpenAI-compatible
endpoint on the configured Dialogue port. It accepts only valid integer indices, skips simulated
machines, disallows proxies and redirects, preserves evidence-selected first action, and falls back to
deterministic ordering if unavailable. It does not share raw source, logs or credentials. Local model
behavior on the owner's physical PC must still be tested. This is experience-guided search, not online
training of model weights or general-purpose AI-generated code repair; incomplete objectives and
test coverage remain limitations. Project scripts run as the user; the copy is not an OS sandbox.

Acceptance fixture: two modules each return 2, tests require their sum to be 6; single edits fail,
a two-file candidate passes both tests and leaves original source/test files untouched. Experience
persistence and ranking, high-risk non-promotion, cancellation, local-only Dialogue schema and unknown
index rejection are covered in tests/windows/test_windows_core.py.
