# Security defense: evaluation protocol

Fixed and committed on 2026-12-23, before any held-out record was read or scored. The held-out run is done. Results are in
[SECURITY_DEFENSE.md](SECURITY_DEFENSE.md).

## Data

All of it was made and labelled by other people. All results are **simulated**: recorded data is replayed.

| Part | Source and version | Licence | Development | Held out |
|---|---|---|---|---|
| `windows` | [OTRF Security-Datasets](https://github.com/OTRF/Security-Datasets), host recordings of single simulated techniques | MIT | 55 recordings | 53 recordings, chosen by a hash of the file name |
| `network` | [Zeek flows of ISCX/CIC-IDS-2017](https://huggingface.co/datasets/Zenodo-ML/Zeek-Flows-ISCX-IDS-2017) `5fd9ec12` | CC BY 4.0 | Monday to Wednesday | Thursday and Friday: other attack types |
| `web` | [web-attacks-multiclass](https://huggingface.co/datasets/kblanchfield/web-attacks-multiclass) `497a2b9a` | none stated | train, validation | test |
| `payloads` | [web-attack-detection](https://huggingface.co/datasets/YangYang-Research/web-attack-detection) `ed876f54` | MIT | 10,000 per class | 10,000 other texts per class |
| `scripts` | [GitHub PowerShell](https://huggingface.co/datasets/SaeedRahmani/codeparrot_github_code_powershell) `30038466`, first file | per repository | 5,000 scripts | 5,000 scripts from other repositories |
| `office` | [Splunk BOTS v1](https://github.com/splunk/botsv1), Sysmon log | CC0 | none | 5 host-days with process activity |

No dataset is copied into this repository.

## Rules

1. Held-out records are not read, printed or used for tuning. The old version (`946108b`) is scored on them first, showing totals only.
2. New rules are written from the development part and public documentation of the techniques.
3. The new version is committed, then scored on the held-out part **once**. That run is the result, whatever it shows.
4. Later changes made because of that run are reported separately and never replace it.
5. Both versions get identical input. The old one is not handicapped: recordings are converted to the XML it already reads.

## What the numbers can and cannot say

- **`windows`** has attacks only, so it gives recall and no false-positive rate. A recording counts as found if any incident
  opens. The stricter figure needs a detection with the tactic under which OTRF filed the recording.
  *Added on the same day, after the old version was scored and before the new one was:* many recordings begin with the
  person who made them clearing the Windows log. Any version that reports that gets credit for a technique it did not see. A
  third and fourth figure leave those detections out, and **they are the ones to quote**.
- **`network`** is one source address in one hour. The traffic is from 2017 and one laboratory. Its labels and the general
  layout of the attacks are widely known, so this part is unseen data but not an unknown scenario.
- **`web`** and **`payloads`** judge one request alone. The benign requests in `web` are simple; those in `payloads` are prose
  and fragments, and its labels contain some errors.
- **`scripts`** measures false alarms only. Nobody checked that all 5,000 are harmless; every flagged one counts against us.
- **`office`** is too small for a rate. BOTS has 1,757 host names, but all except five host-days hold only a few broadcast
  packets. Counting those would have made the false-positive rate look near zero.

## Layout of `--data DIR`

`zip/` OTRF archives named `<tactic>__host__<file>`, `zeek/` and `web/` the parquet files, `yang/dataset.csv`,
`ps/train-0.parquet`, and `bots/days/<date>_<host>.xml` with the `_raw` field of each Sysmon record except image loads (id 7).
