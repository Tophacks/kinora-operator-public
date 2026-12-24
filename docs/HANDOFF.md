# Kinora Operator 0.7: engineering handoff

**Status: engineering preview of unreviewed privileged software.**

* Branch: `feat/autonomous-operator`, mirrored to `claude/laughing-dijkstra-9xx6ox`.
* Not merged into `main` and not published, as the brief requires.
* Nothing has run on physical Raspberry Pi hardware.

Read with:

* [ARCHITECTURE.md](ARCHITECTURE.md): design.
* [CAPABILITY_MATRIX.md](CAPABILITY_MATRIX.md): what has which evidence.
* [TEST_RESULTS.md](TEST_RESULTS.md): simulated, real and physical results, kept separate.
* [INSTALL_GUIDE.md](INSTALL_GUIDE.md): the graphical install, and fleet setup.
* [UPDATES.md](UPDATES.md): signed automatic updates, the one-file installer, rollback.
* [MIND.md](MIND.md): the 0.6 cognitive layer, its bounds and what it does not claim.
* [../benchmarks/README.md](../benchmarks/README.md): generated-task benchmarks against 0.5.

## What 0.7 adds to 0.6

| Area | Where |
|---|---|
| Signed release manifests (Ed25519 via system openssl), compatibility checks, transactional install with rollback | `kinora_operator/updater.py` (standard library only; runs as a script so a running upgrade cannot be changed by the package it installs) |
| Background checks and unattended stable updates | `kinora-operator-update.timer`, `kinora-operator-update@.service` |
| Update verbs (administrator only; status for all; none for the agent) | `privilege/helper.py` (`update.status`, `admin.update_*`) |
| Updates tab, header **Update & Restart**, self-restart of the Control Centre and the session worker | `gui/updates_tab.py`, `desktop/session.py`, `util.reexec` |
| One-file installer that also upgrades older installations transactionally | `packaging/build-setup-deb.sh` |
| Release tooling | `packaging/make-release.py`, `packaging/new-release-key.sh`, `.github/workflows/release.yml` |
| Real upgrade test from the Pi's 0.5.1~pi1 | `tests/upgrade/run.sh` (CI job `upgrade`) |
| Pi compatibility fixes from `fix/pi-preview-051` (57cd5b2, merged with its history) | gzip archives in both package builders, CI archive checks |

Owner actions that only the owner can do: create the release-signing key, store it as the
`KINORA_RELEASE_SIGNING_KEY` secret, give the Pi a read-only access token, and publish releases.
See UPDATES.md.

## What 0.6 adds to 0.5

| Area | Where |
|---|---|
| Cognitive memory (facts, episodes, lessons, forgetting) and secret scrubbing | `kinora_operator/mind/memory.py`, `redact.py` |
| Knowledge base (about 45 failure mechanisms, components, packages, ports) and document retrieval | `kinora_operator/mind/kb_seed.py`, `knowledge.py` |
| Investigation: hypotheses, information-gain probes, counterfactuals, Pareto, calibration | `kinora_operator/mind/reasoning.py` |
| Skills: registry, learning from traces, composition, isolated validation, runner, discovery | `kinora_operator/mind/skills.py` |
| Plain-language objectives with clarification and constraints | `kinora_operator/mind/comprehend.py`, `objectives/general.py`, Control Centre "general" form |
| Code repair in a sandbox, config generation, build-log parsing | `kinora_operator/mind/code.py`, `kinora-operator code` |
| The mind in the running agent (investigation on escalation, bounded action, learning) | `kinora_operator/mind/runtime.py`, `agent/daemon.py`, `objectives/manager.py` |
| Fleet over pinned-key SSH (health, placement, rolling deploy, estop, offload) | `kinora_operator/fleet.py`, `kinora-operator fleet`, `fleet-serve` |
| Exploration of unfamiliar GUIs and workflow discovery | `kinora_operator/desktop/explore.py`, `kinora-operator explore` |
| CLI: `ask`, `code`, `explore`, `fleet` | `kinora_operator/cli.py` |
| Benchmarks | `benchmarks/` |
| Tests: `test_mind_*`, `test_fleet`, `test_fleet_ssh` (opt-in), `test_explore`, `tests/apps/tk_gadget.py` | `tests/` |

The helper's verb catalogue, roles, approvals, emergency stop and audit chain are
unchanged. The only helper change is that `agent.estop` is now audited, and `general`
objectives (instruction text up to 2000 characters, with secrets refused) are accepted.

## What 0.5 adds to 0.4

| Area | Where |
|---|---|
| Desktop perception and control (X11 and Wayland backends, OCR, OpenCV, AT-SPI) | `kinora_operator/desktop/backend.py`, `vision.py`, `a11y.py`, `observe.py` |
| Closed-loop GUI agent (Bayesian screen recognition, EU action choice, verification, method fallback, injection resistance) | `kinora_operator/desktop/gui_agent.py` |
| Workflow model and LaunchPal guide parser | `kinora_operator/desktop/workflow.py`, `packaging/workflows/` |
| Desktop session worker (in the owner's session, XDG autostart) | `kinora_operator/desktop/session.py` |
| Objective manager: 12 structured kinds, HTN goals, log investigation, bounded attempts | `kinora_operator/objectives/manager.py` |
| Owner autonomy profile, pause, GUI task queue, objective verbs | `kinora_operator/privilege/helper.py` |
| Native app deployment, rollback, proxy and DNS with revert | `kinora_operator/privilege/apps.py` |
| Native app adapter and hang diagnosis | `kinora_operator/adapters/generic.py` |
| Control Centre: Intelligence, Visual Operation, Maintenance, profile, pause | `kinora_operator/gui/operator_tabs.py`, `control_centre.py` |
| CLI: `desktop-session`, `submit <kind> k=v…`, `objectives` | `kinora_operator/cli.py` |
| Tests: 0.5 suite, desktop vision, real-X11 integration, World objective E2E | `tests/` |
| Measurement tool | `tools/measure_desktop.py` |

**LaunchPal reuse and attribution.**

* LaunchPal's change detection and setup-guide format were adapted.
* The recorded LaunchPal screens are used as test fixtures, with attribution to LaunchPal
  commit `4238e2d…` and contributors Tophacks, ahnafh26 and Stickpie, in
  `tests/fixtures/launchpal/README.md`.
* The LaunchPal, MingleWorld and CognitiveEngine repositories were not modified.

The Supabase schema was not touched, and no test calls the live project. Device enrollment
is unchanged (`enrollment.py`, `approve_device.py`).

## Building

```bash
bash packaging/build-engine-deb.sh
```

```bash
bash packaging/build-world-deb.sh arm64
```

```bash
bash packaging/build-world-deb.sh armhf
```

CI (`.github/workflows/operator-engine.yml`) builds all three. It uploads them as the
`UNREVIEWED-kinora-operator-0.5.0-debs` artifact, never as a release.

Latest CI builds (commit `8508ea1`, all jobs green; sign in to GitHub to download):

* Engine + World payloads (`_all`, `_arm64`, `_armhf`), branch `feat/autonomous-operator`:
  https://github.com/Tophacks/Kinora-Operator-/actions/runs/49759613271/artifacts/16980501242
* The same build from `claude/laughing-dijkstra-9xx6ox`:
  https://github.com/Tophacks/Kinora-Operator-/actions/runs/49759612642/artifacts/16980810506
* Run pages: https://github.com/Tophacks/Kinora-Operator-/actions/runs/49759613271 and
  https://github.com/Tophacks/Kinora-Operator-/actions/runs/49759612642

The GUI job in those runs passed the desktop suites under Xvfb on GitHub-hosted runners:
* 8 real-X11 tests;
* the full objective → agent → root helper → session worker chain, under `sudo`.

Artifacts expire after the repository's retention period (90 days by default).

## Validating on a Raspberry Pi 4B (first job for whoever picks this up)

The full plan, with pass criteria, the evidence tool (`kinora-operator validate`) and sample
apps, is [PI_VALIDATION.md](PI_VALIDATION.md). It was rehearsed on x86_64. The summary:

1. Follow [INSTALL_GUIDE.md](INSTALL_GUIDE.md) on Raspberry Pi OS Bookworm 64-bit (Wayland
   default) on a 2 GB Pi 4B. Time step 1 to `deploy_kinora_world` succeeded, and record
   the result in `docs/measurements/pi4b-2gb.json`.
2. Open *Visual Operation*. Record the session capabilities shown (Wayland: which of
   `grim`, `wtype`, `ydotool`, `wlrctl` are usable). Then switch to the X11 session
   (*raspi-config → Advanced → Wayland → X11*), log in again, and repeat.
3. Run `python3 tools/measure_desktop.py --live > docs/measurements/desktop-pi4b.json`. Check
   that the desktop worker's peak RSS fits beside the World container on 2 GB.
4. Fault drills:
   * hang a native app's process with `kill -STOP <MainPID>`;
   * deploy a broken release;
   * unplug the network for 2 minutes;
   * reboot;
   * engage the emergency stop during a fault.

   Each should match what TEST_RESULTS §2b recorded on x86_64.
5. Repeat step 1 with Raspberry Pi OS 32-bit and the `_armhf` payload.
6. Only then change "Pi" evidence in the capability matrix.

## Known limitations

0.6:

* **Plain language generalises poorly beyond the phrasings it was built with.** On held-out
  phrasings, intent accuracy is 40–49% and 12–15% are read as the wrong executable intent.
  Use `ask --dry-run`, or the Control Centre preview, before submitting.
* **Code repair covers specific bug classes only.** There is no independent evaluation, and
  no claim of general programming ability. The background agent cannot reach /home.
* **Bounded action is deliberately narrow.** The mind acts on its own only through validated
  read- or low-risk skills (today `restart_service` and `start_dependency`). Everything else
  is escalated with the investigation attached.
* **Calibration has no field data.**
* **Fleet** was tested between containers on one host. It has not run between Pis or across
  a real network.
* **Exploration** was tested on one unseen Tk application under Xvfb. Explorations take
  about a minute, and OCR on a Pi will be slower.

0.5:

* **No physical Pi run.** The Wayland backend has never run against a compositor; it is
  unit-tested only.
* **Probabilities are authored heuristics, not calibrated.** They are labelled that way
  everywhere. Outcomes are recorded for later fitting.
* **OCR speed.** About 2–3 s per full 1080p read on x86_64; expected to be several times
  slower on a Pi. The worker reads only changed screens and limited regions, and prefers
  AT-SPI.
* **Wayland limits.** On Wayland the target highlight ring is unavailable. Pointer input
  needs `ydotool` with `ydotoold` and access to `/dev/uinput`, which this package does not
  configure.
* **Proxy, DNS, Compose and PostgreSQL** paths are unit- or simulator-tested only.
* **The memory investigation** is simulator-tested only.
* **Kinora World against live Supabase** was deliberately not run (coordination with
  concurrent cloud development).
* **Objectives are structured forms**, not natural language. 0.6 adds plain-language objectives; see above.
* **Packages are unsigned.** The helper has had no independent security review.

## Before release (blocking)

1. Independent security review of `privilege/helper.py`, `privilege/apps.py` and `updater.py`. Focus on:
   * unit generation and environment-file handling;
   * the owner profile's package allowlist;
   * the GUI task queue;
   * `grant-admin`;
   * the updater's verification, snapshot/restore and repack paths.
2. Physical Pi validation on arm64 and armhf, with the measurements committed.
3. A distribution decision. Package signing exists from 0.7 (owner-held Ed25519 key); its key handling also needs review.
4. Review this branch before any merge to `main`.

## Suggested next steps

0.6:

* Collect verified outcomes on the Pi to fit the calibrator, then report calibrated probabilities.
* Write a held-out phrasing set from real owner requests, and evaluate on it without tuning.
* Have someone outside the project write an independent evaluation set for code repair and diagnosis.
* Add a `fleet offload` CLI command, and a Control Centre fleet tab.

0.5:

* Configure `ydotoold` as a packaged, opt-in system service for Wayland pointer control.
* Add a calibration export: outcomes from `memory.db` to offline refitting of the priors.
* Add real nginx, Compose and PostgreSQL service containers to the CI end-to-end tests.
* Add workflows for the owner's real graphical tools in `/etc/kinora-operator/workflows/`.
