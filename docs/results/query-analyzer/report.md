# Query analyzer controlled live test

On 2026-12-22, all four read-only Pinecone searches matched their expected review outcomes. The [results table](results.csv) records the values displayed by the local test page. The test used the dashboard's `/api/query` endpoint, a real document index containing fictional records, and synthetic actor histories and permissions.

| Actor | Normal returns per request | Actual returns | Behavioral score / threshold | Observed review |
|---|---:|---:|---:|---|
| control | 5 | 5 | 0 / 6 | None |
| wide | 50 | 50 | 2.201 / 7 | Broad unfiltered search |
| limited | 5 | 5 | 0 / 6 | Namespace outside the configured allowlist |
| volume | 2 | 40 | 6.549 / 6 | Unusual activity for the account on this day |

## How the cases were isolated

Each actor had one successful query per day for 14 prior days in the same namespace, at the same UTC hour as the test. The caller, four-dimensional query vector, target namespace and absence of a metadata filter were held constant. Each search requested the number of matches shown in the actual returns column. The current test policy allowed all actors except `limited` to access the target namespace.

The broad-search rule fired at its inclusive threshold of 50 even though that volume was typical for `wide`. The policy check flagged `limited` independently of the behavioral score. The `volume` actor retrieved 20 times its historical median while staying below the broad-search threshold. Its daily score triggered the alert. This case did not exercise the three-day persistence rule.

## Interpretation and limits

The three positive cases each triggered exactly the intended check. The single negative control produced no alert. That gives three true positives, one true negative, zero false positives and zero misses against the planned cases. Four designed examples cannot estimate production precision or recall.

The four searches returned 100 matches in total and reported four search read units. Mean elapsed time was 1,668.2 ms including network calls. Matches may overlap across requests. No returned record included classification metadata, so sensitive-result detection was untested. The allowlist was evaluated by the analyzer after retrieval. The test made no writes or changes to Pinecone permissions.
