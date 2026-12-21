# Pinecone analytics walkthrough

## Show a request and explain its alert

The desktop prototype is `python launcher.py`. For the live rehearsal with the original sample namespaces, use `python launcher.py --verify-persistent`. Check the host and sample prefix, keep **Scan Pinecone (read only)** and **persistent**, and use the masked key field. The scan reads stored records. Application activity comes from a separate fictional log. The tool does not issue the logged queries or display Pinecone's internal search plan.

For the same two behavioral alerts without credentials, run these commands from the project root. The first builds a log from the included sample plus the service workload. The second runs the actual auditor.

```sh
python -c "from demo import persistent_log, DATA; persistent_log(DATA / 'persistent.jsonl')"
python audit.py --records sample/records.jsonl --log sample/persistent.jsonl --eval-from 2026-03-08 --as-of 2026-12-21 --out reviews/walkthrough
```

1. Open `report.txt` and show **Activity to review**. Locate Sam and report-worker. In `scorecard.json`, open `actor_risk` to compare daily, trend and persistence points.
2. Find Sam in `findings.jsonl`. Follow the evidence to line 97 in `sample/persistent.jsonl`. The application `search-api` made a **fetch** on behalf of Sam in billing. The single request returned 100 records. The 12 requests that day returned 1,200 in total. Ask whether the access was approved.
3. Follow the service finding to line 412. This is a **query** in help with four results. Explain why the daily request counts 28, 29 and 28 matter more here than one query. The [catalog](../../CATALOG.md#walkthrough-evidence) shows both score calculations.
4. Explain coverage. The local dataset has 100 records including two zero vectors. The original hosted sample has 98 because those zeros were excluded before upload. At this review date expect 12 findings locally and 10 on the unchanged hosted sample. For other datasets or dates, use the actual results.

**Persistent detection demonstration.** A user normally makes 16 requests per day. After 14 history days, their next three counts are 28, 29 and 28. A growth rule can miss this because the count stopped climbing. Persistent mode flags the third day at 6.5 points and shows the window and historical median. The first two days retain their original decisions. Run `python -m unittest tests.test_persistence -v` to verify this example. Persistent mode is the default in the desktop launcher and CLI. The tool reports findings for review and does not enforce access decisions.

## Measured results

All rows compare adaptive mode with persistent mode on identical observations. The final rule preserved every existing alert. One observation is an active identity on one date.

| Evaluation | Detected | Missed | False positives or control alerts | Precision | Recall |
|---|---:|---:|---:|---:|---:|
| 80 synthetic workloads | 971 → 1,110 | 1,029 → 890 | 332 → 332 | 74.52% → 76.98% | 48.55% → 55.50% |
| Same workloads without return counts | 726 → 863 | 1,274 → 1,137 | 337 → 337 | 68.30% → 71.92% | 36.30% → 43.15% |
| Redset controlled changes | 24 → 78 | 101 → 47 | 18 → 18 | 57.14% → 81.25% | 19.20% → 62.40% |

The full synthetic set contains 2,000 positive and 18,554 legitimate days. Among the 320 positive days specifically labeled sustained plateau, detections rose from 45 to 171. The first version added a routine alert for 6 requests against a median of 4. After adding the small-count adjustment in the [catalog](../../CATALOG.md), we tested 16 previously unseen workloads (the final cohort). Detections rose from 197 to 223 of 400, with 66 false positives in both modes. The cohorts use the same generator. Approved sustained changes can still cause alerts.

**Real-world limitation.** On 862 unmodified identity-days from 20 Redshift instances, alerts rose from 106 to 109. The three additional alerts have unknown intent. There are no confirmed security labels. For the controlled test we selected nonoverlapping five-day windows with at least 14 personal history days. We kept two days unchanged, then added the rounded historical median number of requests on each of three days by repeating that day's events locally. Each of 125 final dates was evaluated before and after modification. Precision reflects this balanced design. These are detections of simulated changes, not verified attacks.

Run `python -m benchmarks.persistence` after installing the optional dependencies. The [comparison table](comparison.csv) separates raw activity, controlled tests and the positive-only plateau subset. Use that subset for recall only. [Amazon Redset](https://github.com/amazon-science/redset) © 2024 Amazon, [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). This noncommercial evaluation ran locally without additional Pinecone reads.
