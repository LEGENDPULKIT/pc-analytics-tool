# Pinecone analytics decision log

## What we chose and why

**Scope.** Team B used Pinecone Starter as assigned. We prioritized six checks an owner can investigate. These cover zero vectors, exact duplicates, publicly labelled email addresses, expired records, collections without observed reads and unusual account activity.

**Data access.** Existing indexes open in read-only scan mode. Uploads require a separate choice. We excluded zero vectors before upload and kept them in the findings. We used a separate 8D index for the freight test to preserve the original coordinates and leave the 4D index intact.

**Behavior.** We used application logs to distinguish people sharing a service account. We assume the application verifies delegated identities. Without one, we report the caller. A missing result count stays unknown. With no log we skip usage findings.

**Detection.** We chose persistent mode to catch activity that stays elevated after an initial increase. On 80 synthetic workloads it caught 1,110 of 2,000 suspicious actor-days (55.50%), up from 971 (48.55%) with adaptive mode. Both produced 332 false alerts. The three-day rule delays detection. These results do not establish production attack accuracy.

**Outputs.** We generate the owner report from findings.jsonl and scorecard.json so reviewers can trace a summary back to its evidence and compare both teams in the required format.

## What we left out

We omitted internal query-plan analysis because the audit inputs contain no execution plans. We deferred near-duplicate detection until we have labelled pairs for each embedding model. An approved export can look suspicious, so the tool recommends review and never blocks access.

## AI use and corrections

AI assisted with research, code, test fixtures, validation and documentation. Early AI advice confused response size with fetch read units. We checked [Pinecone billing](https://docs.pinecone.io/guides/cost/understand-cost) and verified the reported units. An AI-assisted rule also flagged six daily requests against a median of four. We added a safeguard for small counts and retested on 16 unseen workloads.

## Team contributions and time

| Team member | Contribution | Estimated total |
|---|---|---|
| Faizan | Researched how Pinecone works. Proposed the graph idea that informed how we relate each actor's activity to peers and accessed collections. Co-prepared the final presentation. | About 8 hours |
| Pulkit | Implemented the analytics tool, collected datasets and tested the tool. Co-prepared the final presentation. | About 8 hours |

Both estimates include presentation work. The team spent approximately 16 person-hours in total.

**Test data.** Only the brief was supplied. We used fictional data for live rehearsals and public logs for separate offline tests. The evaluator's files remain untested.
