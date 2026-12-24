# Kinora Operator 0.12.0-preview.1 for Windows x64

Demonstration release, 24 December 2026. It is a preview for guided demonstrations, not for production work. The exact commit is in
`COMMIT.txt` and `build-record.json` of the release package.

## What is in it

| Part | In this release |
|---|---|
| Control Centre | New **Start** page with first steps and the prepared repair. Infrastructure, Security and Activity log pages. Emergency stop on every page (Ctrl+Shift+X) |
| Autonomous engineering | Objectives become a plan with checks. A repair is written only if the evidence decides it; anything else is saved as a proposal. A change that does not help is taken back |
| Diagnosis engine | Model 0.2.0. Newer models are experiments and are not in the installer |
| Planning and memory | Plans continue after a restart. What was learned can be viewed and forgotten |
| Infrastructure | Reads the state of this computer and proposes. It changes nothing by itself |
| Cybersecurity | Checks a pasted configuration, and shows a labelled example incident. Containment is off |
| Computer operation and research | Screen control and web research, each behind its own permission |
| Models | Detects local models; downloads need your approval |
| Updates and rollback | Signed updates only. The previous installer is kept for going back. See the limitations |
| Setup | New wizard with a check of the computer. Python and a test runner are included |

## Off until you allow it

Screen control, web research, installing programs, language models, automatic installation of updates, security containment. Changes to
the network, security settings, credentials or anything destructive always ask.

## Known limitations

**Check these before the demonstration**

- **Not yet run on real Windows.** It was built and tested on Linux with Wine, a Windows compatibility layer. The app's own window (WebView2),
  SmartScreen, screen control and the end-to-end update test have not been checked. Rehearse on the demonstration computer.
- **The installer has no publisher certificate.** Windows warns when it is opened, and company computers may block it.
- **Updates cannot be delivered yet.** There is no release key, so Operator refuses every update.

**Safety**

- **Project code runs with your user rights.** It can read your files and write outside the project. An isolation component exists but is not
  connected. Use it only on code you trust.
- A few "do not" sentences are misread. "Under no circumstances restart the blog" is understood as a request to restart it.

**Ability**

- It repairs few unfamiliar faults: 0 of 83 in the harder independent test, and 35 of 83 in a test its developers already knew. 7 of 42 claims of success were
  wrong. Check every repair.
- Asked for a read-only audit, it can say that tests fail without saying which line is wrong.
- Docker, services and restarts were not tested on Windows.
