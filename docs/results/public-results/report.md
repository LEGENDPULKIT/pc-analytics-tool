# How the detector responds to real database activity

**65 of 468 scored actor-days triggered alerts (13.89%).** Eight of 30 instance-scoped database identities generated those alerts. Of the 65, 23 reached high severity. There are no security labels in these logs, so precision, recall and false positives for the original traffic remain unknown.

## Source and design

[Redset](https://github.com/amazon-science/redset) © 2024 Amazon, [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). For this noncommercial assessment we processed a subset locally, excluded aborted queries, mapped metadata and generated derived summaries. The source is a biased sample of Redshift SQL workloads, not a representative sample of databases or Pinecone users. No data was uploaded to Pinecone.

We selected five complete instance files for each deployment type by proximity to 0.5, 1, 2, 4 and 6 decimal MB, before scoring. File selection is defined in [the downloader](../../../benchmarks/download_redset.py). The ten histories span March–May 2024. From 769,194 rows we excluded 1,460 aborted operations and used 767,734. Each instance stays separate. We treated user_id as the principal, database_id as the closest available collection proxy, query_type as the operation and arrival_timestamp as the reported clock. No assumptions about local time, employee identity or permissions. No return counts were inferred from bytes scanned.

Each run used the first floor(70% of active dates) for history and remaining dates for evaluation, totaling 301,010 evaluation queries. The threshold stayed at 6 and high severity at 10. The existing behavioral engine ran directly on events. No vector dataset or embedding-quality check was necessary. Four instances had just one identity. New identities can lack personal history.

## Alert burden

| Workload | Original | Revised daily | Daily plus trend |
|---|---:|---:|---:|
| Redset | 32/468 | 62/468 | 65/468 (13.89%) |
| Synthetic, returned counts removed | 62/4,114 | 82/4,114 | 216/4,114 (5.25%) |
| Synthetic, original fields | 188/4,114 | 96/4,114 | 267/4,114 (6.49%) |

Rates count active evaluation days per identity. Three real-log alerts came only from the trend rule. The revised daily scoring accounts for most of the increased alert burden. Two instances accounted for 56/65 alerts (86.15%). Outside those instances the remaining eight produced 9/356 alerts (2.53%). Do not extrapolate the pooled figure.

| Redset instance | Queries used | Alerts / scored actor-days |
|---|---:|---:|
| Provisioned 117 | 17,767 | 2/13 |
| Provisioned 19 | 22,132 | 2/7 |
| Provisioned 59 | 50,618 | 0/21 |
| Provisioned 57 | 188,395 | 25/65 |
| Provisioned 135 | 148,708 | 0/84 |
| Serverless 106 | 12,315 | 2/6 |
| Serverless 60 | 19,025 | 0/10 |
| Serverless 53 | 67,831 | 31/47 |
| Serverless 133 | 113,499 | 0/23 |
| Serverless 0 | 127,444 | 3/192 |

For example, in serverless 53 one principal issued 3,211 operations on May 3 versus a historical median of 19. Activity was already elevated on May 1 and 2. Its evaluation workload included 19,597 COPY and 6,066 DELETE operations. A changed batch job is a plausible explanation, but the source does not establish why activity changed. Review repeated alerts together and obtain workload-owner feedback before tuning the detector.

## What can be measured with labels?

On the same 16 synthetic workloads, hiding returned counts reduced true detections from 197 to 147 of 400 suspicious days (49.25% to 36.75% recall). False positives moved from 70 to 69 of 3,714 legitimate days. Precision fell from 197/267 (73.78%) to 147/216 (68.06%). These figures isolate feature availability on the synthetic test only.

### Controlled activity changes on copies

| Modification | Redset | Synthetic with counts hidden |
|---|---:|---:|
| Five times that day's original activity | 76/114 (66.67%) | 885/1,081 (81.87%) |
| Three days scaled by 1.25, 1.5 and 2 | 29/63 (46.03%) | 160/466 (34.33%) |

Each cell counts **new alerts at the final day among endpoints originally below threshold**. In separate in-memory runs we repeated observed events with rounding, using only evaluation dates, five or more personal history days and two unchanged days preceding each window. We skipped synthetic target windows containing planted suspicious days. Real windows have unknown intent. We verified identical historical profiles before and after modification. Natural variation means increasing multipliers need not produce increasing absolute volumes. These tests measure sensitivity to changed traffic, not detection of real attacks. Repeated windows can involve the same account.

## Reproduce

With Python and PyArrow installed, run `python -m benchmarks.download_redset` and `python -m benchmarks.public_benchmark` in the project directory. If the synthetic fixtures are absent, run `python -m benchmarks.compare_detectors` first. Keep the attribution and noncommercial license with any shared extracts.

[All runs](runs.csv) · [Totals](totals.csv) · Real alert evidence (local output) · Paired tests (local output) · [Response counts](response.csv)
