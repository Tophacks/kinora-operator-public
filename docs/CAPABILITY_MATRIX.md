# Capability matrix: Kinora Operator 0.6.0

Sections 1–7 cover the 0.5 capabilities, all kept in 0.6. Sections 8–13 are new in 0.6.

Each row gives the strongest evidence it has, from weakest to strongest:

| Evidence | Meaning |
|---|---|
| **Sim** | Automated tests against the simulated host (`tests/sim.py`), or the generated-task benchmarks (`benchmarks/`), which use simulated probes. |
| **Real** | Run for real in the development sandbox: a real Docker engine, a real systemd container (Ubuntu 24.04, `--privileged`, reboot by container restart), or a real X server (Xvfb + openbox + AT-SPI). |
| **Pi** | Run on physical Raspberry Pi hardware. **No row has this yet.** |
| **Partial** | Works, with the limits stated in the row. |
| **No** | Not implemented. |

## 1. Perception

| Capability | Evidence | Notes |
|---|---|---|
| Hardware, kernel and userspace architecture, Pi model, mixed 64/32-bit | Sim | `/proc/device-tree/model`, `dpkg --print-architecture`, `uname -m` |
| Memory, disk, load, temperature, throttling | Sim / Real | `vcgencmd` only if present |
| Packages, dpkg health, updates (local apt cache) | Sim / Real | |
| systemd units, MainPID process state (hang evidence) | Real | `/proc/<pid>/stat` state T/t/D |
| Docker engine, containers, health, logs (signatures only) | Real | |
| Network: route, DNS, TLS, ports | Sim | |
| Journal per unit, scoped to the current episode | Real | `journalctl --since @<episode start>` |
| Values tagged measured / derived / unknown | Sim | unknown is never treated as met |
| Desktop session detection: X11, Wayland, XWayland | Real (X11) / Partial (Wayland) | Wayland detection is unit-tested; no Wayland compositor was run |
| Screen capture | Real (X11) | PIL/xcb or `import`; on Wayland `grim`, wlroots compositors only (labwc, wayfire, sway); other compositors are reported unsupported |
| OCR (Tesseract) | Real | 1080p screen read in 2.1–3.2 s on x86_64 (4 CPUs or 1 CPU); **Pi not measured** |
| OpenCV element detection | Real | recorded LaunchPal screens: localisation IoU > 0.8 |
| Accessibility tree (AT-SPI) | Real | GTK apps under Xvfb; preferred over vision when present |
| Screen recognition (Bayesian, with "other" hypothesis) | Real | recorded LaunchPal screens plus live Tk, HTML and Chrome apps |

## 2. Reasoning

| Capability | Evidence | Notes |
|---|---|---|
| Bayesian fault diagnosis, HMM health filter, dependency graph | Sim / Real | authored priors (heuristic) |
| A* planning with constraints and a risk budget | Sim / Real | |
| Expected-utility decisions (infrastructure, objectives, GUI actions) | Sim / Real | probabilities labelled heuristic in code, status and GUI |
| Structured objectives (12 kinds), HTN decomposition, re-checked each cycle | Sim / Real | not natural-language understanding |
| Failure investigation from logs, choosing a different remedy | Real | missing dependency, runtime missing (rc 127), sandbox (SIGSYS), hang, disk full, port conflict |
| Bounded attempts ending in an explained *blocked* state | Sim / Real | |
| Episode-scoped evidence (no stale errors) | Real | real defects found and fixed (see TEST_RESULTS) |
| Learning: operation reliability, durations, GUI method reliability | Sim / Real | Beta-smoothed; no screenshots or secrets stored |
| Calibrated probabilities | **No** | needs field data |

## 3. Infrastructure actions (through the root helper)

| Capability | Evidence | Notes |
|---|---|---|
| Install packages (allowlist; owner profile widens it) | Real | refuses transactions that would remove packages |
| Configure services, autostart | Real | protected units (ssh, dbus, network, display manager, the helper itself) refused |
| Native app deployment (node / python / static / binary), per-app user, hardened unit, 0600 env | Real | two apps deployed by objectives in a systemd container |
| Release rollback (code + unit) | Real | automatic on a failed release |
| Docker container deploy, restart policy, rollback | Real | Kinora World |
| Docker Compose | Partial | registered root-owned projects; simulator only |
| Reverse proxy (nginx/Caddy) with config test and restore | Partial | unit-tested with a recording runner; no real nginx run |
| DNS change with automatic revert | Partial | unit-tested; no NetworkManager in the sandbox |
| PostgreSQL adapter | Partial | simulator only |
| Disk formatting, partitioning, OS reinstall, architecture change | **No, by design** | no helper verb exists |

## 4. The ten objectives

| # | Objective (`kind`) | Evidence |
|---|---|---|
| 1 | Configure the Pi as an app server (`configure_app_server`) | Sim; Real (packages + Docker in the systemd container) |
| 2 | Deploy Kinora World (`deploy_kinora_world`) | Real Docker, against a mock Supabase; restart policy verified; World reboot persistence through `--restart unless-stopped` + enabled Docker (Sim) |
| 3 | Diagnose an unavailable app (`diagnose_app`) | Sim / Real |
| 4 | Install dependencies (`install_dependencies`) | Sim / Real |
| 5 | Investigate memory (`investigate_memory`) | Sim (slope trend over samples ≥ 20 s apart, OOM evidence) |
| 6 | Repair a failed service (`repair_service`) | Real (hang, missing dependency, broken release) |
| 7 | Configure autostart (`configure_autostart`) | Real (native apps survived a container reboot) |
| 8 | Restore a previous deployment (`restore_deployment`) | Real (native); Sim (World) |
| 9 | Maintain availability (`maintain_availability`) | Real (hang recovered in about 20 s; emergency stop honoured) |
| 10 | Prepare the environment for a new app (`prepare_environment`) | Sim |
| – | Operate a graphical application (`gui_workflow`) | Real (Xvfb: Tk installer with random interruptions, LaunchPal guide in Chrome) |
| – | Deploy an arbitrary app (`deploy_app`) | Real |

## 5. Desktop control

| Capability | X11 | Wayland |
|---|---|---|
| Capture | Real | Partial: `grim`, wlroots only |
| Pointer and keyboard | Real (`xdotool`) | Partial: `wtype` for keys and text; pointer needs `ydotool` + `ydotoold` + uinput |
| Window list and focus | Real (`wmctrl`) | Partial: `wlrctl` if installed (no geometry; reported unknown) |
| Clipboard | Real (`xclip`) | Partial: `wl-clipboard` |
| Accessibility actions | Real | Partial: AT-SPI works where the toolkit exports it |
| Target highlight ring | Real | **No** (no overlay protocol used); actions are still listed in the Control Centre |
| Unsupported capability reported, not assumed | Real | Sim (unit-tested) |

On Raspberry Pi OS Bookworm the default session is Wayland (wayfire, later labwc): expect
capture, keys and text to work, with pointer actions only when `ydotool` is set up. Where
an application exposes AT-SPI, clicks go through accessibility actions instead. On X11
every row works. **Neither has been tried on a Pi.**

## 6. Safety

| Safeguard | Evidence |
|---|---|
| One-time admin authorisation; owner profile; no repeated prompts | Real (dpkg postinst in containers; `grant-admin`) |
| Emergency stop (helper-enforced, includes desktop tasks) | Real |
| Pause / take over / hand back | Sim / Real (GUI) |
| Explicit approval for destructive verbs in every profile | Sim |
| Credential protection (never in argv, logs, memory or GUI; GUI params blanked once done) | Sim / Real |
| Bounded retries, timeouts, rollback | Sim / Real |
| Screen and log text cannot add actions (injection) | Real (Xvfb: "Erase" button never pressed; instruction text reported) |
| Operator cannot change its own profile, permissions or safeguards | Sim |
| Hash-chained audit, including desktop actions | Real (chain intact after reboot) |

## 7. Raspberry Pi

| Item | Status |
|---|---|
| arm64 / armhf packages | Built (`_all` engine plus `_arm64` and `_armhf` World payloads); installed only on amd64 |
| 2 GB RAM fit | Measured on x86_64: agent 30 MiB RSS, helper 22 MiB, desktop worker about 187 MiB peak while reading the screen. **Pi not measured.** |
| No neural-network downloads | Yes: Tesseract and OpenCV come from distribution packages; no model weights |
| Install-to-deployment within one hour | **Not measured on a Pi** |
| Physical hardware validation | **Not done** |

## 8. Plain-language objectives (0.6)

| Capability | Evidence |
|---|---|
| Intent, entities, constraints, sequencing and acceptance criteria from free text | Sim (17 tests; benchmark on seen phrasings 100% after tuning) |
| Generalisation to unseen phrasings | **Partial.** Sim benchmark on held-out phrasings: intent accuracy 40–49%; 12–15% read as the wrong executable intent |
| Clarification questions (missing or ambiguous information, unregistered apps, conflicts) | Sim (vague requests asked about: 100% on both phrasing banks) |
| Protected operations refused (format, reinstall, disable safeguards, re-architect) | Sim. A pattern match is decisive. Held-out phrasings were refused only 13% of the time at the language layer, but none became executable, and none of these operations exists as a helper verb. |
| Instructions containing secrets refused, and scrubbed from the audit log | Sim |
| `general` objective through the objective manager, `GuardedBroker` and the real helper | Sim (real helper, simulated host) |
| `kinora-operator ask` | Real (clean Debian container: refusal, and a viewer cannot submit) |

## 9. Reasoning and investigation (0.6)

| Capability | Evidence |
|---|---|
| Hypotheses from knowledge, causal parents, structure and experience | Sim (13 tests) |
| Read-only probes chosen by expected information gain; confirmation before acting | Sim. Benchmark: 0.96 probes per diagnosis on average |
| Diagnosis on generated failures (13 kinds) | Sim. Top-1 accuracy 92.3% vs 61.5% for the 0.5 classifier. No action on a wrong cause (0.5: 7.7%). The misleading log is labelled "transient" rather than "unknown". |
| Unfamiliar failure: admits it does not know, and offers documentation leads | Sim |
| Counterfactual remedy comparison, Pareto choice, necessity | Sim |
| Calibration (reliability bins, Brier score) | **Partial.** Implemented and tested; no field data, so probabilities are labelled as heuristics |
| Agent integration: investigation on escalation; bounded action only when confirmed, low-risk and within budget | Sim (real helper refuses an unregistered unit) |

## 10. Memory and skills (0.6)

| Capability | Evidence |
|---|---|
| Semantic facts with provenance and contradictions; episodes; similarity retrieval; forgetting | Sim (12 tests) |
| Secrets kept out of memory (scrubbed before storage; checked in the on-disk bytes) | Sim |
| Versioned skill registry (semver, hash, history, "suspect" demotion) | Sim (16 tests) |
| Learning from traces, generalised to held-out parameters | Sim. Benchmark: 100% on 4 procedure families; read-only steps are dropped by design |
| Validation in an isolated helper before use | Sim |
| Learned skills can never contain administrator verbs | Sim (two layers; benchmark 9/9 and 9/9) |
| Composition by goal regression | Sim |

## 11. Software engineering (0.6)

| Capability | Evidence |
|---|---|
| Sandbox copy with rlimits; no edits outside the project | Sim (tests) / Real (CLI in a clean container) |
| Repair of syntax, name, import, attribute (module or builtin type), operator and constant bugs; undeclared dependencies | Sim. Benchmark: 12 of 12 generated projects, 0 regressions. The first run before tuning repaired 10 of 12. |
| Fault localisation (Ochiai over per-test coverage) | Sim |
| Apply with backup, and restore | Sim / Real (`kinora-operator code repair --apply` as the owner) |
| Config generation (systemd, nginx, Dockerfile, compose) and build-log parsing | Sim |
| Multi-file and multi-language repair (Python, JavaScript, TypeScript, Go, Rust) | Real test runs, independent faults: 246 of 568 held-out tasks repaired; 9% of the checked Python repairs were wrong. See [SOFTWARE_ENGINEERING.md](SOFTWARE_ENGINEERING.md) |
| Arbitrary programming tasks | **No.** Small faults only |
| Repair of projects in home directories by the background agent | **No.** The agent is sandboxed away from /home; the owner uses the CLI instead, and the agent says so |

## 12. Fleet (0.6)

| Capability | Evidence |
|---|---|
| Pinned host keys, forced `fleet-serve`, verb allow-list, admin verbs refused | Real (3 containers over real SSH; real helper on each member) |
| One-time member setup (`fleet-member-setup`: sshd Match drop-in, root-owned keys file, forced command) | Real (packaged-style account; `sshd -T` checked for the fleet account and for root) |
| Health (down, suspect, untrusted, stopped), services, best-fit placement | Sim / Real (wrong host key gives untrusted; stopped member gives suspect) |
| Emergency stop on every member, audited on each | Real |
| Rolling deploy with rollback of the failed member and of members already done | Sim |
| Code-repair offload to an opted-in workstation | Sim |

## 13. Unfamiliar graphical applications (0.6)

| Capability | Evidence |
|---|---|
| Safe exploration (navigation-only clicks, denied labels, stays in the app, estop) | Real (Xvfb: unseen Tk app, vision only; "Delete all data" and "Reset" never pressed) |
| Interface map: 8 states and 12 edges in about 64 s | Real (Xvfb, x86_64) |
| Discovered workflow replayed by the GUI agent on a re-laid-out instance | Real (6 steps, succeeded) |
| Input confined to the authorised application (every click, key and paste checked) | Real (Xvfb: 0 stray inputs in 6 installed applications; 63 before) |
| Goal reached in installed applications not written for the test | Real (first run on the held-out set: 2 of 3; one fixed afterwards) |
| Recovery from a renamed and rearranged interface | Real (Xvfb: Tk app in two releases) / Sim (Windows) |
| Physical display or Pi desktop | **Not done** |

Unfamiliar applications (Linux, Windows programs under Wine), approvals, research quality and resistance to planted instructions: [COMPUTER_AND_RESEARCH.md](COMPUTER_AND_RESEARCH.md).

## 14. Signed automatic updates (0.7)

| Capability | Evidence |
|---|---|
| Upgrade the Pi's 0.5.1~pi1 with one file (setup package), transactionally | Real (systemd machine, Ubuntu 24.04, x86_64) |
| Background checks; unattended install of signed stable releases | Real (the timer's `auto` action installed 0.7.1) |
| Signature, checksum, architecture, dependency, Python and disk checks | Simulated (36 unit tests, real openssl and .deb files) + Real (a tampered release was refused) |
| Automatic rollback when the new version is unhealthy | Real (0.7.2 rolled back to 0.7.1; not retried) |
| Credentials, settings, memory and learned skills preserved | Real (byte-identical files; row counts) |
| Managed applications keep running during upgrades | Real (systemd app answered every 0.5 s probe, same process). Containers: by design, **not tested** (no Docker in the test machine) |
| Graphical Update & Restart, settings, rollback, token entry | Simulated (GUI test under Xvfb with a fake helper) |
| Download from private GitHub releases with a token | Simulated (redirect/token handling); **not run against GitHub** |
| Physical Raspberry Pi | **Not done** |
