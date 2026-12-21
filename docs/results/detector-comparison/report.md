# Behavioral detection on fresh synthetic data

The revised daily score and three-day trend together reduced false alerts by 36 of 106 (34.0%) and missed suspicious actor-days by 115 of 318 (36.2%). Use these scores for manual review. A behavioral deviation does not establish unauthorized access.

## Paired test

All versions saw the same 16 new dataset and log pairs covering retail, research, campus and automation. Each workload used four seeds. In each 40-day log, days 1–28 supplied baseline history and days 29–40 supplied evaluation observations. The 168,147 events include history. The evaluation covers 352 identities, 400 suspicious actor-days and 3,714 legitimate actor-days. Separate truth files contain labels that the detector never sees. An episode counts once if any of its suspicious days triggered an alert.

| Version | True alerts | Misses | False alerts | Correct negatives | Recall | Precision | False-positive rate | Episodes found |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Original | 82 | 318 | 106 | 3,608 | 20.50% | 43.62% | 2.85% | 75/160 |
| Revised daily | 77 | 323 | 19 | 3,695 | 19.25% | 80.21% | 0.51% | 77/160 |
| Daily and trend | 197 | 203 | 70 | 3,644 | 49.25% | 73.78% | 1.88% | 129/160 |

The revised daily method changed feature scaling and aggregation together. It corrected 88 false alarms and introduced one. It caught 15 previously missed days but lost 20 earlier detections. Adding trends recovered 120 suspicious days and introduced 51 false alarms. These changes use fixed alert and high thresholds of 6 and 10. F1 increased from 27.89% to 59.07%.

## Failure analysis

- Daily plus trend found 45 of 48 gradual growth episodes, compared with 13 originally. It detected 111 of 240 suspicious days within those episodes. Early growth can precede the three observations required for a trend alert.
- Approved growth generated 44 of the final 70 false alerts. Automation false alarms rose from 8 to 15 despite reductions in the other three workloads. The scenarios deliberately include legitimate and suspicious growth with similar signals.
- The final model missed all 16 collection-only permission violations and 55 of 64 suspicious plateau days. Authorization needs independent permissions. Flat elevated activity needs a separate persistence check.
- Synthetic scenarios share a generator. Seeds vary activity, timing, identities and vectors. Alert rates and precision depend on the mix of scenarios. No production observations or Pinecone reads were used.

## Reproduction and evidence

Run `python -m benchmarks.compare_detectors` from the project directory. Each workload and seed folder contains records, events, truth and one findings file per detector. View all predictions (local output), changed decisions (local output), [workloads](workload.csv), [scenarios](scenario.csv), [seeds](seed.csv) and [totals](totals.csv). The [catalog](../../CATALOG.md) defines the scoring formulas. Keep this comparison separate from the original six-workload benchmark.
