# Pinecone analytics metrics catalog

**Decision for the owner.** Review potential exposure and unusual access first, then reconcile retention, repair unusable embeddings and investigate possible waste. The ranking reflects the potential consequence and the strength of the evidence. It does not set the severity of individual findings.

All six metrics are **computed by the tool**. Pinecone supplies stored data and usage counters. The application supplies access history. The tool reports evidence for human review and never blocks a request or removes a record. Confidence is a fixed assessment of the evidence, not a calibrated probability.

## Scope and sources

- **Stored records.** A collection means a logical group mapped to a [Pinecone namespace](https://docs.pinecone.io/guides/manage-data/manage-namespaces). A read-only scan [lists document IDs](https://docs.pinecone.io/guides/manage-data/list-record-ids) and [fetches documents](https://docs.pinecone.io/guides/manage-data/fetch-data). It uses the selected dense field and treats other document fields as metadata. The [legacy vector fetch endpoint](https://docs.pinecone.io/reference/api/2026-10/data-plane/fetch) supplies values and metadata for vector indexes. A scan covers the selected namespaces at read time. Concurrent changes can invalidate it.
- **Input files.** Local mode examines the supplied records. In load and manifest-fetch modes the tool separates zero vectors before cloud access and fetches accepted IDs. Load uses [upserts](https://docs.pinecone.io/guides/index-data/upsert-data) in fresh namespaces. Automatic routing groups records by dimension for compatible [dense fields](https://docs.pinecone.io/guides/indexes/create-an-index), then combines fetched records by logical collection. The manifest may include more records than the database.
- **Activity.** Both usage checks use supplied application events. [Pinecone audit logs](https://docs.pinecone.io/guides/production/configure-audit-logs) require Enterprise. On Starter, capture the authenticated caller, verified delegated identity, timestamp, operation, collection and actual returned count in the application. A missing or incomplete log limits the conclusions. A returned count cannot establish which individual records someone saw.
- **Reading a rate.** The [audit code](../audit.py) reports `round(100 × count / denominator, 3)` per collection, with count, denominator and unit. Zero eligible observations give `null` (N/A). Each matching entity generates a finding regardless of the collection rate. `no_reads` is a count with separate availability rules. Cost codes refer to the [cost model](#cost-model).

## Ranked specifications

### 1. public_email · governance

**Security and compliance** — Which publicly labelled records might expose contact details?

- **Source, entity and window.** Computed from the metadata of each record in the current snapshot. Cost **S + M**.
- **Method.** Use the first present key in the order `visibility`, `access`, `public`. Trim surrounding whitespace and lowercase its string value. Known public values are `public` and `true`. Known nonpublic values are `private`, `false`, `internal` and `restricted`. Exclude other or missing values from the denominator. An unknown higher-priority value masks lower-priority keys.
- **Rate.** Count records with a known public label and at least one email-pattern match, divided by **all records with known visibility**. Search the entire JSON-serialized metadata, including keys. Multiple matches in one record count once. The Python pattern is `(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b`.
- **Decision.** Policy target zero. Each match is high severity, confidence 0.80. Verify actual access permissions and whether publication was intentional. The rule can miss sensitive information and can match shared mailboxes.

### 2. activity_shift · usage_behavior

**Security and DBA** — Which accounts changed their access patterns enough to investigate, and why?

- **Source, entity and window.** Computed from application events for each active actor on each evaluation date. All logged operations count. Cost **L** with zero additional Pinecone reads.
- **Method and baseline.** Compare the day with historical personal, peer and collection activity. In the default `persistent` mode, use the maximum of daily, growth and sustained-activity points. The [scoring specification](#behavioral-scoring) defines each component and alternative mode.
- **Rate.** For each collection divide flagged actor-days touching it by scored actor-days touching it. Count each actor once per day per collection. A flag follows the actor-day into every touched collection, even when another collection drove the score. Do not sum these counts to obtain unique alerts.
- **Decision.** A score at or above the applicable threshold (6, 7 or 8) generates a medium finding, upgraded to high at 10. Confidence is 0.80 with at least three personal history days and two peers, otherwise 0.45. No comparison available means unscored. Check authorizations and scheduled work before escalating.

### 3. expired · governance

**Compliance** — Which records have passed their stated retention date?

- **Source, entity and window.** Computed from snapshot metadata against the UTC review date (`--as-of`, default current UTC date). Cost **S + M**.
- **Method and rate.** Read `expires_at`, falling back to `expiry_date` only when the first key is absent. Count records whose parsed UTC expiry date is strictly earlier than the review date, divided by records with a usable expiry. Equal dates remain eligible through that day. Trim whitespace before parsing. Unix timestamp 0 is a valid date. Missing values, booleans and unparseable dates are excluded. Check coverage against collection size.
- **Decision.** Target zero past-due records. Each is high severity, confidence 0.99 in the comparison. Reconcile the metadata with the retention policy before deleting anything. This check cannot detect source deletions without an authoritative inventory.

### 4. zero_vector · data_quality

**ML engineer** — Which embeddings have no usable direction for cosine retrieval?

- **Source, entity and window.** Computed per input record before load or manifest fetch, or per record in the current local dataset or read-only scan. Cost **V** for local preflight, **S + V** for a stored scan.
- **Method and rate.** Normalize both signs of zero, including values rounding to zero at float32 precision. Pack coordinates as little-endian float32 and count vectors whose packed bytes are all zero. Divide by records with a usable vector in that collection. In cloud manifest runs the denominator is fetched records plus locally excluded zero vectors. The other stored-record metrics only see fetched records. Collections entirely excluded during preflight retain all six metric entries with unavailable measurements marked N/A. If every input vector is zero, use local mode for the report.
- **Decision.** Expect a nonzero vector. Each zero is high severity, confidence 0.99. Re-embed the source and investigate the ingestion step.

### 5. duplicate_vector · data_quality

**ML engineer and DBA** — Which records repeat an existing embedding?

- **Source, entity and window.** Computed per record within one logical collection in the current snapshot. Cost **S + V**.
- **Method and rate.** Sort string IDs lexicographically. Skip zero vectors. Hash the same packed float32 bytes with SHA-256. Keep the first ID for each digest and count each later ID sharing that digest, divided by nonzero records. Three identical nonzero vectors contribute two findings. Different collections are independent.
- **Decision.** The working baseline is unique embeddings. Each extra copy is medium severity, confidence 0.99 in the match. Inspect both IDs before merging. Different source records may legitimately produce identical embeddings. Near matches are outside the check.

### 6. no_reads · usage_behavior

**DBA** — Which populated collections deserve an archival review?

- **Source, entity and window.** Computed per collection from record presence and the full supplied event interval, including historical days. Cost **S + L** when inventory comes from a scan. Reuse the existing snapshot.
- **Method and unit.** Count events with normalized operation `query`, `search`, `fetch`, `read`, `get` or `retrieve`. The [loader](../pc_analytics/loader.py) applies configured operation aliases before trimming and lowercasing. A successful request returning zero results still counts. Exclude events explicitly marked failed, failure, error, denied or aborted (case-insensitive) from the read count. Missing status is treated as successful. Keep failed attempts in the behavioral profile and total event count. The denominator shown for context is all collection events. The value is a number of read events, never a percentage.
- **Decision.** Expect at least one observed read. Flag zero reads only if the collection contains inspected records and the overall log has at least one event. No events for this collection can therefore produce a valid zero. An empty global log or empty collection yields N/A. Low severity, confidence 0.55. Verify log coverage, operation aliases and seasonality before archiving.

## Behavioral scoring

The following rules specify [behavior.py](../pc_analytics/behavior.py). The thresholds, severity, weights and confidence values are project choices. The same settings apply across workloads.

### Identity, dates and historical profiles

1. Attribute a verified delegated event to `user:<end_user>` and retain the calling principal as evidence. The loader accepts a supplied delegated ID without authenticating it. Only supply one from a trusted application log. Otherwise omit it and use `service:<caller>` for service, service_account or app principals or a populated service_account field, and `principal:<caller>` for other callers. Compare only actors in the same identity category. This prevents a shared gateway from hiding individual users. Category is a weak proxy for job role.
2. Parse ISO timestamps or digit-only Unix timestamps (milliseconds above ten digits, otherwise seconds). Naive timestamps mean UTC. Apply the fixed `--utc-offset` to log hours and dates. Retention stays in UTC. The review date does not filter events. Supply only the intended log interval.
3. For D distinct active dates across the log, use the first max(1, floor(0.7D)) dates for history if D ≥ 2. Score the remainder. With one date and no override there is no history. With `--eval-from`, earlier dates are history and the specified date starts evaluation. Freeze history throughout the run. Select a fixed cutoff for comparable repeat runs.
4. For each actor and collection compute daily requests, returned-record total and mean records per request. Retain the median m, median absolute deviation MAD = median(|x − m|) and number of usable days for each feature. Omit inactive days. A missing count in a group-day excludes both return features for that group-day. Keep observed hour and collection sets and operation counts across history. For scoring, an actor-day uses its full batch for personal and peer comparisons and its own subset in each collection for collection comparisons.
5. Exclude the actor from its peer group. For each numeric feature take the median and MAD of available peer medians. Union observed hour and collection sets and average peer operation proportions with equal weight per peer. For collections compare against historical whole-collection days and retain the largest score among touched collections with history.

### How the five modes build on one another

**Daily comparisons.** In each available context, use z = (observed − m) / max(1, 0.25m, 1.4826 × MAD). Skip missing comparisons. Add 2 points once for any unseen hour, 3 once for any unseen collection and 2 if the operation mix distance is at least 0.5. Distance is 1 − Σ min(current share, historical share) across operations. Round each context and the combined daily score to three decimals.

| Mode | Calculation |
|---|---|
| `baseline` | For request volume and returned total independently, add min(6, z) when z ≥ 2. Include categorical points and average available context scores. |
| `aggregate` | Replace the baseline numeric sum with the strongest qualifying feature per context. For z ≥ 2 use min(9, w × log₂(1 + z/4)), with weights 3 for volume, 1.5 for returned total and 2 for mean results per request. Add categorical points. Use the weighted combination below. |
| `trend` | Keep the larger of the aggregate and three-day growth scores. |
| `adaptive` | Keep the trend score calculation and adjust the alert threshold in the two cases below. |
| **`persistent` (default)** | Use the largest of the aggregate, growth and sustained-level scores with the adaptive threshold. |

**Weighted combination.** With personal score S and peer score P, set B = 0.7S + 0.3P. If only one exists use it. With collection score C add 0.15 × max(0, C − B) to B. If C is missing use B. If only C exists use C. This limits the effect of a high-volume collection and avoids adding correlated numerical changes twice.

**Three-day checks.** Evaluate request volume and mean returned records per request independently for the current and preceding two consecutive evaluation dates. Use complete observations for that feature and take the highest qualifying score, rounded to three decimals. A gap or insufficient history yields zero for that signal. No backdating.

- **Growth.** Require five usable personal history days. Let a, b, c be the daily z values in time order. Require 0.5 ≤ a ≤ b ≤ c, c ≥ 2, c − a ≥ 1 and a + b + c ≥ 4.5. Award min(9, 6 + (a + b + c − 4.5)/3).
- **Sustained level.** Require 14 usable personal history days. For request volume only, include √m in the scale maximum to allow for ordinary small-count variation. Let z be the deviation of the lowest of the three values on that scale. Require z ≥ 2 and the highest value ≤ 1.15 times the lowest. Award min(9, 6 + (z − 2)/2). A scheduled job can produce the same pattern.

**Threshold selection.** Start at 6. Only adaptive and persistent modes can raise it, and only with 14 personal history days and no new hours, collections or operation types.

- Raise to **7** if the growth signal is zero, volume is at or below the personal median, the personal score is ≤ 2 and the peer score is ≥ 6.
- Raise to **8** for a shared peak if personal and peer scores are both below 6 (absent peer counts as zero), at least seven historical return averages exist and today's complete mean is ≤ 1.25 times its historical median. At least four actors of the same type, including this actor, must each have 14 history days, activity yesterday in evaluation, yesterday's volume ≤ 1.25 times their own median, and today's volume between twice the larger of yesterday and the median and 3.5 times the median. The median of yesterday-to-typical ratios across eligible same-type actors active both days must also be ≤ 1.25. Evaluate completed days within one workload.

**Outputs.** Rank actors by maximum scored daily points, then actor ID, with unscored actors last. The scorecard retains components, reasons, applicable threshold and daily flag. A peak and a flagged day can differ because thresholds vary. [Explanations](../pc_analytics/explain.py) summarize observed differences, show the threshold and suggest a review. Findings contain up to four one-based event row references from the flagged day. A temporal finding also identifies the three-day window. The report shows up to ten flagged accounts with one highest-scoring flagged day each. Use the JSON files for complete coverage.

### Walkthrough evidence

These examples pair a read-only Pinecone scan of 98 documents with **fictional application events**. The [launcher](../launcher.py) rehearsal option `--verify-persistent` generates the log and uses March 8, 2026 as the start of evaluation. The stored scan used a December 21, 2026 retention date. To reproduce its retention counts, enter that review date. Changing it can change expiry findings.

- **Sam, March 9.** In `sample/persistent.jsonl`, event 97 records a 02:00 UTC fetch through `search-api` for user `sam` in `billing` returning 100 records. Across 12 fetches Sam received 1,200 results against a daily median of 10. Personal points were 16 (9 numeric + 2 hour + 3 collection + 2 operation), peers 13 and collection 12.644. The calculation gives 0.7 × 16 + 0.3 × 13 = **15.1**. Collection points add nothing because they are lower. This exceeds the high threshold. Check authorization.
- **Report worker, March 10.** Event 412 is a query against `help` returning four records. Count the service's requests on March 8–10 to obtain 28, 29, 28. With historical median 16 and MAD 0 the scale is 4. The minimum deviation is (28 − 16) / 4 = 3. The peak 29 is within 15% of 28. Daily points 2.422 and growth 0 leave persistence **6.5** as the deciding score. Review the job schedule.
- **Collection results.** In `help`, zero vectors were 0% (0/58), duplicates and public email matches were each 3.448% (2/58), expired records were 5.172% (3/58) and flagged actor-days were 9.091% (1/11). The ten stored documents in `archive` had zero reads in a 439-event log. In the separate [8D upload](results/dimension-validation.md), `routes` had 1.111% zero vectors (1/90 input) and 1.124% public email matches (1/89 fetched).

## Cost model

**S — shared acquisition.** In local mode all six checks cost zero Pinecone read units (RU). A hosted run reuses one acquisition across checks. [Pinecone's cost guide](https://docs.pinecone.io/guides/cost/understand-cost) charges max(1, ceil(records fetched / 10)) RU per fetch request and 1 RU per ID-list request. Sum per request and per namespace before combining. The tool requests at most 100 IDs per page and fetch batch, even though [document fetch](https://docs.pinecone.io/guides/manage-data/fetch-data) accepts up to 1,000 IDs. Batches can shrink for long IDs.

| Full coverage estimate | 50,000 records | 50 million records |
|---|---:|---:|
| Manifest fetch, full batches | 500 calls × 10 = 5,000 RU | 500,000 calls × 10 = 5,000,000 RU |
| ID discovery for a scan, full pages | 500 RU | 500,000 RU |
| Scan subtotal, listing and fetching | **5,500 RU** | **5,500,000 RU** |
| V — 768 float32 coordinates per vector | 38.4 million coordinates, 153.6 MB | 38.4 billion coordinates, 153.6 GB |
| V — 32 digest bytes per unique vector at most | 1.6 MB | 1.6 GB |
| M — 1,000 metadata bytes per record | 50 MB | 50 GB |
| L — extra reads for both log checks with inventory available | 0 RU | 0 RU |

Decimal units, full pages, no retries. Partial batches, empty namespaces and repeated reads can increase the subtotal. Namespace discovery, index management, storage, egress and [upsert write units](https://docs.pinecone.io/guides/index-data/upsert-data) are outside it. The scorecard's `source` sums reported usage for list and fetch calls where available. Inspect `unmetered_list_calls` and `unmetered_fetch_calls` when present. A missing usage value cannot establish zero cost.

**Observed cross-checks.** For the read-only sample, three nonempty namespaces of 10, 30 and 58 yielded 3 listing RU and 1 + 3 + 6 = 10 fetch RU. The freight upload used known IDs in batches of 90, 90 and 89 and reported 9 + 9 + 9 = 27 fetch RU. No production load test at 50 million was performed.

**Local computation and scaling.**

- **V — vectors.** Packing and hashing cost O(Nd) for N vectors of dimension d. The shared record pass also sorts IDs per collection, at most O(N log N). Keep the earliest ID per digest. At scale stream zero checks and partition nonzero digests on disk, retaining the minimum ID per collection and digest. An exact census needs full coverage.
- **M — metadata.** Expiry needs one field lookup and date parse per record. Email inspection serializes and searches metadata for publicly labelled records. The table estimates bytes, not guaranteed regex runtime. For large datasets partition exports, track changed metadata and schedule expiry checks even when a record has not changed.
- **L — events.** Log size is independent of record count. Counting reads is O(E) for E events. The current scorer groups events and sorts dates and medians. With A actors and bounded categories, allow O(E log E + A² log(A + 1)) work because it recomputes peer medians per actor. It keeps events and daily results in memory. At scale preaggregate by actor, collection and date, cache peer distributions excluding self, and retain three daily observations per active actor for temporal checks.
- **Feasibility.** At 50,000 records check memory and quota first. The default 100 MB tool budget applies to estimated upload bytes or reserialized scan responses. At 768 dimensions even the raw vectors exceed that example budget. Python objects add overhead. At 50 million, use authorized partitioned exports or incremental processing, accounting for sampling and coverage. The current in-memory tool does not implement that distributed approach. [Starter object limits](https://docs.pinecone.io/reference/api/database-limits/object-limits) include 2 GB of serverless storage per organization, five serverless indexes per project and 100 namespaces per index. The [Starter monthly read allowance](https://docs.pinecone.io/reference/api/database-limits/rate-limits) is 1,000,000 RU per organization. The 50-million example exceeds both storage and monthly reads.

## Validation and exclusions

The [known-answer fixture](results/demo-validation.md) tests all six checks. The [paired comparison](results/detector-comparison/report.md), [adaptive assessment](results/adaptive/report.md) and [persistence study](results/persistence/report.md) separate development cases, unseen synthetic seeds and controlled changes to real SQL traffic. These studies measure different scenarios. Unlabelled production activity cannot establish true attack precision or recall. Keep thresholds fixed when assessing a new log.

| Considered | Reason for exclusion |
|---|---|
| Near duplicates and mixed models | Similarity cutoffs need labelled pairs per model. Equal vector length cannot establish model identity. |
| Deletion reconciliation | Requires an authoritative list of current source records. |
| Permission violations and automatic blocking | The six core metrics do not assume trusted entitlement data. The optional live gateway can flag explicit allowlist violations when a policy is supplied. It does not block requests. |
| Internal search graph costs and latency dashboards | The observed requests do not reveal the internal execution path. Operational health was optional. |
| One overall database score | Combining unrelated rates would hide missing coverage and obscure what the owner should investigate. |
