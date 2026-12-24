# Run 07 protocol (written before any protocol-4 model exists)

**Question.** Does a small pretrained text encoder, combined with the knowledge system, give more *correct answers* on
unfamiliar failures than the knowledge system alone, at the same rate of wrong answers? Run 06 found better forced accuracy
only.

**Held out** (`failure_corpus_r7.py`, only reproduction counts looked at): 60 families in Lua, R, Tcl, Elixir, OCaml and
Octave (primary); 15 new Python/Node families (regression check); 6 mechanisms in no taxonomy.
**Development:** everything earlier, including run 06's held-out families, which are spent. The reliability benchmark is also
spent: it is reported as a regression check and is not trained on.

**Systems.** Mathematical only; hybrid with the trained word network; hybrid with the encoder; encoder network only;
0.6.0-rc.1; 0.5.0-rc.1; production 0.2.0. All choices (encoder variant, fusion, thresholds) are made by leave-one-language-out
development results.

**Primary tests, hybrid with encoder minus mathematical only, on the 60 families** (paired family bootstrap, 95%):
1. forced accuracy;
2. correct answers when both systems may give at most 5% wrong answers (family mean). The threshold is set on the held-out data
   for both systems alike.

The encoder *helps* if both intervals exclude zero. If only the first does, the result is the same as run 06's.

**Secondary:** correct and wrong answers at the shipped thresholds, calibration error, abstention on unknown mechanisms,
regression check on familiar languages and on the benchmark, latency and size.

**Activation.** None, whatever the result.
