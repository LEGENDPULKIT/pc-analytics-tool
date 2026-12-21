# Behavioral detection on unseen synthetic logs

Across 18 test runs, the detector flagged 45/126 (35.71%) suspicious actor-days. Of the 94 alerts, 49/94 (52.13%) were false alarms. The false-positive rate among legitimate actor-days was 49/2223 (2.20%).

Precision was 45/94 (47.87%). F1 was 40.91%. 49 different identities received a false alert. High severity included 20 false alerts out of 47.

## By workload

| Workload | Detected / suspicious | Missed | False alarms / legitimate | Precision |
|---|---:|---:|---:|---:|
| control | N/A | 0 | 0/324 (0.00%) | N/A |
| finance | 6/24 (25.00%) | 18 | 29/408 (7.11%) | 6/35 (17.14%) |
| onboarding | 12/27 (44.44%) | 15 | 6/405 (1.48%) | 12/18 (66.67%) |
| services | 9/27 (33.33%) | 18 | 1/243 (0.41%) | 9/10 (90.00%) |
| shifts | 9/24 (37.50%) | 15 | 7/381 (1.84%) | 9/16 (56.25%) |
| support | 9/24 (37.50%) | 15 | 6/462 (1.30%) | 9/15 (60.00%) |

## Scenarios

A suspicious episode counts as detected if any of its labeled days raised an alert. The gradual increase lasts four days. All other suspicious episodes last one day.

| Scenario | Label | Actor-days alerted | Episodes detected |
|---|---|---:|---:|
| approved export | legitimate | 13/15 (86.67%) | — |
| approved overtime | legitimate | 8/15 (53.33%) | — |
| approved rotation | legitimate | 0/81 (0.00%) | — |
| bulk retrieval | suspicious | 29/30 (96.67%) | 29/30 (96.67%) |
| emergency response | legitimate | 3/3 (100.00%) | — |
| gradual increase | suspicious | 1/60 (1.67%) | 1/15 (6.67%) |
| high return count only | suspicious | 9/15 (60.00%) | 9/15 (60.00%) |
| month end close | legitimate | 23/24 (95.83%) | — |
| new account burst | suspicious | 3/3 (100.00%) | 3/3 (100.00%) |
| new employee | legitimate | 0/102 (0.00%) | — |
| new hire orientation | legitimate | 2/3 (66.67%) | — |
| regular analyst | legitimate | 0/48 (0.00%) | — |
| routine | legitimate | 0/1905 (0.00%) | — |
| scheduled sync | legitimate | 0/27 (0.00%) | — |
| unauthorized collection change | suspicious | 0/15 (0.00%) | 0/15 (0.00%) |
| unscheduled service burst | suspicious | 3/3 (100.00%) | 3/3 (100.00%) |

## Method and limits

9,120 generated records and 75,649 events across 261 identities. The first 19 days of each log provided history and the final 9 were evaluated. The existing alert threshold was 6 and high severity started at 10.

The benchmark generates synthetic dense records and separate CSV or JSONL event logs. Each workload uses three seeds. Seeds change volumes, returned counts, hours and vectors, but repeat the scenario design. Results are pooled counts, not independent estimates of production performance. The behavioral engine uses log events only. It has no authorization or scheduling feed.

Ground truth represents scenario intent, including approvals invisible to the detector. The control contains no suspicious events. Finance includes a simulated closing period. Services include missing return counts. Onboarding adds users only after training. A flagged legitimate exception counts as a false alarm even when its activity is unusual.

Run `python -m benchmarks.benchmark` from the project folder. This rebuilds synthetic fixtures and results locally. No Pinecone calls. Per-run folders contain inputs, truth.csv and the three audit outputs. The detector never receives truth.csv. In errors.csv, FP means a false alarm and FN means a miss. Use the actor and day to find the evidence in each run's scorecard.
