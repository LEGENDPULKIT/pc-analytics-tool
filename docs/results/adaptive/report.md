# Adaptive threshold evaluation

The adaptive rule removed 8 of 210 synthetic false positives (3.81%) without losing a labeled detection. The independent holdout contributed one of those eight. The effect was small. At the time of this comparison the default was `trend`. The current default is `persistent`. Use `--detector adaptive` to opt in for completed daily logs.

## Labeled synthetic outcomes

Each observation represents one active identity on one evaluation date. The 48 workloads cover retail, campus, research and automation. We compared the same scores against both thresholds. The adaptive rule can only raise the threshold, so unchanged true positive counts mean no previously detected positives disappeared.

| Logged return counts | False positives, fixed → adaptive | Misses, both | Precision, fixed → adaptive | Recall, both |
|---|---:|---:|---:|---:|
| Original 16 workloads | 70 → 66 | 203 | 73.78% → 74.90% | 49.25% |
| Additional 16 development workloads | 67 → 64 | 216 | 73.31% → 74.19% | 46.00% |
| 16 holdout workloads | 73 → 72 | 202 | 73.06% → 73.33% | 49.50% |
| All 48 workloads | 210 → 202 | 621 | 73.38% → 74.14% | 48.25% |
| Same 48 with return counts hidden | 209 → 209 | 767 | 67.45% → 67.45% | 36.08% |

With available counts, both methods found 579 of 1,200 positives. False-positive rates were 1.89% and 1.81% across 11,139 legitimate days. The three cohorts share a generator. Only the holdout seeds (1277, 1381, 1493, 1559) were first scored after the rules were finalized.

## Redset and controlled changes

[Amazon Redset](https://github.com/amazon-science/redset) © 2024 Amazon, [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). We processed 20 Redshift instances locally for this noncommercial assessment using the [original](../public-results/report.md) and [second](../validation/report.md) selections. On 862 untreated identity-days the two cohorts produced 65 → 65 and 45 → 41 alerts respectively. These logs lack security labels. The four removed alerts require independent review before claiming a real false-positive reduction.

In the paired volume experiment each original endpoint served as a control for a modified copy. Scoring the last changed day across 353 pairs, both detectors found 237 changes and missed 116 (67.14% recall). Control alerts fell from 50 to 49 (14.16% → 13.88%). Precision rose from 82.58% to 82.87% at the experiment's 50% positive rate. These measurements concern injected volume changes. Real attack recall remains unknown. The same paired test on 4,704 synthetic pairs with counts retained had 3,211 hits and 96 control alerts under both rules.

## Decision rules and limitations

The score and history split are unchanged. The threshold starts at 6. Raising it requires at least 14 personal history dates and familiar operations, hours and collections.

- A peer score of at least 6 with personal score at most 2, volume at or below the personal median and no trend raises the threshold to 7.
- A shared peak raises it to 8 when personal and peer scores are below 6. At least four identities of the same type must each reach double both yesterday's volume and their historical median, up to 3.5 times the median. Yesterday's individual and group median volume ratios must be at most 1.25. The target needs seven historical days with complete response counts and today's mean response size at most 1.25 times its historical median.

An earlier version suppressed one controlled growth detection. We added checks for response sizes and already elevated group activity. The final comparison includes all development data. A coordinated change could still resemble routine work. Use one workload per run, review suppressed days in the scorecard and retain independent access controls. The daily group context requires completed days and can change as more events arrive on the same date.

Run `python -m benchmarks.adaptive` with the optional dependencies installed. The benchmark recreates synthetic logs in temporary folders, downloads missing Redset files and writes [comparison.csv](comparison.csv). Fixed decisions use the identical daily and trend scores with threshold 6. Paired rows count both arms. The `lost_alerts` column counts alerts disappearing after a volume change within a method. Compare true positives across methods to check for recall loss.
