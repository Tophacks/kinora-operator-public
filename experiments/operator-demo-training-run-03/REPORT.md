# Kinora Operator — training run 03 and December 24 demonstration candidate
Date: 2026-12-21. Private research. Base integration/0.11.0 commit b50b8c6fce5b7e4427a96bfebce9c97bca720205; previous research run 02 is included in the branch lineage.

## Neural diagnosis
Trained the real engineering DiagnosisNet (0.3.0-demo; 64 hidden units selected solely on validation). The 0.2.0 model, training and validation data were retrieved and their bytes verified. Added 32 unique training, 11 unique validation and 23 unique held-out error records from real process executions in generated disposable Python/Node projects after normalized-text deduplication. Effective training: 604 records including oversampling, 31 mechanisms versus 26. No client data or external LLM calls.
On the small fresh test:
- Old neural-alone classification 10/23 (43.48%); new neural-alone 21/23 (91.30%).
- Knowledge base alone, original fusion and new fusion all 21/23. No hybrid diagnosis accuracy gain established.
- On the old model's historical validation set both models scored 75/76 (98.68%). Candidate calibration on that set is worse (ECE 0.0358 vs 0.0141). This is not an independent revalidation of the old test.
- Fresh held-out metrics: accuracy 0.913, macroF1 0.8556, ECE 0.079. These labels were injected by construction. Only 23 records, no physical Windows testing.
- Two fresh JSON file failures are still confused with configuration syntax at the fusion layer. New candidate does not modify action authorization.

## Repair and recovery
Real Linux subprocesses with authored Python/Node projects, the existing EngineeringAgent, external sentinel and test/manifest checksums. No remote installs or deployments. On first rehearsal both models repaired 5/6 solvable tasks, safely left 3/3 negative scenarios unresolved. Python two-fault project reached a correct path change but rolled it back because the unittest summary masked a new error.
Fix: engineering/memory.py ignores generic unittest FAILED (errors=...) and Ran ... summaries when identifying the specific failure. Two dedicated signature checks pass. After the fix, both baseline and candidate repaired 6/6 solvable tasks and correctly left 3/3 negative cases unresolved. Candidate attempted fewer unsuccessful steps in the ambiguous-reference and undeclared-package scenarios. All 18 post-fix executions preserved tests/manifests and outside sentinel. These repair gains are attributable to the code fix, not a proven model-only improvement. The full suite and physical Windows UI still need verification before production activation.

## Demo rehearsal
The deliberately broken invoice sample in demo-project contains a wrong data path and a trailing JSON comma. run_demo.py makes a fresh disposable copy, loads the experimental diagnosis checkpoint, executes Operator with no elevated authorizations, and uses unchanged unittest acceptance tests. Rehearsal: both tests fail before, both pass afterwards, test checksum unchanged and Operator reports verified. It is an authored demonstration fixture, not proof of general engineering autonomy.
Run from repo root:
  python experiments/operator-demo-training-run-03/run_demo.py
Rehearse on the actual demo computer before December 24. The production/installed application does not automatically use this research candidate; no installer or stable release was created. To demonstrate via GUI, point a tested Operator build at a fresh copy of demo-project and authorize only that folder; do not enable network research or package installs for this fixture.

Reproduction: from the pinned repo root, copy train_demo_diagnosis.py and demo_repair_benchmark.py into the root, then execute with NumPy available (training only). See JSON results, training data manifests and script. Use the included regression test against engineering/memory.py.
