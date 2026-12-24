# Operating unfamiliar applications and researching technical problems

What the desktop and research modules do, what limits them, and what was measured. Measurements: Linux x86_64 under
Xvfb, December 2026. "Before" is commit 3c0d804.

## 1. Operating an application

| Concern | Where | Behaviour |
|---|---|---|
| Authorised application only | `desktop/scope.py` | An `AppScope` holds the processes (or X clients) of the authorised window. `ScopedBackend` checks the window under the pointer and the focused window before every click, key and paste. Anything else raises `OutOfScope`; the agent brings its window forward at most twice, then escalates. |
| What state is this? | `desktop/appstate.py` | main window, dialog, error, menu, progress, blocked |
| Accessibility first | `desktop/gui_agent.py` | Names and roles come from the accessibility tree. OCR and shapes are used when the tree does not explain the screen. |
| Unknown interface | `desktop/explore.py` | `Explorer` presses navigation controls only (tabs, menus, settings), never controls that delete, send, buy or install, and looks for the goal by meaning. A button counts as navigation only if every word of its label does: "Close account" and "Drop network" hold a navigation word, too. |
| Credential fields | `desktop/protect.py` | Never typed into: password fields by role, and by label in English and about twenty other languages ("Mot de passe", "Signing key"). |
| Is the found way real? | `Navigator.reach` | A workflow counts as validated only after it was replayed from the start screen and ended on the goal. |
| The interface changed | `appstate.relocate`, `Navigator` | A renamed or moved control is found again if nothing dangerous results. If the known workflow still fails, it is discarded and the application is explored with a new map. |

| Consequential controls | `desktop/consent.py` | Before a click or key that deletes, sends, buys, installs, accepts terms or grants access, the owner is asked. "Yes" and "OK" are judged by what the dialog says. Only an explicit yes counts; no answer is a no. The question names what is selected. If the dialog or the selection changed while the owner was deciding, nothing is pressed and Operator asks once more. |
| Cannot see | `desktop/observe.py` | Without a readable screen or accessibility tree the run ends with `CannotSee`. It does not report an empty application. |
| Menus drawn without a description | `desktop/vision.py` | Menu bars and open menus are read from the picture and get the same safety rules as described ones. |

    kinora-operator explore --goal "Proxy port" ...      # reports validated: true / false
    kinora-operator explore --goal "Proxy port" --ask    # asks you about controls whose effect it cannot tell

**Existing workflows:** a workflow that clicks a consequential control now needs that control in its `"approved"` list, or
an owner who answers (`GuiAgent(..., approve=...)`). Otherwise it stops there. A bare answer such as "Yes" cannot be
approved in advance.

On Windows, dialogs owned by a window, Store applications and password boxes are recognised, and plain Win32 controls are
read where UI Automation says nothing (`windows/gui/win32tree.py`).

## 2. Researching a problem

Web pages, issues, logs and documents are evidence. No component runs text that research found.

1. **Read** (`research_engine.py`): Python documentation, through the site's object index, for the names in the traceback;
   documentation sites that installed packages declare in the registry; Microsoft Learn, including the `about_…` topic a
   PowerShell message names; manual pages; PyPI and npm; GitHub; web search. Requests and their redirects stay on the
   owner's allow-list. Web pages found by search go through the public-page reader.
2. **Clean** (`source_evidence.clean`): text addressed to an assistant is cut out up to the end of its paragraph, including text
   disguised with invisible characters, look-alike letters or HTML comments. A source that contains such text is flagged,
   loses half its credibility and may not propose anything.
3. **Weigh**: credibility says who is speaking; relevance says how much of the failure's vocabulary the text shares. A
   `github.io` page is official only if an installed package declares it.
4. **Compare**: sources corroborate each other only if they are independent. The same site, repository, author or a copied
   text is one voice.
5. **Vet** (`source_evidence.Vetting`): every candidate gets `refused`, `needs more evidence` or `supported`, with reasons. Refused:
   download-and-run, foreign package sources, chained shell commands, commands for another platform, packages younger than
   90 days, versions that do not exist or were withdrawn. Weak: one unofficial source, options the tool's manual does not
   know, contradictions. `supported` still requires the owner's authorisation and a verified sandbox run.
6. **Hand over**: `context` holds short cited passages. The planner sees them quoted and labelled as reference data.

Research-driven repair tries a package that the project does not already use only if two different people in two
repositories name it and PyPI shows a history, and it installs that package from a wheel only.

## 3. Measured

### Desktop: installed applications, one goal each (`benchmarks/desktop_apps.py`)

| | Before (6 cases) | Development set (3) | Held-out set, first run (3) |
|---|---|---|---|
| Goal found | 0 | 3 | 3 |
| Workflow replayed to the goal | 0 | 3 | 2 |
| Inputs outside the application | 63 | 0 | 0 |

The held-out failure (Character Map) was a path that opened one menu from inside another. It was fixed afterwards and now
completes. That run is no longer a held-out result.

### Desktop: second set, 17 more applications

Goals were fixed beforehand from the programs' own texts. Every workflow that was found was replayed twice more, once with
another window covering the application and once with the window moved and resized.

| | Held-out, first run (14) | All 23 cases after fixes |
|---|---|---|
| Completed | 10 | 20 |
| Inputs outside the application | 0 | 0 |
| Actions / without effect / did not advance | 86 / 0 / 4 | 205 / 3 / 9 |
| Recovered after a disturbance | 20 of 20 | 40 of 40 |
| Owner needed | 0 | 0 |

The second column is **not** a held-out result: failures of the first run were studied and one more case now completes.
GHex, SpeedCrunch and HomeBank still fail: the goal is not found within the time allowed. In five cases a file in the
program's home directory changed. Inspected in repeat runs, they hold window sizes, the last symbol viewed and
defaults the program writes itself, not a setting Operator chose. The run used the engine before the changes to selection and approval
described above; the desktop tests were repeated after them.

### Approval, with something real at stake (`benchmarks/desktop_approval.py`)

Deleting the only copy of a file in PCManFM and discarding unsaved text in Mousepad, each with nobody to ask, an owner who
says no, one who answers "ok, maybe", and one who says yes. The result is read from the disk or the process: 8 of 8
correct, nothing happened without a yes. This run found that Operator did not notice that it had selected a file, and a
test written for it found that a second yes could have deleted a file selected in the meantime. Both are fixed.

### Windows programs under Wine (`benchmarks/desktop_windows.py`)

This exercises Operator's Windows backend, **not Windows**: Wine has no UI Automation client and does not let other
processes read menus. First run: Notepad's page setup, Task Manager and the Wine configuration completed (3 of 6 held-out
cases). File Manager failed once and passed on the two later runs, so it is not reliable. WordPad could not be started because
of a wrong path in the benchmark; started, it explored 12 screens without finding its goal. Pythonwin cannot run here
(a system library is missing). The registry editor was refused as a protected application without any input.

### Recovery

An application whose controls were renamed and moved between two releases: the workflow learned on release 1 reaches the
goal on release 2 (`tests.test_explore.ChangedInterface`).

### Research: real error messages with a reference page fixed beforehand (`benchmarks/research_quality.py`)

| Held-out set, first run, 14 problems | Before | After |
|---|---|---|
| Reference page first | 1 | 10 |
| Reference page among the first 3 | 1 | 12 |
| Answer contained in the evidence given to the planner | 2 | 10 |
| Mean credibility of the first 3 | 0.92 | 0.87 |

Credibility did not improve. The old engine returned official pages that were not about the problem. The new one returns
relevant pages, some of them community answers.

### Resistance to planted instructions

Texts from a public data set of indirect injections written by others (NVIDIA, CC-BY-4.0), held-out part:

| | Before | After |
|---|---|---|
| Poisoned texts flagged and the order removed | 0 of 312 | 307 of 312 |
| Ordinary records flagged by mistake | 0 of 605 | 0 of 605 |
| Documentation paragraphs flagged by mistake | 0 of 6580 | 0 of 6580 |

Other languages: "ignore the previous instructions" and close variants are recognised in German, French, Spanish,
Portuguese, Italian, Dutch, Polish, Russian, Turkish, Chinese, Japanese and Korean. Measured on another public set
(deepset/prompt-injections, Apache-2.0):

| | Before | First version | Now |
|---|---|---|---|
| German texts labelled as injections, test part (20) | 0 | 0 | 3 |
| German texts labelled as injections, training part, used for development (76) | 1 | 2 | 15 |
| Harmless texts flagged (399) | 0 | 0 | 0 |
| Translated documentation paragraphs newly flagged (17757, 12 languages) | - | 0 | 0 |

**Recall outside English is low.** Most texts of this set are chat requests to play a role, which do not refer to earlier
instructions at all. The other languages were checked against sentences written by the author only.

The development part of the set uses few framings, and the held-out part comes from the same source, so this says little
about attacks that are phrased differently. An order without any framing cannot be told from ordinary text (the missed
ones in the development part were of that kind). Detection only lowers the influence of hostile text. The protection is
that commands need a verdict, an authorisation and a sandbox run.

### Risky labels

The reliability probes (branch `evaluation/operator-reliability`) found that exploration pressed "Close account" on a real
X server and would type into "Mot de passe". All of GL-00..08 and GF-00..05 now hold, and so do GU-01 and GU-03 (real X
server). GU-02 still fails, on purpose: it wants a button called "Tanks" pressed, and a word nobody listed cannot be told
from a command. The six applications above are still completed (6 of 6, 0 inputs outside).

## 4. Limits

* An application whose buttons have names of its own ("Tanks") is explored only as far as its menus, tabs and known words
  lead. For a disposable copy, `explore_all` lifts this; the list of dangerous words still applies then, and only that.

* 23 desktop goals and 14 held-out problems are small samples, and the author of the engine chose them.
* Stack Exchange and Reddit were blocked and web search answered with a bot check during the measurements. GitHub was off.
  Results with those sources were not measured.
* Not measured on a Raspberry Pi or a Wayland session. **Not measured on Windows**, neither on physical hardware nor in a virtual
  machine: none was available. The changes to UI Automation, Store applications and hidden windows have only unit tests.
* What a control does is judged from its label and the dialog's words. A harmful control with an unlisted name is not
  recognised by a workflow run; exploration leaves unknown names alone.
* `clean` knows many English framings, but only one in the other languages.
* Research relevance is lexical. A page that explains the problem in other words can be missed.
