# Roadmap for other databases

## 1. Keep the evidence contract stable

Define an adapter with inventory(), scan(collection, cursor, fields), events(since) and usage(). Inventory lists logical collections including empty ones. A scan yields collection, stable ID, vector and metadata plus a checkpoint. Events carry UTC time, authenticated principal, verified delegated user when available, operation, collection, result count, status and trace ID. Usage returns native units, scope and measurement gaps. Missing fields remain unknown. Keep provider-specific operations separate from semantic operations such as read or write.

The six checks are portable given these fields. Float precision, permission labels, expiry semantics, identity mapping and the meaning of a collection need explicit mappings. Pinecone now supports both manifest IDs and [native enumeration](https://docs.pinecone.io/guides/manage-data/list-record-ids). Source deletion reconciliation remains future work. RU billing, index internals and planner details belong in provider adapters.

## 2. Where the evidence comes from

| Backend | Inventory and query visibility | Access trail and remaining gap |
|---|---|---|
| Pinecone Starter | Map a collection to a [namespace](https://docs.pinecone.io/guides/data/implement-multitenancy). [Fetch](https://docs.pinecone.io/guides/manage-data/fetch-data) exposes vectors, metadata and usage. [Monitoring](https://docs.pinecone.io/guides/production/monitor-performance) gives aggregate performance. | [Enterprise audit logs](https://docs.pinecone.io/guides/production/configure-audit-logs) cannot be assumed on Starter. Capture application requests and actual response counts. The public fetch response has no SQL plan tree. |
| Team A, pgvector | Map a table or tenant partition to a collection. [pgvector](https://github.com/pgvector/pgvector) runs inside PostgreSQL. [EXPLAIN](https://www.postgresql.org/docs/current/using-explain.html) exposes plan nodes and estimates. | Configure [statement logs and session prefixes](https://www.postgresql.org/docs/current/runtime-config-logging.html) for DB role, time and application. [pg_stat_statements](https://www.postgresql.org/docs/current/pgstatstatements.html) aggregates statements. Join application events for end users and per-request results. |
| Qdrant | Map collections and [scroll points](https://api.qdrant.tech/api-reference/points/scroll-points) with payloads and vectors. | [Cloud audit logging](https://qdrant.tech/blog/qdrant-cloud-enterprise-launch/) can identify keys, operations, collections and decisions. Do not assume this feature on a self-hosted deployment. Capture proxy and application events. |
| Milvus | Use collection and partition IDs. Page through [query iterators](https://milvus.io/docs/get-and-scalar-query.md) selecting vector and scalar fields. | Configure [proxy access logs](https://milvus.io/docs/configure_access_logs.md) for method, user, collection, status and trace ID. Join actual result counts at the application. |
| Weaviate | Map collection, tenant and named vector. [Iterate objects](https://docs.weaviate.io/weaviate/manage-objects/read-all-objects) with vectors included. | [Authorization audit logs](https://docs.weaviate.io/deploy/configuration/logging) record permission decisions. Capture completed retrievals and counts separately. |

## 3. Rollout

Start with pgvector and run identical labelled fixtures across both teams. Then add Qdrant, Milvus and Weaviate. Verify pagination, replay safety, tenant isolation and missing identity handling. Compare portable findings by entity and day. Record float precision differences. Restrict raw logs, pseudonymize IDs consistently and join by trace ID to avoid double counting. Compare ingestion completeness to application totals before treating zero reads as disuse.
