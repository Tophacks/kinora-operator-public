# Kinora Operator — Architecture (0.7)

The sections up to *Files* describe the 0.4 infrastructure core, which later versions keep.

- The 0.5 additions are in [0.5: objectives, owner autonomy and desktop operation](#05-objectives-owner-autonomy-and-desktop-operation).
- The 0.6 additions, which are a local cognitive layer, plain-language objectives, skill learning, code repair, a fleet and GUI exploration, are summarised in [0.6](#06-general-purpose-engineering-intelligence) and described in [MIND.md](MIND.md).

Kinora Operator is a model-free infrastructure engineering agent. It turns a high-level
objective ("Deploy Kinora World and maintain its availability") into inspected facts, a
constrained plan, validated privileged operations, verification, and continuous
maintenance. It uses no LLM or paid AI API. All reasoning uses explicit, reviewable models:
Bayesian diagnosis, a hidden-Markov health filter, a dependency graph, A* planning under
constraints, and expected-utility decisions with risk estimates.

The Raspberry Pi 4B (arm64 or armhf, 2 GB+) is the first deployment target. The engine
itself is pure Python 3.9+ standard library and architecture independent.

## Process and trust boundaries

```
  desktop user (kinora-admin)            unprivileged                          root
 ┌──────────────────────────┐   ┌──────────────────────────────┐   ┌──────────────────────────────┐
 │ Control Centre (Tk)      │   │ kinora-operator-agent        │   │ kinora-operator-helper       │
 │  reads status.json       │   │  User=kinora-operator        │   │  fixed verb catalogue        │
 │  admin verbs ───────────────────────────────────────────────▶ │  SO_PEERCRED roles           │
 │  (estop, approve,        │   │  perceive → estimate →       │   │  argument allowlists         │
 │   permissions, objective,│   │  diagnose → decide → plan →  │──▶│  capabilities & approvals    │
 │   enrollment)            │   │  execute → verify → learn    │   │  emergency stop              │
 └──────────────────────────┘   │  SQLite operational memory   │   │  argv only, timeouts         │
                                │  ProtectSystem=strict        │   │  hash-chained audit log      │
                                └──────────────────────────────┘   └──────────────┬───────────────┘
                                                                                    │ apt/dpkg, systemctl,
                                                                                    │ timedatectl, docker
```

* **Agent** (`kinora_operator/agent/daemon.py`) runs as the `kinora-operator` system user,
  with no capabilities, `NoNewPrivileges` and a read-only filesystem except its own state
  directory. It is **not** in the `docker` group, which would be root-equivalent. It reads
  Docker state through read-only helper verbs.
* **Helper** (`kinora_operator/privilege/helper.py`) is the only component that changes the
  system. Authority comes from kernel peer credentials on a Unix socket: `kinora-operator`
  gets the *agent* role, members of `kinora-admin` (and root) get *admin*, everyone else
  gets *viewer*. The helper applies its **own** risk class to each verb and never trusts
  the caller's risk claim. High-risk verbs need a one-time, unexpired admin approval bound
  to the exact verb and arguments (SHA-256 digest). Permissions, approvals, objectives and
  the emergency stop are root-owned files that only admins can change. The reasoning
  engine therefore cannot widen its own authority.
* **Control Centre** (`kinora_operator/gui/control_centre.py`) runs as the desktop user.
  It reads the agent's published status and sends admin verbs to the helper.

## Cognitive loop (every 30 s)

| Stage | Module | Method |
|---|---|---|
| Perception | `perception/probes.py` | /proc, /sys, `systemctl show`, `dpkg-query`, `docker --format json`, DNS/TLS probes, journal error counts, log *signatures* (raw lines are discarded), filesystem integrity rules. Full inventory every 10th cycle, fast probes otherwise. Unknown values are recorded as unknown, never guessed. Optional screen/OCR/AT-SPI perception is in `perception/screen.py`, off by default. |
| State estimation | `cognition/state.py` | Per-application hidden-Markov filter over {healthy, degraded, failed}. It smooths flapping probes, so one failed check does not trigger action. |
| Diagnosis | `cognition/bayes.py` + adapter fault model | Naive-Bayes posterior over mutually exclusive fault hypotheses, with log-likelihood-ratio explanations. |
| Episode scoping | `agent/daemon.py` | Evidence must describe the *current* fault. Log signatures are read only from the moment the application was last observed healthy (helper-clamped to 10 s–1 h), and a direct test counts only if it ran after that moment. The real-Docker E2E found this bug: auth errors from an earlier, resolved credential episode made the agent blame the credential for a later hang. |
| Investigation | adapter `investigation()` + `agent/daemon.py` | Value of information: before acting on or escalating a hypothesis that a read-only test can confirm or refute, the agent runs that test once per episode and re-diagnoses with the result. For World this is the RPC check (`world.verify_rpc`) for `credential_invalid`, `schema_mismatch` and `supabase_unreachable`. A direct test is weighted far more heavily than log text (authored likelihoods 0.99/0.01 against about 0.95/0.03). |
| Root cause | `cognition/graph.py` | Dependency graph. P(local fault) = P(fail) × ∏(1 − P(fail of dependencies)) ranks origins over symptoms. It also gives the blast radius. |
| Decision | `cognition/decision.py` | EU(a) = P(fix∣a) − 0.3·cost − 0.6·risk, where P(fix∣a) = Σₕ P(h)·P(fix∣a,h)·reliability(a). Risk combines factors by noisy-OR: base risk, irreversibility, blast radius, uncertainty, resource pressure, novelty, recent failures. |
| Escalation | `cognition/decision.py` | Verdicts: *act*, *needs_approval* (risk ≥ 0.45), *escalate* (P(fix) < 0.55, risk ≥ 0.9, or permission missing), *observe*. "Confidence" is the decision-relevant P(the action fixes the fault): two hypotheses with the same remedy do not block action. |
| Planning | `cognition/planner.py` | A* over symbolic facts with STRIPS operators. Constraints: granted capabilities, invariants (OS architecture and installation are never changed), a per-step risk ceiling, a total risk budget and an approval penalty. Edge cost = minutes + 4·risk − 2·log P(success) + 10·[needs approval]. |
| Execution | `operations/executor.py` | Re-checks prerequisites against fresh perception before each step. Calls the helper, retries transient failures at most twice with exponential backoff, and verifies effects by polling a bounded number of times. On failure it rolls back reversible steps, excludes the failed operator and replans (at most 3 times). It stops immediately on emergency stop and pauses at approval gates. |
| Learning | `cognition/memory.py` | SQLite. Operation outcomes give Beta(4.5, 0.5) posterior reliability and *measured* mean durations. Verified recoveries update the fault model's Dirichlet/Beta counts with soft credit (posterior × P(fix∣a,h)). Failure signatures support novelty detection. |
| Maintenance | `agent/daemon.py` | Bounded recovery: at most 2 per application per hour with a 5-minute cooldown. Re-probes immediately before acting and verifies over the next 4 cycles. Deliberate stops (exit code 0/143) are respected. Defers to the legacy watchdog timer when it is active. Evaluates updates hourly from the local apt cache only. |

## Measured versus assumed

Every probability, likelihood, transition matrix, threshold and risk weight in the source
is an **authored heuristic**. Comments label them as such and the GUI states this.
Measured quantities are: perception facts (each tagged `measured`, `derived` or
`unknown`), operation outcomes and durations, and recovery results. Learned counts are
reported with the model (`confirmed_cases`, `learned_fraction_of_prior`). Plan step
durations show "measured avg" once history exists and "authored estimate" before that.

## Application adapters

`adapters/base.py` defines the interface: dependency graph, facts, health observations,
planner operators, verb mapping, verification effects, rollback, fault model, evidence,
remedies and guidance. Adapters never execute anything themselves. Implemented:

* `KinoraWorldAdapter`: the first objective (details below).
* `SystemdServiceAdapter` (also used for web apps, with an optional loopback health URL),
  `PostgresAdapter`, `ReverseProxyAdapter` (nginx/caddy, reload only after a passing config
  test) and `DockerComposeAdapter` (only projects an admin registered, with a root-owned
  directory). These are declared in `/etc/kinora-operator/applications.json`. Quadmates,
  TransitOps and Kinora Dialogue would be configured as instances of these. No adapter
  assumes Kinora's deployment architecture.

## First objective: deploy Kinora World and maintain its availability

Facts include platform support, resources (≥ 1700 MiB RAM, ≥ 3 GiB disk), clock, DNS/TLS,
dpkg health, Docker, the architecture payload, image, credential presence and validity,
and container state and health. The planner composes the necessary subset of:
`clock.enable_ntp` → `observe.recheck_network` (TLS failures caused by a bad clock) →
`apt.repair` (approval) → `apt.install_docker` → `docker.enable` → `world.build` →
`world.verify_credentials` → `world.run` → `observe.world_healthy`.

* Builds are architecture-specific (`--platform linux/arm64` or `linux/arm/v7`) from the
  `kinora-world-payload` package matching the **userspace** architecture. A 64-bit kernel
  with 32-bit userspace is detected and handled. The OS is never converted or reinstalled.
* The Supabase credential comes from the existing owner-approved device enrollment.
  `enrollment.py` is unchanged; the helper now redeems the grant itself, so the key never
  reaches the GUI, the agent or any argv. Validation is the read-only
  `world_sim_active_rooms` RPC, classified as ok / auth / schema / network / upstream. The
  Supabase schema is never modified.
* The container keeps the legacy hardened spec: no published ports, read-only root,
  `--cap-drop ALL`, `no-new-privileges`, 192 MiB, 0.5 CPU, `--restart unless-stopped`.
  Existing containers are never replaced implicitly. A new container that never becomes
  healthy is rolled back (only containers this helper created within the last 2 hours).
* Maintenance diagnoses process faults, credential revocation, Supabase outages, schema
  mismatch, resource exhaustion, clock skew and Docker-engine failure. Only hypotheses a
  remedy can fix lead to action; the others are escalated with guidance.

## Packaging

* `kinora-operator-engine_0.4.0_all.deb`: engine, helper, agent, Control Centre, systemd
  units, desktop entry. Architecture independent.
* `kinora-world-payload_0.4.0_{arm64,armhf}.deb`: architecture-specific World payload.
* `postinst` creates `kinora-operator` and `kinora-admin`. It adds the user who authorised
  the installation (`PKEXEC_UID`/`SUDO_USER`) to `kinora-admin`; this is the one-time
  administrator authorisation. If that user is unknown (e.g. PackageKit), the Control
  Centre offers a single `pkexec` grant (`grant-admin`).

## Files

| Path | Owner | Purpose |
|---|---|---|
| `/etc/kinora-operator/permissions.json` | root 0644 | granted capabilities, delegated units, packages, Compose projects |
| `/etc/kinora-operator/applications.json` | root 0644 | additional applications (adapters) |
| `/var/lib/kinora-operator/` | root 0755 | `estop.json`, `approvals.json`, `objectives.json`, `created.json`, `svc_key` (1000:1000 0400), `enrollment/` |
| `/var/log/kinora-operator/audit.jsonl` | root 0640 | hash-chained audit log |
| `/var/lib/kinora-operator-agent/` | kinora-operator | `memory.db` (operational memory), `status.json` (0644, no secrets) |
| `/var/lib/kinora-operator-agent/mind/` | kinora-operator 0700 | 0.6: `memory.db` (cognitive memory, scrubbed), `skills.db`, `calibration.db`, `code-backups/` |
| `/etc/kinora-operator/fleet.json` | root 0644 | 0.6: fleet inventory (members, addresses, pinned host keys) |
| `/etc/kinora-operator/fleet-member.json` | root 0644 | 0.6: on a member, opt-in for code-repair offload and its allowed roots |
| `/run/kinora-operator/helper.sock` | root 0666 | helper socket; authority is decided per request from peer credentials |

## 0.5: objectives, owner autonomy and desktop operation

```
 owner's desktop session                         unprivileged                       root
┌────────────────────────────────┐   ┌──────────────────────────────┐   ┌───────────────────────────────┐
│ Control Centre (Tk)            │   │ kinora-operator-agent        │   │ kinora-operator-helper        │
│  Intelligence / Visual Op. /   │──▶│  objective manager (HTN)     │──▶│  verbs: apt, systemd, docker, │
│  Maintenance / Permissions     │   │  infrastructure loop (0.4)   │   │  app.*, net.set_dns, gui.*,   │
│ desktop session worker         │◀─▶│  memory (SQLite)             │   │  objectives.*, desktop.publish│
│  X11 / Wayland backend         │   └──────────────────────────────┘   │  profile, pause, estop, audit │
│  OCR · OpenCV · AT-SPI         │──────── gui.next / gui.report ──────▶│  GUI task queue               │
│  closed-loop GUI agent         │                                      └───────────────────────────────┘
└────────────────────────────────┘
```

### Autonomy profiles and the one-time authorisation

`/etc/kinora-operator/permissions.json` holds a `profile`:

* **owner**: for a privately owned, dedicated device. The installer writes it when it knows
  who authorised the install (`PKEXEC_UID`/`SUDO_USER`), as does the one-time `grant-admin`
  pkexec grant. It writes the profile only if no permissions file exists yet. Every
  capability is granted, and *high*-risk verbs run without approval.
* **supervised**: the default in code. High-risk verbs need a digest-bound one-time admin
  approval.

In both profiles, *destructive* verbs (for example `app.purge`) always need an explicit
approval. The helper has **no verb** for disk formatting, partitioning, OS reinstallation
or architecture change. Only an admin can change the profile, the permissions, the pause or
the emergency stop. The agent cannot widen its own authority.

*Pause* (`admin.set_autonomy paused`, the header button or *Take over*) makes the helper
refuse agent mutations. Reads and diagnosis continue.

### Objective manager (`kinora_operator/objectives/manager.py`)

Objectives are structured requests, `{kind, params}`, not natural language. The twelve
kinds are:

* `configure_app_server`, `deploy_kinora_world`, `deploy_app`, `diagnose_app`;
* `install_dependencies`, `investigate_memory`, `repair_service`, `configure_autostart`;
* `restore_deployment`, `maintain_availability`, `prepare_environment`, `gui_workflow`.

Admins submit them with `admin.submit_objective`. The helper stores and validates them;
the agent reads them with `objectives.list` and reports with `objectives.update`. The
agent cannot revive cancelled or finished objectives.

Each kind has a decomposition method (HTN style) that returns goals, re-derived every cycle
from live facts:

`Goal(check, act, verify, investigate, max_attempts, risk, reversible, benefit)`

Every cycle, for each goal:

1. **Check**: is the goal already met? Facts carry provenance; unknown is never treated
   as met.
2. **Decide**: expected utility of the act is `P(success) × benefit − cost − risk`.
   `P(success)` is Beta-smoothed from the memory's outcome counts and is labelled
   *heuristic, not calibrated*.
3. **Execute** through the helper, then **verify** by re-checking the goal.
4. On failure, **investigate**:
   * journal lines are read with `--since <episode start>` (the later of last healthy,
     deployment and run start), so errors from an earlier episode cannot steer the
     current diagnosis;
   * lines are classified into causes (`missing_dependency`, `permission`, `port_conflict`,
     `missing_runtime`, `out_of_memory`, `app_error`, `dependency_down`, `disk_full`,
     `sandbox_blocked`);
   * the cause picks a different remedy, rather than restarting again: install,
     fix permissions, roll back, or block with an explanation.
5. **Bound**: after `max_attempts` the objective becomes **blocked** with the evidence and a
   reason (for example, "rolled back to release X: new release fails with
   missing_dependency"). It does not retry forever.

`maintain_availability` is a standing objective. It is never "done" and does not block the
queue. The 0.4 infrastructure loop (HMM health filter, Bayesian diagnosis, bounded
recovery) does the moment-to-moment maintenance for the apps it names. The objective
adds escalation and reporting.

### Native application deployment (`kinora_operator/privilege/apps.py`)

`app.deploy` takes a validated spec: name, runtime (`node`, `python`, `static` or
`binary`), source directory under `/srv`, `/opt` or `/home/<user>`, port, start command,
environment keys and a memory limit. It then:

1. copies the source to `/opt/kinora-apps/<name>/releases/<id>`;
2. creates the system user `kinora-app-<name>`;
3. installs dependencies as that user (`npm ci`, or a Python venv with `pip`);
4. writes the environment to `/etc/kinora-operator/apps/<name>.env` (mode 0600; values are
   never echoed);
5. generates a hardened unit, `kinora-app-<name>.service`, with `ProtectSystem=strict`,
   `ProtectHome`, `PrivateTmp/Devices`, kernel and cgroup protection,
   `RestrictNamespaces/SUIDSGID`, an empty capability set, `NoNewPrivileges`, `UMask=0027`,
   `MemoryMax` and the release as the only writable path. `systemd-analyze security`
   rates it 2.9, "OK". A `SystemCallFilter` was removed after the real deployment showed
   Node being killed by SIGSYS;
6. switches the `current` symlink and restarts the service.

A root-only copy of each release's unit is kept, so `app.rollback` restores the code and
the unit together. A failed deployment restores the previous release automatically, and
three releases are kept. `app.proxy_site` writes an nginx or Caddy site; if the config test
fails, the previous config is restored. `net.set_dns` changes DNS through NetworkManager
and reverts automatically if name resolution fails afterwards.

`NativeAppAdapter` gives these apps the same diagnosis as other units. Its fault model
includes a **hang** hypothesis, with process-state evidence from `/proc/<MainPID>/stat`
(state T/t/D). A frozen process is diagnosed as a hang and restarted, not escalated as
"uncertain".

### Desktop layer (`kinora_operator/desktop/`)

The desktop layer runs as the logged-in owner in their graphical session, started by
XDG autostart as `kinora-operator desktop-session`. It never runs as root.

| Module | Role |
|---|---|
| `backend.py` | Detects the session (X11, Wayland, XWayland). X11 uses `xdotool`, `wmctrl` and `xclip`, with capture through PIL/xcb or `import`. Wayland uses `grim`, `wtype`, `ydotool` (needs `ydotoold` and uinput), `wl-clipboard`, and `wlrctl` or `swaymsg` where present. Each capability is probed and reported. Anything unsupported raises `Unsupported` instead of silently failing. |
| `vision.py` | Change detection on thumbnails (LaunchPal-derived). OpenCV rectangle detection. Tesseract OCR, run region by region within a budget. Text lines and elements (buttons, fields, checkboxes) with confidence. |
| `a11y.py` | AT-SPI tree walk, actions and text entry. Preferred over vision when the application exposes it. |
| `observe.py` | Fuses the accessibility tree and vision into a `ScreenState` with provenance per element. |
| `workflow.py` | Workflow model and the LaunchPal guide parser (see below). |
| `gui_agent.py` | The closed loop, below. |
| `session.py` | Session worker. Polls `gui.next`, runs the workflow, reports each step with `gui.report`, publishes capabilities and a preview (`desktop.publish`), draws a target ring (X11), and writes `events.jsonl` (0600). Honours the stop file, the emergency stop and pause before every action. |

The GUI agent's closed loop is:

1. **Observe** the screen.
2. **Identify the screen**: a Bayesian posterior over the workflow's screens plus "other",
   with a transition prior from the last action.
3. **Handle interruptions** with dialog policies. When the state is unclear (loading, window
   not in front, application not running), it waits, focuses or launches, choosing by
   expected utility.
4. **Score allowed actions** by EU = P(screen) × P(target located) × reliability(method)
   − harm × P(wrong screen).
5. **Act**: through the accessibility action when the application offers one, otherwise
   with synthetic input at the located element.
6. **Observe the change** and verify the next screen.
7. **Adapt**: a failed method is excluded and another tried. Reliability is learned in
   memory, which stores no screenshots.

Safety properties:

* Screen text is matched against workflow phrases only. Instruction-like text is reported
  as a finding (`instruction_text_on_screen_ignored`) and never acted on.
* Targets in `forbidden` are never pressed.
* Secret parameters are typed, never logged, and blanked in the helper once the task ends.

### Graphical workflows

A workflow is a file named `<id>.workflow.json`. It is looked for in
`/etc/kinora-operator/workflows` and then `/usr/share/kinora-operator/workflows`. A
LaunchPal-format setup guide, `<id>.md`, is also accepted and parsed into the same model;
LaunchPal attribution is in `tests/fixtures/launchpal/README.md`. The workflow model is:

```json
{"id": "...", "title": "...", "window": "...", "app": "<.desktop id to launch if no window>",
 "params": {"name": {"secret": false}},
 "forbidden": ["Erase", "Format"],
 "dialogs": [{"match": ["Update available"], "respond": "Remind me later"}],
 "screens": [{"id": "welcome", "evidence": ["Welcome to"], "absent": [],
              "actions": [{"type": "click", "target": {"label": "Next", "kind": "button"}}],
              "next": ["license"], "success": false, "failure": false}]}
```

Action types are `click`, `double_click`, `type` and `set_text` (with `{param}` substitution),
`key`, `scroll`, `wait`, `launch` and `activate`. A workflow needs at least one success screen. A GUI objective goes through these steps:

1. The admin submits a `gui_workflow` objective.
2. The agent's `g_gui` goal calls `gui.enqueue`.
3. The session worker picks the task up with `gui.next`, runs it, and reports each step
   with `gui.report`.
4. The goal verifies the outcome, or escalates if the task blocked.

### Control Centre (0.5)

The header gains **PAUSE AUTONOMY**. The window has twelve tabs: Overview, Intelligence,
Visual Operation, Maintenance, Objectives, Health, Operations, Diagnostics, Services,
History, Security and Permissions. Each new tab reads real backend state:

* **Intelligence**: a structured objective form that calls `admin.submit_objective`. The
  objective tree comes from `objectives.list`. Plan, findings, decisions (labelled
  heuristic), actions and cancel all come from the objective's own record.
* **Visual Operation**: a real screen capture with recognised elements, *Live* (re-reads
  only when the screen changes), *Stop desktop task*, *Take over* (pause), *Hand back*,
  session capabilities (from `session.json`), and action history and target ring (from
  `events.jsonl`).
* **Maintenance**: managed applications with Deploy, Diagnose, Restore and Start-at-boot
  buttons (each submits an objective), registering an application
  (`admin.set_applications`), and health, failures, updates and resource warnings.
* **Permissions**: autonomy-profile radios, plus the capability grants including
  `configure_services`, `manage_apps`, `gui_control` and `network_config`.

Screenshots are in `docs/images/control-centre-*.png`.

## 0.6: general-purpose engineering intelligence

0.6 keeps every 0.5 process and boundary, and the helper's verb catalogue is unchanged. The additions sit on the unprivileged side, where the engine can now handle work nobody authored a method for:

- **Plain-language objectives.** The `general` objective kind runs an instruction through `mind/comprehend.py`. Ambiguity becomes clarification questions, and a protected operation is refused. Each step becomes an ordinary objective, a validated skill, a helper verb, the code engine or a read-only query. All of it passes through `GuardedBroker`, which applies the instruction's own constraints, before reaching the helper.
- **Deep investigation.** When the 0.5 fault model would escalate, or is unsure about a novel failure, the agent asks `Mind`. Mind tests hypotheses from knowledge, causal parents, structure and experience with read-only probes chosen by information gain. It acts only on a confirmed hypothesis, through a validated low-risk skill, and within the 0.5 recovery budget.
- **Learning.** Investigations, recoveries and objective traces become scrubbed episodes. Successful traces become draft skills, which are validated in an isolated helper before use. Outcomes feed a calibrator.
- **Software engineering.** `mind/code.py` repairs projects in a resource-limited sandbox copy and accepts edits only on test improvement with no regressions. The owner runs it with `kinora-operator code`, because the agent cannot see home directories.
- **Machines.** `fleet.py` manages several authorised machines over SSH with pinned host keys. On each member, a forced command allows a short verb list, and that member's own helper still decides.
- **Unfamiliar GUIs.** `desktop/explore.py` maps an application by safe navigation clicks and derives a workflow that the 0.5 GUI agent runs.

See [MIND.md](MIND.md) for the module table, the decision path and the stated limits, and [../benchmarks/README.md](../benchmarks/README.md) for the measured comparison with 0.5.


## 0.7: signed automatic updates

```
 timer (6 h) ──► kinora-operator-update@auto ─┐        Control Centre ──► helper (admin verbs) ──► systemctl start
                                               ▼                                                   kinora-operator-update@apply|check|rollback|install-from
                     updater.py (root, own unit; compiled once at start)
                     verify ─► stage ─► keep rollback package + snapshot ─► apt/dpkg ─► health ─► (rollback)
                                                                     │ restarts
                                                                     ▼
                                                    helper, agent   (managed apps' units/containers untouched)
```

* **Trust:** the owner's Ed25519 key. Its private half is a GitHub secret. Its public half is built
  into every package (`/usr/share/kinora-operator/release-keys`). The owner can add more keys in
  `/etc/kinora-operator/release-keys`.
* **Authority:** the agent has no update verbs. Updates come from the root timer, under the
  owner's `update.json` (`automatic_checks`, `unattended`, `channel`, `source`), or from an
  administrator. The emergency stop blocks installs and rollbacks.
* **State:** `/var/lib/kinora-operator/updates/`:
  * `status.json` (0644, no secrets);
  * `staged/`, `packages/` and `snapshots/` (0700; snapshots 0600).
* **Health:** the package state, the helper's answer, the agent's reported version, managed
  apps still running, credentials and settings byte-identical, and no learned rows lost.
* **Restarts:** the package restarts the helper and agent. The Control Centre and the session
  worker re-exec themselves when the installed version changes; the worker only between tasks.
* **Setup package:** carries a signed release and the updater. It runs the same transaction from a
  transient unit once the package lock is free, then removes itself.
