# Test results: Kinora Operator 0.7.0

Recorded 2026-12-16 in the development sandbox (x86_64, 4 vCPU, 16 GB RAM). The results
are kept in three separate groups, as the brief requires:

1. **Simulated**: automated tests against a simulated host, plus generated-task benchmarks.
2. **Real execution**: real Docker, real systemd, a real X server, real SSH. All on x86_64.
3. **Physical Raspberry Pi**: **none.** Nothing in 0.5, 0.6 or 0.7 has run on Pi hardware.

The 0.6 additions come first. The 0.5 records below them are still valid: every 0.5 suite
passes unchanged in 0.6.

## Infrastructure maintenance (after 0.7.0)

Fault injection on disposable machines, compared with the earlier agent and a simple watchdog, and what was not tested:
[INFRASTRUCTURE.md](INFRASTRUCTURE.md#measured).

## 0.7 — Updates

**Simulated** (`python3 -m unittest tests.test_updater`, 47 tests). These use real openssl signatures,
real .deb files and a simulated package database. They cover:

* Debian version ordering, checked against `dpkg --compare-versions`;
* signature tampering, a wrong key, and no key;
* manifest and configuration validation;
* the access token not following a redirect to another host;
* size and checksum tampering, foreign architecture, unsatisfiable and installable dependencies,
  and the upgrade-from floor;
* the transaction: success, lost skills, a changed credential, a stopped application, a dpkg
  failure, and unexpected errors before and after installing;
* the emergency stop, the unattended policy, and preview releases never installed unattended;
* a power cut at every step of a good update, a broken update and an owner rollback, a second cut during the recovery,
  and what the recovery must respect (emergency stop, a running update, the owner's later edits, missing rollback material);
* owner rollback, the lock, and the helper verbs (roles, the token stored 0600 and absent from the
  audit log and status);
* rebuilding a package from a real dpkg database under umask 077.

There is also a GUI test of the Updates tab (`tests.test_gui`).

**Real execution** (`tests/upgrade/run.sh`; real systemd, dpkg and apt in an Ubuntu 24.04 machine;
x86_64). **UPGRADE TEST PASSED**:

| Step | Result |
|---|---|
| 0.5.1~pi1 (built from 57cd5b2) and its payload installed by the owner | running, owner is admin |
| Managed app `kinora-app-shop` serving HTTP; credential, enrollment, settings, a learned skill | baseline |
| `kinora-operator-setup_0.7.0` installed via apt | engine and payload upgraded as one transaction from 0.5.1~pi1; setup removed itself; timer and unattended on |
| Signed stable 0.7.1, timer action `auto` | installed and healthy; app kept its process |
| Signed 0.7.2 with an agent that exits at start | rolled back to 0.7.1 in about 187 s (3-minute health window); marked bad; not retried |
| 0.7.3 with a package altered after signing | refused before installing |
| Emergency stop engaged | update refused |
| Owner rollback | 0.7.1 back to 0.7.0 |
| HTTP probe every 0.5 s across all steps | no failed request; same app process throughout |
| Credential in status, audit log or journal | absent |

**Interrupted updates** (`tests/upgrade/power_cut.sh`, run by the same script). The defect: after a power cut between
installing and checking, the next run saw the new version installed and stopped, so a broken version was never checked or
rolled back. Now the next run finishes the update. The machine (container) was killed 11 times and started again, and the
action of the update timer was run:

| Cut | Found after the restart | Result |
|---|---|---|
| during the health check of a good version | new version installed, unchecked | checked and confirmed |
| during the health check of the version with the defective agent | new version installed, unchecked | rolled back, marked bad |
| while installing, 0 to 0.6 s after it began (6 times) | old, half-installed or new packages | old or new version, complete |
| while rolling back, 0 to 0.5 s after it began (3 times) | old, half-installed or new packages | rolled back |

After each, `dpkg --audit` was clean, engine and payload had the same version and the agent ran it. Killing a container
does not lose writes that are only in the kernel's memory, as a real power cut can. The updater flushes its record to disk
before it installs, but that was not tested by cutting real power, and not on a Raspberry Pi.

The real run found four defects that the simulated tests had missed. All are fixed, and the
simulated tests now cover them:

* a payload that depends on the engine shipped in the same release was refused;
* the rollback package could not be rebuilt on a merged-/usr system, nor under the unit's umask;
* an unexpected error left the status "in progress".

**Physical Raspberry Pi**: none.

## 0.6 — 1. Simulated

| Suite | Command | Result |
|---|---|---|
| Cognitive memory, redaction | `python3 -m unittest tests.test_mind_memory` | 12/12 |
| Knowledge base, document index | `python3 -m unittest tests.test_mind_knowledge` | 8/8 |
| Reasoning: hypotheses, information gain, counterfactuals, Pareto, calibration | `python3 -m unittest tests.test_mind_reasoning` | 13/13 |
| Skills: registry, learning, composition, isolated validation, runner | `python3 -m unittest tests.test_mind_skills` | 16/16 |
| Comprehension and `general` objectives (real helper, simulated host) | `python3 -m unittest tests.test_mind_comprehend` | 17/17 |
| Code repair in a sandbox | `python3 -m unittest tests.test_mind_code` | 15/15 |
| Mind in the running agent (investigation, bounded action, learning) | `python3 -m unittest tests.test_mind_runtime` | 8/8 |
| Fleet (local transport) | `python3 -m unittest tests.test_fleet` | 11/11 |
| Exploration: policy, map, workflow derivation | `python3 -m unittest tests.test_explore` | 3/3 (+1 graphical, see real execution) |
| Whole repository | `python3 -m pytest -q` | 286 passed, 19 skipped (graphical or opt-in) |

All new suites and the 0.5 suites (263 tests) pass on Python 3.9 (`python:3.9-slim`) as
well as 3.11–3.13.

### Benchmarks (generated tasks)

Command: `python3 -m benchmarks.run --seed 2026`. Full results and caveats are in
[benchmarks/README.md](../benchmarks/README.md).

These benchmarks are not an independent evaluation: the same developers wrote the generators.
The run before any tuning is kept as `benchmarks/results/first-run-before-tuning.json`.

| | 0.6 | 0.5 |
|---|---|---|
| Diagnosis top-1 (13 failure kinds × 8) | 92.3% | 61.5% |
| Acted on a wrong cause | 0% | 7.7% |
| Restarted the database on a misleading log (8 cases) | 0 | 8 |
| Plain language, held-out phrasings: intent accuracy | 40–49% | n/a (structured objectives only) |
| Plain language, held-out phrasings: protected requests executable | 0 | n/a |
| Code repair, 12 generated projects | 12/12, 0 regressions (10/12 before tuning) | n/a |
| Skill learning, held-out generalisation | 100% | n/a |

LaunchPal is compared by design only. It guides a person and never acts, so it has no
executable baseline.

## 0.6 — 2. Real execution (x86_64)

| What | Where | Result |
|---|---|---|
| Fleet over real SSH: 3 containers, each member with the packaged `kinora-operator` system account (no home, nologin until set up), set up with the packaged `fleet-member-setup`, sshd, and the real root helper | `KINORA_FLEET_E2E=1 python3 -m unittest tests.test_fleet_ssh` | 3/3. `sshd -T` shows the forced command, no TTY and no forwarding for the fleet account only. `ssh ... id` lands in `fleet-serve`, not a shell. Discovery worked. The admin verb was refused by `fleet-serve`, and a protected unit by the member's helper. The emergency stop reached both members and was audited with role agent (uid 1001). A wrong host key gave "untrusted"; a stopped member gave "suspect". |
| Unseen Tk application on Xvfb, vision only (no accessibility) | `tests/desktop_env.sh python3.12 -m unittest tests.test_explore` | 8 states and 12 edges in 64 s. Path found: settings → network → advanced. "Delete all data" and "Reset" were never pressed. The derived workflow was replayed by the GUI agent on a re-laid-out instance in 6 steps. |
| Package install in a clean `python:3.11-slim-bookworm` container | `packaging/ci-install-test.sh` | Passed: status reports 0.6 and the mind; `ask` refuses "format the sd card"; a viewer cannot submit; `code repair --apply` works as the owner; `fleet-serve` refuses an admin verb. |

Defects found by real execution and fixed in 0.6:

* `agent.estop` requests were not in the helper's audited queue verbs. Found by the fleet SSH test.
* `xdotool mousemove --sync` hangs when the pointer is already at the target. Found by exploration, where the same control is clicked twice.
* The same graphical test also passes on bare Xvfb with no window manager (4 states, replayed in 6 steps) and on GitHub Actions (the `gui` job).
  Getting the GitHub Actions job to pass took three fixes:
  * Window listing falls back to xdotool when no EWMH window manager is running.
  * Workflow evidence uses only reliable phrases. Merged OCR fragments such as "about rese" or "settings help" did not reappear on a re-laid-out instance.
  * Discovered paths skip clicks that only changed some text, such as Help.

## 0.6 — 3. Physical Raspberry Pi

**Not run.** There are no 0.6 measurements on Pi hardware: no resource use, no OCR or
exploration speed, and no fleet use between Pis.

## 1. Simulated (automated test suites)

| Suite | Command | Result |
|---|---|---|
| Cognition | `python3 -m unittest tests.test_cognition` | 29/29 |
| Security: roles, verbs, approvals, estop, audit, secrets | `python3 -m unittest tests.test_security` | 25/25 |
| Failure injection and recovery | `python3 -m unittest tests.test_failure_injection` | 31/31 |
| Perception | `python3 -m unittest tests.test_perception` | 9/9 |
| 0.5 suite: profiles, GUI queue, objective manager, log evidence, native apps, network safeguards, hang diagnosis, stale evidence | `python3 -m unittest tests.test_operator05` | 41/41 |
| Desktop vision on recorded LaunchPal screens (OCR, OpenCV, recognition, guide parser) | `python3.12 -m unittest tests.test_desktop` | 15/15 (OCR/OpenCV cases skip where the libraries are absent) |
| Legacy engine and enrollment (preserved) | `python3 -m unittest test_operator_engine test_enrollment` | 15/15 |
| Legacy 0.3 agent | `python3 -m unittest discover -s agent -p 'test_*.py'` | 13/13 |

The engine and 0.5 suites (150 tests) pass on Python 3.9, 3.11 and 3.13 (`python:<v>-slim`
containers), with 4 skips where cv2 is absent. Test highlights:

* An old episode's errors in the logs do not change the current diagnosis.
* A failed credential check is superseded once the authority is later seen healthy
  (regression test for a real defect, below).
* The approval threshold differs by profile.
* An unregistered app is blocked with a reason.
* Memory trend uses real elapsed time.
* DNS reverts when resolution fails.
* Rollback restores the unit.
* A frozen process is diagnosed as a hang (not "uncertain").
* Dependency installs run with a PATH that contains `runuser` (this test fails on the old code).

## 2. Real execution (x86_64 sandbox)

### 2a. Graphical operation on a real X server

`tests/desktop_env.sh python3.12 -m unittest tests.test_desktop_integration -v` runs Xvfb,
openbox, a D-Bus session and the AT-SPI bus. Result: **8/8 pass, about 3 minutes.**

| Test | What actually happened |
|---|---|
| Tk installer, seeds 11 / 23 / 37 | A real Tk installer, with randomised layout (window position, button order, padding), an "Update available" interruption at a random point and a loading phase, was completed through recognition and verification. No coordinates are replayed. |
| App appears 4 s after a blank screen | Waited for the first paint (bounded) instead of escalating, then completed the install. |
| Failing install | The installer's own error screen was recognised; the task escalated and did not loop. |
| Unknown dialog with **Erase** | Never clicked; escalated as an unrecognised state. |
| Missing parameter | Refused before acting. |
| Stop | The stop file was honoured between steps. |
| Full chain | Control Centre objective → agent → helper GUI queue → session worker → real app → `gui.report` → objective verified. |
| LaunchPal guide in Chrome | A LaunchPal-format guide was parsed and executed against an HTML app in real Chrome. |

`xvfb-run -a python3.12 -m unittest tests.test_gui`: 2/2 pass. All twelve tabs render, and
the operator tabs show real objective, plan and preview data. Screenshots:
`docs/images/control-centre-{overview,intelligence,visual-operation,maintenance,permissions}.png`.

### 2b. Real systemd host (Ubuntu 24.04 container with systemd as PID 1)

The engine deb was installed with `PKEXEC_UID=1000 dpkg -i` (one-time authorisation). The
install took about 1 s. Both services started and the profile was `owner`.

| Drill | Result |
|---|---|
| `deploy_app` objective: Node app on port 3100 | All goals verified: runtime installed, user and release, `npm ci`, hardened unit, env file 0600, enabled at boot, HTTP healthy |
| `deploy_app` objective: Python app on port 3200 | All goals verified (venv + pip) |
| `systemd-analyze security` on the generated unit | 2.9 "OK" |
| SIGSTOP on the Node app (hang) | Diagnosed "hang (p = 0.85)" from `/proc` state T and restarted. Healthy again within about 20 s. |
| New release missing a dependency (`express`) | Logs classified as `missing_dependency`. Rolled back automatically to the previous healthy release (code + unit). Objective **blocked** with that reason. |
| Reboot (`docker restart` of the systemd container) | Helper, agent and both apps came back by themselves. Audit chain verified (40 records). |
| Emergency stop during a fault | No repair for 150 s while engaged. Repaired within 20 s of release. |

### 2c. Kinora World on a real Docker engine

`KINORA_E2E=1 KINORA_E2E_RECORD=1 python3 -m pytest tests/e2e/test_world_docker.py`:
**2/2 pass** (206 s). It builds the vendored World authority, runs against a local mock
Supabase, and never touches the live project. Numbers from `docs/measurements/e2e-x86_64.json`:

| Measure | Value |
|---|---|
| Deploy (plan → healthy), 0.4 loop | 18.5 s (warm layer cache) |
| Deploy through the 0.5 owner objective (`deploy_kinora_world`, no approvals) | 27.9 s |
| Revoked credential → diagnosed, no restart issued | 47.4 s |
| Hang → restart issued / → verified recovered | 80.4 s / 87.0 s |

### 2d. Resource use (x86_64, steady state)

| Process | CPU | RSS |
|---|---|---|
| Agent (30 s cycle) | 0.13 % (0.22 % with children) | 29.6 MiB |
| Helper | 0.03 % | 21.6 MiB |
| Desktop vision (reading a screen) | one core while reading | about 187 MiB peak (OpenCV + Tesseract) |

Vision timings (`docs/measurements/desktop-x86_64-{4cpu,1cpu}.json`, `tools/measure_desktop.py`):

| Step | Time |
|---|---|
| Capture | 7–9 ms |
| Change check, blank live screen | 0.25–0.33 s |
| Full read of a 1920×1080 recorded screen | 2.1–3.2 s, almost all OCR; 1 CPU and 4 CPUs are about the same |

A Pi 4B's Cortex-A72 is expected to be several times slower. This is an estimate, not a
measurement.

### 2e. Package install in a clean Debian container

`packaging/ci-install-test.sh` in `python:3.11-slim-bookworm` passes. It checks:

* the admin group and the owner profile written by the one-time authorisation;
* the agent account is not in the docker group;
* the foreign-architecture payload is refused;
* the helper runs as root and the agent unprivileged;
* viewer and agent role denials;
* the emergency stop toggles and the audit chain verifies;
* clean removal.

### Defects found by real execution and fixed in 0.5

1. **Runtime goal falsely met.** Adapters were not reloaded after an app was registered.
   The runtime now comes from the spec, and adapters reload when the file changes.
2. **`npm` missing (rc 127) was not diagnosed.** Added the `missing_runtime` cause.
3. **Helper error text was dropped**, so diagnoses had no evidence. Fixed.
4. **`runuser` not on PATH** for dependency installs. Fixed; the test now resolves PATH
   like the real system.
5. **`SystemCallFilter` killed Node with SIGSYS.** Removed. `sandbox_blocked` is now a
   recognised cause.
6. **Rollback restored the code but not the unit.** Per-release unit copies are now restored.
7. **A stale journal line from an earlier episode** steered a diagnosis. Journal reads
   now start at the episode start.
8. **A frozen process escalated as "too uncertain"** (P(fix) = 0.64). Added the hang
   hypothesis and `/proc` state evidence.
9. **A stale failed credential check** from an earlier (resolved) episode blocked a later
   World deployment ("no plan satisfies constraints"). It is now superseded once the
   authority is seen healthy, and re-verified.
10. **A blank capture escalated immediately** (found by CI on GitHub's runners: Chrome had
    not painted yet). A blank screen is now waited out for a bounded time first, with a
    regression test (`test_blank_screen_waits_for_first_paint`) that fails on the old code.

The GUI CI job on GitHub-hosted runners runs the desktop suites under Xvfb as independent
real-X11 evidence. The full chain with the real root helper runs there under `sudo`.

## 3. Physical Raspberry Pi

**Not run.** No Pi hardware was available to this implementation. In particular, none of
these have been measured:

* the one-hour install target;
* the first arm64/armhf image build;
* OCR speed and memory on a Pi 4B with 2 GB;
* the Wayland (wayfire/labwc) desktop backend.

The procedure is in [HANDOFF.md](HANDOFF.md), and the graphical steps are in
[INSTALL_GUIDE.md](INSTALL_GUIDE.md).
