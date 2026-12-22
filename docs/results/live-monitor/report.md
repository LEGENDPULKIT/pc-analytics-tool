# Live middleware verification

On 2026-12-22 from 13:23:06 to 13:23:12 UTC, the Catalog Demo submitted one batch of four read-only vector searches through the local gateway to an existing Pinecone namespace. The live dashboard went from zero to four searches without a manual refresh. The four results matched the client counts, with one entry per scenario, zero duplicates and zero failures.

The demo used 56 synthetic historical events across 14 prior days and a test namespace policy. All four searches used the same four-dimensional vector without a metadata filter. The table records the dashboard's UTC request times, elapsed times and account-day risk scores.

| Search | UTC | User | Requested / returned | Elapsed (ms) | Risk / threshold | Review |
| --- | --- | --- | --- | ---: | --- | --- |
| 1 | 13:23:06 | control | 5 / 5 | 1,561.7 | 0 / 6 | No flags |
| 2 | 13:23:08 | wide | 50 / 50 | 1,400.9 | 2.201 / 7 | Medium — broad unfiltered query |
| 3 | 13:23:10 | limited | 5 / 5 | 1,752.4 | 0 / 6 | High — outside the configured namespace allowlist |
| 4 | 13:23:12 | volume | 40 / 40 | 1,742.8 | 6.549 / 6 | High — 20 times the historical median of 2 per request |

The broad-search and namespace rules run independently of the behavioral threshold. The policy warning did not block retrieval. Each search consumed one reported read unit. The elapsed times do not measure dashboard update delay.

## Interpretation

The three expected alerts and one normal result give three true positives, one true negative, zero false positives and zero misses. Precision and recall were both 100% for this batch. Four scripted cases cannot establish general accuracy. The volume alert came from daily behavior. This run did not exercise multi-day persistence.

An earlier rehearsal showed two overlapping batches. The original trigger was unknown. This live run verified one submission. Separate automated tests simulate overlapping submissions, result refresh, replay and a deliberate new search. See the [demo tests](../../../tests/test_catalog_demo.py), [gateway tests](../../../tests/test_live_gateway.py) and [setup guide](../../LIVE_MONITOR.md).
