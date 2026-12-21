# Behavioral validation on ten fresh Redset instances

The improved detector flagged **45 of 394 active identity-days (11.42%)** in unmodified traffic. The original flagged 31 (7.87%) and the revised daily detector flagged 44. Only one additional alert came from the trend rule. Nine of 43 identities triggered alerts. One identity on serverless 57 accounted for 16 of the 45. Reviewing repeated alerts together could reduce the investigation workload.

[Amazon Redset](https://github.com/amazon-science/redset) contains Redshift SQL query metadata. These logs lack confirmed security outcomes. Real attack precision, recall, misses and false positives remain unknown. The two experiments below answer different questions.

## 1. Can we detect controlled volume changes in real and synthetic traffic?

For each eligible endpoint we scored the original day as a control and a modified copy as positive. The same trend detector and missing return counts applied to both sources. A false positive here means an alert on an unchanged control. A miss means no alert on the final modified day. Each pair supplies one positive and one negative, so precision reflects a 50% positive rate.

| Source and change | Pairs | Hits | Control alerts | Misses | Correct negatives | Precision | Recall | Control alert rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Redset burst | 93 | 71 | 11 | 22 | 82 | 86.59% | 76.34% | 11.83% |
| Synthetic burst | 1,101 | 905 | 20 | 196 | 1,081 | 97.84% | 82.20% | 1.82% |
| Redset growth | 52 | 30 | 8 | 22 | 44 | 78.95% | 57.69% | 15.38% |
| Synthetic growth | 474 | 168 | 8 | 306 | 466 | 95.45% | 35.44% | 1.69% |
| Redset pooled | 145 | 101 | 19 | 44 | 126 | 84.17% | 69.66% | 13.10% |
| Synthetic pooled | 1,575 | 1,073 | 28 | 502 | 1,547 | 97.46% | 68.13% | 1.78% |

**What changed the detector's decision?** Of 126 previously quiet Redset controls, 82 switched to alerts (65.08%), compared with 1,045 of 1,547 synthetic controls (67.55%). On Redset, 60 of 82 quiet burst cases and 22 of 44 quiet growth cases switched. The other 19 Redset hits were already flagged. No alert disappeared. The higher Redset control alert rate explains why similar pooled recall came with lower precision. Scenario mixes differ and endpoints can overlap across trials or share identities. Compare each scenario separately before generalizing.

## 2. Can we identify the synthetic generator's labeled suspicious days?

These 16 original synthetic logs cover 400 suspicious and 3,714 legitimate identity-days. Labels stay outside the detector. The positive rate and scenario mix differ from the paired volume test.

| Detector | Hits | False positives | Misses | Correct negatives | Precision | Recall | False-positive rate |
|---|---:|---:|---:|---:|---:|---:|---:|
| Original | 82 | 106 | 318 | 3,608 | 43.62% | 20.50% | 2.85% |
| Improved | 197 | 70 | 203 | 3,644 | 73.78% | 49.25% | 1.88% |
| Improved without return counts | 147 | 69 | 253 | 3,645 | 68.06% | 36.75% | 1.86% |

Removing return counts cost 50 detections while saving one false alert. Preserve actual response counts in the Pinecone application log. To measure production accuracy, independently review a representative sample of both flagged and unflagged days using permissions and workload-owner evidence. Reviewing alerts alone cannot establish recall.

## Reproduction and scope

Run these commands from the repository root for the noncommercial assessment.

```sh
python -m pip install -r requirements-optional.txt
python -m benchmarks.compare_detectors
python -m benchmarks.validation
```

Redset © 2024 Amazon, [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). We selected the nearest unused files to 0.75, 1.5, 2.5, 3.5 and 5 decimal MB in order for each deployment type, excluding the [earlier study](../public-results/report.md). The subset is size-selected and cannot represent all Redshift or Pinecone users. We excluded 1,876 aborted queries and analyzed 837,181 locally, including 396,934 evaluation queries. No data was sent to Pinecone. We scoped user IDs to instances, mapped database IDs to collections and used query types and arrival timestamps. Each instance used the first floor(70% of active dates) as history. Alert threshold stayed at 6.

The [paired procedure](../../../benchmarks/public_benchmark.py) requires five personal history days and two preceding unchanged days in a consecutive evaluation window. It repeats observed events in memory to reach 5× volume for one day or 1.25×, 1.5× and 2× each respective day's volume, with rounding. Absolute volumes may fluctuate. It skips synthetic target windows with planted suspicious days and verifies that history remains unchanged. No label or result informed threshold selection during this run.

[Per-instance results](runs.csv) · [Detector totals](totals.csv) · [Paired outcomes](paired.csv) · [Validation code](../../../benchmarks/validation.py)
