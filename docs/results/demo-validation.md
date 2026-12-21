# Synthetic validation

100 records, 130 events, 6 attributed users, 7 training days, 3 evaluation days.
The label unit is a record, collection or actor-day. Exactly one actor-day is anomalous.
Ground truth is defined in demo.py independently of the analyzer.

| Check | Planted | Caught | Missed | False alarms |
|---|---:|---:|---:|---:|
| zero_vector | 2 | 2 | 0 | 0 |
| duplicate_vector | 2 | 2 | 0 | 0 |
| public_email | 2 | 2 | 0 | 0 |
| expired | 2 | 2 | 0 | 0 |
| no_reads | 1 | 1 | 0 | 0 |
| activity_shift | 1 | 1 | 0 | 0 |

These results apply only to this fixture. They do not estimate production accuracy.
Controls include a private email, a public record without an email, repeated zero vectors and an expiry exactly on the review date.
