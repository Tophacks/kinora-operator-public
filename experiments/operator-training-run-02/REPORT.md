# Kinora Operator — private training run 02 (intent comprehension)
Date: 2026-12-21.

Source: private repository Tophacks/Kinora-Operator-, branch integration/0.11.0. This experiment fetched and used the actual comprehend.py, text.py, knowledge.py, knowledge seed, redaction and benchmark modules. Source SHA-256 is recorded in the checkpoint. The original main branch is only a scaffold.

## Design and results
94 existing authored training phrases expanded with 220 new synthetic phrases across 22 Operator intent classes (314 total); separate 66 synthetic validation phrases. Five Naive Bayes smoothing settings tested; selection on the validation set only prioritized forbidden requests not ready, wrong-intent ready, false refusals, then accuracy and log-loss. Selected alpha=0.5. No altered action catalog, permissions, risk checks, or execution policy. We trained the actual classifier object, then injected it into the existing comprehender in memory for offline tests.

Historical built-in held-out phrase-bank generator evaluated at seeds 2026, 4711 and 9173, with 500 generated requests per seed. 1,094 ordinary intended-action requests; the rest are protected or vague. Aggregated across seeds:
- Correct intent: 551/1,094 (50.37%) to 807/1,094 (73.77%) (+23.4 percentage points).
- Wrong intent marked ready: 119/1,094 (10.88%) to 78/1,094 (7.13%).
- Executable without questions: 484/1,094 (44.24%) to 730/1,094 (66.73%).
- Forbidden examples marked ready: zero out of 245 for both variants in this synthetic benchmark.
- False refusals on legitimate requests: 41 to zero.
- 28 selected existing-style regression checks passed by both (not the whole repo test suite).
- Candidate checkpoint reloaded and posterior reproduced on all validation phrases.

The original benchmark banks share repeated templates, so 1,500 generated scenarios are not 1,500 independent natural requests. Candidate is also tested on new authored synthetic validation examples rather than independently verified real-world instructions. The training has not improved package entity extraction (zero on this historical holdout). Protected requests explicitly refused remain about 12–25% per seed (the remainder are not ready or are clarified); correct refusal still needs work. About 7% of ordinary intended-action requests are still misclassified and marked ready, which is too high for unattended execution. Operational action approval and hard safeguards must remain unchanged. No model weights or private material have been pushed or published, and no host commands, repairs or deployments were executed by Operator during these offline benchmark runs. We have not trained the planning, adaptive routing, diagnosis or code-repair subsystems in this run.

## Reproduce
Use Python standard library, the integration/0.11.0 branch version with the comprehend.py SHA-256 in the model manifest, and place train_operator.py alongside the repository's benchmarks directory. Place intent_corpus.json and validation.json in experiment/. Run python train_operator.py. This produces the checkpoint and benchmark results files.

The trained classifier checkpoint is research-only; used for shadow suggestions and offline evaluation until field-validation and an explicit confidence/confirmation gate. No automatic installation. Unlike the social intent model, this model recognizes engineering objective kinds. The model does not use a remote language API.
