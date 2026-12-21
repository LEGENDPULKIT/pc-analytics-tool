# Database portability roadmap

Pinecone Starter is the working integration. Build the PostgreSQL adapter with Team A first, then add Qdrant, Milvus and Weaviate. Each adapter should produce the same inputs for the six existing checks. The four extensions below are proposed work.

## Which checks transfer?

| Check | What the shared analyzer computes | What each adapter must establish |
|---|---|---|
| zero_vector | Count all-zero dense vectors after float32 conversion. | Select a dense field and record its dimension. A missing vector is unknown. |
| duplicate_vector | Count extra copies of each nonzero float32 vector within a logical collection. | Preserve stable IDs and precision. Separate tenants, models and named vector fields. |
| public_email | Flag email patterns in metadata explicitly labelled public. | Map visibility labels. Confirm actual permissions separately. |
| expired | Compare usable UTC expiry dates with the review date. | Map the retention field and its time zone. Exclude missing dates. |
| no_reads | Identify populated collections with zero recorded reads in the supplied interval. | Match inventory to log scope. Check coverage before inferring inactivity. |
| activity_shift | Rank actors using personal, peer and collection history, growth and persistence. | Map callers, verified users, operations, times and actual response counts. |

**Backend-specific evidence.** Keep [Pinecone read units](https://docs.pinecone.io/guides/cost/understand-cost), [PostgreSQL plans](https://www.postgresql.org/docs/current/using-explain.html), native authorization outcomes and storage counters separate. Their units and meaning differ. None enters the common risk score.

## Proposed adapter interface

| Method | Required output |
|---|---|
| inventory(scope) | List logical collections, including empty ones, with source, tenant, vector field and scan scope. |
| scan(scope, cursor) | Return a page of collection, stable ID, dense values and metadata plus a resume cursor. Report missing fields and partial coverage. |
| events(start, end) | Emit one event per completed collection request. Include UTC time, caller, actor type, verified end user if available, collection, operation, actual result count if known, status and trace ID. |
| usage(scope, window) | Return available native counters with unit, source and coverage. Mark unsupported values unknown. |

**Release test.** Run the same labelled records and events through each adapter. Compare eligible counts, finding types by entity and date, severities and actor scores. Test page restarts, empty collections, tenant boundaries, missing identity and precision loss before enabling scheduled audits.

---

# Where the evidence comes from

Use an application or gateway event as the primary record of a completed request. Database logs can help confirm the caller, timing or authorization decision. A permitted request can still fail or return no records.

## Pinecone Starter  /  Current integration

[Enumerate namespaces](https://docs.pinecone.io/guides/manage-data/manage-namespaces), [list document IDs](https://docs.pinecone.io/guides/manage-data/list-record-ids) and [fetch fields](https://docs.pinecone.io/guides/manage-data/fetch-data) for each selected namespace. [Index monitoring](https://docs.pinecone.io/guides/production/monitor-performance) provides time-series performance metrics. [Enterprise audit logs](https://docs.pinecone.io/guides/production/configure-audit-logs) cover management and control-plane activity. Capture searches, fetches, delegated users and response counts in the application even if Enterprise audit logging is available.

## PostgreSQL with pgvector  /  Team A

Map the [vector column](https://github.com/pgvector/pgvector) and metadata to records. Page by [unique ordered key](https://www.postgresql.org/docs/current/queries-limit.html) within each table or tenant. Configure [log_connections and log_disconnections](https://www.postgresql.org/docs/current/runtime-config-logging.html) for sessions. Where policy permits, use [log_statement = 'all' and log_line_prefix](https://www.postgresql.org/docs/current/runtime-config-logging.html) to associate SQL with time, role, application and session. Restrict access to sensitive SQL. [pg_stat_statements](https://www.postgresql.org/docs/current/pgstatstatements.html) aggregates calls and rows. Capture the user behind a pooled role and rows delivered per request in the application.

## Qdrant

[Scroll points](https://api.qdrant.tech/api-reference/points/scroll-points) with payload and the chosen vector enabled. Resume with the returned offset. [Audit logging](https://qdrant.tech/documentation/security/#audit-logging) is available from v1.17 and disabled by default. It records access checks on protected API operations, including method, decision, collection where applicable and JWT subject when available. Correlate by tracing ID when supplied. Capture completion and result counts in the client.

## Milvus

Use a [QueryIterator](https://milvus.io/docs/get-and-scalar-query.md) per collection or partition and request the primary key, vector and selected scalar fields. Enable [proxy access logs](https://milvus.io/docs/configure_access_logs.md), off by default. Configure Query and Search entries with timestamp, user, method, collection, status and trace ID. Response size measures data volume. Obtain the number of returned entities from the SDK response.

## Weaviate

[Iterate objects](https://docs.weaviate.io/weaviate/manage-objects/read-all-objects) per tenant, requesting UUID, properties and the chosen named vector. [RBAC audit logs and slow-query logs](https://docs.weaviate.io/deploy/configuration/logging) have different coverage. Enabling RBAC automatically logs authorization decisions. Optional slow-query logging only captures requests above a duration threshold. Instrument the application for all completed reads and result counts.

## Production safeguards

Before scoring, join corroborating logs by request or trace ID. Deduplicate retries and exclude audit scans, denied attempts and failed requests from completed-read counts. Keep denials separately for security review. A successful empty response counts as one read with zero results. Leave a missing count unknown and never substitute the requested limit. Trust delegated IDs only from authenticated services. Pseudonymize consistently, restrict raw log access and reconcile daily totals before reporting unused collections.
