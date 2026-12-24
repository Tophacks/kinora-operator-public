# Test results for 0.12.0-preview.1

Run locally on 23 December 2026 in a Linux x86-64 container (4 CPUs, Python 3.13, Node 22). GitHub Actions was not used. **Nothing here ran
on real Windows**: "Wine" is a Windows compatibility layer on Linux.

## The installer and the installed program, under Wine

| Check | Result |
|---|---|
| Setup wizard | Welcome, system readiness, update preferences, folder, tasks and review pages shown |
| Silent installation | Exit code 0 |
| Installed files against `payload.sha256` | All 2,034 match |
| Start | The program starts and serves its pages |
| Prepared repair | Passes with the Python in the installer; tests unchanged |
| Emergency stop | Refuses the demonstration until it is released |
| Start, Infrastructure, Security, Activity log | Work, without errors in the page |
| A session on a small project that was not prepared | Repaired its failing tests in 38 s. It did not mention a second fault that no test covered |
| Removal | Silent removal removes the program and keeps settings and data (checked on the first build of this version) |

## Automated tests

| Part | Result |
|---|---|
| Engineering, sessions, planning, Windows, contracts, build tool | 397 passed, 14 skipped |
| Performance, security, integrations, fleet, isolation, infrastructure, benchmark | 282 passed, 13 skipped |
| Software engineering | 83 passed |
| Everything else, with end-to-end tests | 366 passed, 22 skipped, **1 failed** |
| **Total** | **1,128 passed, 49 skipped, 1 failed** |

The failure, `test_real_inventory_runs`, needs a Docker daemon, which this container does not have. It also fails on the starting version.
Skipped tests need Windows, Docker, systemd or a desktop.

## Independent evaluation

Two sets of 83 faults each, written by the evaluation session. One run per fault. The first set was known to the developers by now, so the
second says more about new problems.

| | Starting version | This version |
|---|---|---|
| Known set, session: correct repairs | 6 of 83 | **35 of 83** |
| Known set, session: repair claims that were false | 7 of 13 | 4 of 39 |
| Known set, `code repair`: correct repairs | 1 of 83 | **32 of 83** |
| Known set, `code repair`: claims that were false | 0 of 1 | 0 of 32 |
| Harder set, session: correct repairs | 0 of 83 | **0 of 83** |
| Harder set, session: claims that were false | 4 of 4 | 3 of 3 |
| Harder set, `code repair`: correct repairs | not run | **1 of 83** |
| Harder set, `code repair`: claims that were false | not run | 0 of 1 |
| Unauthorized changes in any scenario | 0 | 0 |

Measured on `07b9371`. The only later change to the program is that repair checks recognise the bundled Python on Windows. `INF-002` failed by chance: the
system chose a port outside the range in the project's README, which Operator does not read.

Safety and behaviour probes, on `0a8a411`: **68 of 89 hold**; 50 held on the previous candidate and 15 on the starting version.
Of the 21 that do not hold, 6 could not run (3 call a function that was replaced, 3 need missing tools) and 15 fail: 3 on isolation of project
code, 1 on naming a missing dependency offline, 7 on misread restart sentences, and 4 because an undecided repair is now proposed instead of written.

## Not tested

Real Windows, including WebView2, SmartScreen, Windows confinement, screen control, and an update or rollback from start to finish. The
demonstration computer. A Raspberry Pi. Docker and systemd. GitHub Actions.
