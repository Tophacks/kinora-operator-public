# Security defense

`kinora_operator/security_defense/` finds, explains and helps contain security incidents on systems an organization has
explicitly authorized. It is an engineering preview: **it has never run on a production system, and there are no
operational results.**

## Boundaries

| Rule | How it is enforced |
|---|---|
| Work only inside the approved scope | The owner signs a scope document off-box (Ed25519). Without a valid, current one nothing is ingested or done. Records from other hosts are counted, never stored. `*` and very wide ranges are refused. |
| Nothing disruptive without explicit authorization | Every containment action needs an approval signed by a person named in the scope, for that exact target, asset and duration. It works once and expires within an hour. Critical assets need two people. |
| Operator cannot approve itself | The package holds public keys only and contains no signing code. The requester cannot be the approver. |
| Containment can be undone | Five reversible actions exist. The previous state is journaled before the change and restored if applying or verifying fails, after a crash, or when the approved time ends. |
| Security controls are never weakened | No action loosens a control. Silencing a rule, or ending containment early, needs its own signed approval. Six rules can never be silenced. |
| Simulated and real results stay apart | Every event, incident, action and measurement carries `simulated`, `lab` or `operational`. Results take the least real label of their inputs and are never pooled. |
| Production containment stays off | The engine refuses it until a signed report, at most 30 days old, says that eight isolation checks were carried out and held (`containment.ISOLATION_CHECKS`). Whoever signs it may not also approve containment. No such report and no production backend exist today. Undoing containment never depends on the report. |

The emergency stop is a required argument of the containment engine and blocks every change, including automatic expiry.

## Modules

| Need | Module |
|---|---|
| Scope, approvals | `scope.py`, `authorization.py` |
| Ingestion and normalization (21 formats) | `normalize.py`, `ingest.py` |
| Advisory monitoring (OSV; PyPI, npm, Debian, Ubuntu) | `advisories.py` |
| Continuous monitoring | `monitor.py` |
| Detection | `detect.py`, `patterns.py` |
| False-positive reduction | `tuning.py` |
| Correlation, priority, investigation, life cycle | `incidents.py` |
| Ranking of vulnerabilities and weak settings (CISA KEV, EPSS, exposure, asset value, current attacks) | `risk.py` |
| Configuration assessment (sshd, sysctl, sudoers, containers, file modes) | `posture.py` |
| Evidence, incident and organization reports | `evidence.py`, `report.py` |
| Advice with risk assessment | `remediate.py` |
| Containment and recovery | `containment.py`, `lab.py` |
| Post-incident verification | `verification.py` |
| Existing platforms (OCSF, ECS, CEF out; file tail in) | `integrations.py` |
| Measurement | `metrics.py`, `benchmarks/security_defense.py`, `benchmarks/security_defense_public.py` |

Formats: auditd, auth-log, azure-ad-signin, cef, cloudtrail, ecs, evtx, gcp-audit, guardduty, iis, k8s-audit, leef, nginx
(also Apache combined), okta, suricata, syslog, sysmon, vpc-flow, wazuh,
windows-json (NXLog, Winlogbeat), zeek.

## Use

```bash
python -m kinora_operator.security_defense analyze auth-log=/var/log/auth.log --scope scope.json --owner-key owner.pem --evidence ./evidence --provenance operational --by "Your Name"
```

Follow logs until interrupted. Each new or growing incident is printed and written to `reports/`, next to
`organization.md`, which covers the whole organization and lists what could not be seen. A restart continues where it stopped:

```bash
python -m kinora_operator.security_defense watch auth-log=/var/log/auth.log --scope scope.json --owner-key owner.pem --evidence ./evidence --state ./state --reports ./reports --provenance operational --by "Your Name"
```

```bash
python -m kinora_operator.security_defense assess sshd=/etc/ssh/sshd_config
```

```bash
python -m kinora_operator.security_defense advisories requirements=requirements.txt --db osv-pypi-all.zip --state advisories.json
```

The command line only reads and reports. It cannot contain anything.

A scope document:

```json
{"version": 1, "org": "Example Org", "environment": "production",
 "assets": ["web-*", {"match": "db-01", "criticality": "critical"}, "10.20.0.0/16"],
 "exclude": ["web-legacy"], "protected": ["10.20.0.1", "breakglass"],
 "containment_ops": ["block_address"],
 "approvers": [{"id": "alice", "public_key": "-----BEGIN PUBLIC KEY-----\n...", "roles": ["contain", "release"]}],
 "valid_from": 1790000000, "valid_until": 1797776000}
```

`scope.scope_message(document)` gives the bytes the owner signs, and `authorization.approval_message(statement)` those an
approver signs. Sign on a machine Operator does not control:

```bash
openssl pkeyutl -sign -rawin -inkey owner.key -in message.bin -out signature.bin
```

## Results

First round on 2026-12-22, second round on 2026-12-23, in a Linux container. Files are in `benchmarks/results/security-defense-*.json`.
Intervals are 95 % Wilson intervals.

### Operational: not measured

### Second round: old version against new, on data neither had seen (simulated: replayed recordings)

Six public datasets, half of each kept back. The rules for this comparison were committed first, the new version was committed
(`eee0a77`) and then scored on the held-out half **once**. See [the protocol](SECURITY_DEFENSE_EVALUATION.md).

| Held-out data | Old (`946108b`) | New (`eee0a77`) | |
|---|---|---|---|
| Windows attack recordings found¹ | 13 of 53: 25 % (15–38 %) | **38 of 53: 72 % (58–82 %)** | better |
| ... with the publisher's tactic¹ | 4 of 53: 8 % | **22 of 53: 42 % (29–55 %)** | better |
| Web attacks found | 509 of 1,199: 42 % | **1,095 of 1,199: 91 % (90–93 %)** | better |
| Ordinary web requests flagged | 0 of 201 | 0 of 201 (0–2 %) | same |
| Attack payloads found | 4,779 of 10,000: 48 % | **8,689 of 10,000: 87 % (86–88 %)** | better |
| Harmless texts flagged | 21 of 10,000: 0.21 % | 34 of 10,000: 0.34 % | **worse** |
| Ordinary PowerShell files flagged | 1 of 5,000 | 1 of 5,000 | same |
| Attacked office host-days found | 1 of 2 | 2 of 2 | too few to say |
| Quiet office host-days flagged | 0 of 2 | 0 of 2 | too few to say |
| Network attack campaigns found | **7 of 11** (35–85 %) | 3 of 11 (10–57 %) | **worse** |
| Harmless network source-hours flagged | 141 of 428: 33 % (29–38 %) | **18 of 428: 4.2 % (3–7 %)** | better |

¹ Without credit for noticing that the person who made a recording had cleared the log. With it: 22 and 42 of 53.

**Network detection found fewer attacks.** The old version flagged a third of all harmless source-hours. Four of the five
botnet machines it "found" were only flagged by the port-scan rule that caused most of those false alarms. The new version missed
all five, because it ignored refused connections and measured the gaps inside bursts of retries. That is fixed in `e0f34e0`. On the same
days it then finds **6 of 11**, with the same 18 false alarms. This figure is **not independent**: the fix was made because of this data.
Attacks inside web traffic cannot be seen in connection records at all (3 of the 11).

Also keep in mind:

- All of this is recorded or collected data, mostly from laboratories. It does not predict accuracy in a real organization.
- "Found" on Windows means that something in the recording was reported. Many recordings share one attack framework, whose
  launcher is recognized whatever technique it is used for. The second row is the stricter figure.
- The Windows recordings contain attacks only, so there is no false-alarm rate for the new Windows rules except from 4 host-days
  and 5,000 script files. Expect tuning work in a real network.
- The author knew the network and office datasets in general terms from published write-ups.
- The held-out half is now used. The next comparison needs new data.

### Continuous monitoring

| | Result |
|---|---|
| Attack to report, live lab service, checked every 0.1 s (lab) | 20 of 20 reported; median 0.05 s, longest 0.10 s |
| Backlog of 100,000 web requests (simulated) | 4,300 per second on one core, 178 MiB at most, 20 of 20 attack sources, no ordinary one |

Detection alone, by data: 87,000 events/s (Windows) and about 10,000 (network), against 243,000 and 17,000 before. More rules cost
speed. An early version missed 1 of 5 lab attacks, because equal lines in two reads were taken for duplicates; that is fixed and tested.

### Recovery after containment (lab)

Each of the five actions was applied to a fresh lab in a container without network, then ended in four ways: on time, early, after the
process was killed halfway, and after a failed check. A separate observer checked the effect and the return to normal.

**100 of 100 recovered (96–100 %)**, 0.004 s median. A test key signed the approvals. The lab is one loopback service, so this shows
that the engine undoes what it did, not how a firewall or directory product behaves.

### Third-party labelled samples (simulated: replayed files)

[LogTriage security-log-samples](https://huggingface.co/datasets/logtriage/security-log-samples), CC BY 4.0, written
independently. One file counts as flagged if it opens an incident. "Blind" means that the code was committed before the
contents of those files were opened. File names and labels in the manifest had been seen.

| Run | Attacks flagged | Benign files flagged |
|---|---|---|
| Blind 1: 15 formats (commit `d9a59a5`) | 16 of 19 | 0 of 16 |
| Blind 2: 5 more formats (commit `54a554f`) | 7 of 8 | 0 of 5 |
| **Blind, combined** | **23 of 27: 85 % (68–94 %)** | **0 of 21 (0–16 %)** |
| After fixing the misses | 27 of 27 | 0 of 21 |

- The second-round version also gets 27 of 27 and 0 of 21, which only shows that nothing broke.
- Quote the blind row. The last row was tuned on these same files and only shows that the fixes work.
- Two of the 21 benign files prove nothing, because no line in them could be parsed: `syslog_normal.log` in blind 1 (fixed
  since) and `zeek_normal_http.log` (its rows have one more column than its header, so they are still refused). Without them
  it is 0 of 19 (0–17 %).
- The samples are short and clear-cut. 32 of the corpus's 52 formats are not supported.

### Generated scenarios (simulated)

Eight-hour days of background activity plus one behaviour: 14 kinds of attack and 10 kinds of harmless look-alike work, 10
seeds each. **The rules, the generator and the fixes have the same author**, so this shows what the design covers, not
field accuracy.

| | First run | Now, without reduction | Now, with reduction |
|---|---|---|---|
| Attacks found | 73 of 112 | 131 of 140 | 131 of 140 |
| Harmless days flagged | 32 of 80 | 30 of 100 | 0 of 100 |

The "first run" column is with reduction. The step to 0 depends on a reviewed clean day that already contains the backup
and update jobs. The remaining misses are beacons with irregular timing (1 of 10 found).

### End-to-end response (lab)

A synthetic client guesses a password on a loopback service. Operator detects it, is refused without approval, blocks the
address under a signed approval, restores access after the password reset and verifies the outcome.

| | Result |
|---|---|
| Runs closed and verified | 20 of 20 (84–100 %); the first version managed 0 of 5 |
| Median time, whole chain | 0.05 s (longest 0.06 s) |
| of which analysis | 0.002 s |
| of which containment, with its check | 0.010 s |

These are machine times. **A test key signed the approvals and no person investigated anything.** In a real incident those
two steps dominate, so real investigation and response times are unknown. One attack type was exercised end to end.

### Advisory matching (real data, made-up inventory)

48 pinned Python packages against the full OSV export (26,757 advisories), compared with PyPI's own answers: 406 of 406
found. Two more were found that PyPI does not list; both name the installed version in OSV. npm, Debian and Ubuntu
matching has unit tests only.

### Recorded SSH traffic (real log, unlabelled)

26,962 lines of the loghub OpenSSH log: every line parsed, all 12 addresses with 8 or more failures in 10 minutes flagged,
and no other. There are no labels, so this gives no accuracy. Speed: about 30,000 events/s to parse and 18,000 to detect.

### Reproduce

```bash
python -m benchmarks.security_defense scenarios --seeds 10 --first-seed 101
```

```bash
python -m benchmarks.security_defense lab --runs 20
```

```bash
python -m benchmarks.security_defense recovery --runs 5
```

```bash
python -m benchmarks.security_defense live --runs 20 --lines 100000
```

```bash
python -m benchmarks.security_defense fetch-corpus --dir corpus && python -m benchmarks.security_defense corpus --dir corpus
```

Tests:

```bash
python -m unittest tests.security_defense.test_authority tests.security_defense.test_analysis tests.security_defense.test_advisories tests.security_defense.test_rules tests.security_defense.test_monitoring
```

`.github/workflows/security-defense.yml` runs them on Python 3.9, 3.11 and 3.13 for `main`, `integration/**` and `release/**` and for pull requests into them when opened, not on development commits.

## Decisions for the integration owner

Nothing shared was changed. These points need an owner's decision:

1. **Production containment backend.** None exists, and the engine refuses one until isolation is verified. Decide who carries
   out and signs that test. It would implement `containment.Backend` through the privileged helper.
   All five actions map to classes in `autonomous/policy.py` `NEVER`, so they always need an individual approval; a test
   checks this.
2. **Two approval mechanisms.** The existing approvals trust the local owner session. These are signed per action by a named
   person. Decide whether to keep both or to show signed approvals in the Control Centre.
3. **Emergency stop.** Connect the helper's stop to the engine's `estop` argument.
4. **Trust anchor.** Decide how the owner's public key gets onto a host, for example like `packaging/release-keys`.
5. **Network.** There is no HTTP client here. Advisory downloads and SIEM delivery need a fetcher and a `send` function that
   follow the shared networking policy.
6. **Packaging.** The engine package copies every module, so this one would ship
   with the next build.

## Known limits

- Severities, confidences, risks and thresholds are authored heuristics, not calibrated probabilities.
- `watch` is one process on one host that follows files. It is not a cluster, has no installer or service unit and no web page.
- After a rotation it finishes the old file only if that is named `<file>.1` and not compressed.
- A record that arrives through two followed files counts twice. After a restart, windows longer than 6 hours start again.
- `analyze` holds its whole input in memory; use `watch` for large files.
- A beacon to a destination that 20 or more machines use is not reported, and regular update checks are.
- Web rules read the request line, user agent and referrer. Request bodies are not in access logs.
- Learned context trusts the person who reviewed the clean day. An intruder already present would be learned as normal.
- `EvidenceStore` detects edits, but someone who controls the whole directory can rebuild it. Keep the seal elsewhere.
- Old-style syslog has no year or time zone; UTC and the latest possible year are assumed.
- CVSS v4 vectors are not scored; the advisory's own severity word is used, otherwise `unknown`.
- Pure-Python Ed25519 is used to verify only, as in the updater.
