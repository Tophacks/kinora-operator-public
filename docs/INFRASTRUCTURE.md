# Infrastructure maintenance

Operator can keep the services of a machine, and of a small fleet, running: it observes them continuously, finds out why
one fails, repairs it when that is authorised and can help, and otherwise tells the owner what to do.

It does nothing until the owner lists services in a file that only root can change.

## Authorise it

```bash
sudo kinora-operator infra discover --propose     # what runs here, as entries you can copy; nothing is authorised
sudoedit /etc/kinora-operator/infrastructure.json
sudo kinora-operator infra check                  # is the file valid and trusted
sudo kinora-operator infra baseline               # record the present configuration as correct
kinora-operator infra status
```

```json
{"services": [
  {"name": "db",  "unit": "db.service", "checks": [{"type": "tcp", "port": 5432}], "recover": ["restart", "start"]},
  {"name": "api", "unit": "api.service", "depends_on": ["db"], "recover": ["restart", "start"], "slo": 0.995,
   "checks": [{"type": "http", "url": "http://127.0.0.1:8080/health", "contains": "ok"}],
   "config": ["/etc/api/config.json"], "data": ["/var/lib/api"],
   "backups": [{"path": "/var/backups/api", "pattern": "*.tar.gz", "max_age_h": 26}]},
  {"name": "cache", "kind": "container", "unit": "redis"}
]}
```

| Kind | Actions `recover` may contain |
|---|---|
| `systemd`, `container` | `restart`, `start` |
| `native` (applications Operator deployed) | `restart`, `start`, `rollback` |
| `compose` | `restart` |
| `windows` | `restart`, `start`: proposed only, see below |
| `external` | none; it is watched and its network path is diagnosed |

`cache` has no `recover`, so it is only watched. A file that someone other than root could change authorises nothing.
Listing an action is necessary, not sufficient: the root helper still applies its own unit allowlist
(`permissions.json`), capabilities, container label, emergency stop and audit log. **The helper was not changed for this.**
An application that is also in `applications.json` is repaired by this loop if it has a `recover` list here, and by the
older agent otherwise, never by both.

## What it does with a failure

1. **Confirm.** Two failed observations in a row, or the service manager reporting a failure. Not knowing is not a failure.
2. **Diagnose** (`infra/rca.py`). Explanations outside the service come first: stopped on purpose, dependency down, bad
   release, full disk, port taken, broken configuration. A restart cannot fix those.
3. **Decide.**

   | Cause | Response |
   |---|---|
   | crash, hang, wrong answers, killed for memory | start or restart |
   | failing since a new release | roll back, if authorised |
   | dependency down | repair the dependency, then give this one 10 s to recover by itself |
   | configuration error, full disk, port conflict, missing program, permissions, crash loop | tell the owner; after the correction has been stable for 10 s, start it once |
   | stopped without an error | leave it stopped |

4. **Act, one action per round,** after looking at the service once more. Repeated actions are spaced 10, 30, 90 s apart,
   limited to 3 per hour, and end after two that did not help. These limits survive a restart of the agent.
5. **Verify.** An action counts only when the service answers again.

## Commands

| `kinora-operator infra …` | |
|---|---|
| `status`, `report` | state, what needs you; availability, error budget, detection and recovery times |
| `diagnose` | CPU, memory, storage and network, with what is wrong and which process causes it |
| `baseline`, `drift` | record / compare configuration files, unit files and container settings (hashes only, never content) |
| `backups` | age, size, checksum, integrity, and a restore into a scratch folder |
| `deploy NAME` | checks space, dependencies and backups; deploys; watches the release for 20 s; rolls back if it fails |
| `discover` | services, listeners, containers and what connects to what |

Only the owner starts a deployment. The loop itself never deploys, deletes data, edits configuration or restores a backup.
A backup that could not be checked is reported as unverified, not as good.

## Several machines

Every member repairs itself. `kinora-operator fleet watch` handles what a member cannot: its own loss. `fleet plan` shows
where applications fit by memory, disk, port, architecture and load. An application is moved only if `fleet.json` allows it:

```json
{"members": [{"name": "pi-1", "address": "...", "host_key": "..."}, {"name": "pi-2", "address": "...", "host_key": "..."}],
 "applications": {"shop": {"members": ["pi-1"], "failover": true, "requirements": {"mem_mib": 200, "port": 8080}}}}
```

If more than half of the members stop answering, nothing is moved, because the coordinator itself may be cut off. A
member that cannot be reached may still be running its copy; Operator cannot tell, so do not set `failover` for
applications that must never run twice. It reports when both copies are up. Data is not moved.

## Windows

`kinora-operator infra watch` observes Windows services, tells a crash from a deliberate stop, and diagnoses. It does
**not** repair by itself: on Windows each administrator operation needs the owner's approval and a UAC prompt, and an
unattended restart would bypass both. It says what to approve.

## Demonstration

```bash
sudo python3 -m benchmarks.infra.demo                # needs Docker; about 10 minutes; touches only containers it creates
sudo python3 -m benchmarks.infra.demo --power-cut    # also cuts the power during updates of Operator; about 10 minutes more
```

It breaks real things on disposable machines and stops with an error if the outcome is not the expected one. Whether a
service answers is checked from outside Operator, and repairs are read from the audit log. The 12 steps: discovery without
authorisation, authorisation, crash, dependency crash, broken configuration, deliberate stop, emergency stop, repair limit,
bad release, damaged backup, processor overload, loss of a machine. Last result, 12 of 12 passed:
`benchmarks/results/infra-demo-linux.json`. The interrupted updates were tested separately, with the same script that
`--power-cut` starts: see [TEST_RESULTS.md](TEST_RESULTS.md).

## Measured

Faults injected on disposable systemd machines (Ubuntu 24.04 containers, x86_64, 4 CPUs), one service chain
web → api → db, 100 s per run, checks every 5 s. Availability is that of `web`, probed every 0.5 s by the test itself;
interventions are read from the audit log. The new loop ran 3 times per scenario, the others once. Raw summary:
`benchmarks/results/infra-linux.json`; method: `benchmarks/infra/run.py`.

| | No operator | Simple watchdog¹ | Agent before this work | This loop |
|---|---|---|---|---|
| Repairable faults² repaired | 0 of 6 | 6 of 6 | 6 of 6 | **18 of 18** |
| Detection, median / worst | – | not recorded | 8.8 / 14.0 s | **4.5 / 11.7 s** |
| Recovery, median / worst | – | 10.0 / 14.2 s | 24.0 / 43.7 s | **7.2** / 15.0 s |
| Availability during those runs | 0.5 % | 91.0 % | 78.5 % | **92.7 %** |
| Faults the owner must fix³: running again afterwards | 1 of 3 | 3 of 3 | 1 of 3 | **9 of 9** |
| … time from the correction to recovery, median | – | **5.6 s** | – | 14.6 s |
| Unnecessary interventions | 0 | 37 of 46 (80 %) | 3 of 10 (30 %) | **6 of 33 (18 %)** |
| Runs to leave alone⁴ in which it acted | 0 of 5 | 1 of 5 | 0 of 6 | **0 of 18** |
| Right cause named | – | – | not recorded | 24 of 27 |
| CPU, median / worst run, of one core | – | 0.45 / 0.53 % | **0.36** / 0.59 % | 0.52 / 0.82 % |
| Memory, highest⁵ | – | **23 MiB** | 57 MiB | 54 MiB |

¹ Restarts whatever fails two checks 5 s apart. ² Crash, hang, wrong answers, memory kill, dependency crash, two crashes
at once. ³ Broken configuration, taken port, full disk; corrected after 50 s. ⁴ Deliberate stop, 3 s pause, a service that
restarts itself, harmless configuration change, emergency stop, no fault. ⁵ Peak
resident memory of agent and helper together (about 30 + 23 MiB); short commands they start count for CPU, not for memory.

Where it is weak:

* **All 6 unnecessary interventions are the same case.** A service is killed after its configuration was broken or its
  port taken. The first start attempt is what reveals the reason, and it fails.
* **After the owner's correction it is slower than the watchdog**, which simply retries all the time. Operator waits until
  the correction has been stable for 10 s. With two crashes at once it is slower too, because it repairs the dependency first.
* **It uses more CPU than the alternatives,** though about half a percent of one core on this machine.
* The 3 wrong causes are memory kills called crashes (cgroup v1, see Limits).
* These are few, chosen faults on idle machines. They show how it behaves, not how available a real service will be.

Also run on real components (`KINORA_INFRA_E2E=1`, `tests/infra/test_real.py`):

* **Docker:** crash, hang and memory kill repaired; a stopped container left stopped; one without Operator's label refused.
* **Deployment:** two bad releases rolled back during validation, and one put in place past it rolled back by the loop.
* **Failover over SSH:** an application moved when its machine stopped. It took 5 s with rounds back to back. `fleet watch`
  needs several missed rounds, 30 s apart by default, so expect one to two minutes.

## Limits

* All measurements are from x86_64 containers with systemd or Docker. Nothing here has run on a Raspberry Pi.
* The Windows observer is tested on recorded `sc` output. The test with a real service
  (`KINORA_WINDOWS_SERVICE_E2E=1`, `tests/windows/test_windows_real.py`) has **not been run yet**.
* Of the resource findings, only processor overload was tested under real load. Memory, network and disk throughput are
  tested on recorded samples: the test machines share one kernel.
* On cgroup v1, systemd does not say that a service was killed for memory. Operator then reports a crash. It restarts it
  either way, but the advice to raise the limit is missing.
* A container that exits by signal counts as stopped on purpose unless memory explains it, because Docker reports
  `docker stop` and `docker kill` the same way. A container killed by hand is therefore not started again.
* `ProtectHome` hides `/home` from the agent. Backups and data folders there cannot be checked.
* Thresholds and rules are engineering judgement, not learned.
