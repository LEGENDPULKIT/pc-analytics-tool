# Monitor application searches

Run `python dashboard.py` on a trusted single-user machine. Open [Live monitor](http://127.0.0.1:8765/) from the dashboard sidebar. This is a single-process loopback gateway for Pinecone document-index dense search. Keep it on localhost. Anyone with local access to the dashboard can read telemetry and administer application registrations.

## Prevent repeated submissions

Give each intended search a unique `Idempotency-Key` header (1–128 letters, digits, dots, underscores, colons or hyphens). Pass the same `request_id` to the Python client on retries. Its default creates a fresh ID on every call. Without the header the gateway treats each HTTP request as a separate search.

The gateway reserves the key per application before calling Pinecone. A repeat within ten minutes returns HTTP 409, including during the original search or after an upstream failure. Check Live monitor before starting a new attempt. A fresh key allows an intentional repeat. Reservations are in memory, limited to 10,000, and cleared by reset or restart. No duplicate response body is cached.

## Local presentation

After connecting an app, set its token in `PINESCOPE_TOKEN` and an existing four-dimensional demo namespace in `DEMO_NAMESPACE`. Run `python -m examples.catalog_demo` and open [Catalog demo](http://127.0.0.1:8768/). Use fictional data only. The results page keeps up to three matching IDs per search in local memory for preview, accessible to anyone with its results URL. The dashboard excludes these IDs.

Show the existing namespace, run a normal search, then compare with a broad search in Live monitor. The restricted-user and unusual-volume examples require a matching policy and prior activity. Select **Start a new run** for a deliberate repeat. Refreshing a results page does not run searches again.

## Connect an application

1. Select **Connect app**. Give each server application a unique name. The first connection pins the index host for this monitor. To use earlier activity, provide up to 10,000 events from prior UTC days. Use physical namespace names, the same trusted user labels and the standard audit log schema. An optional [policy file](../examples/api_access_policy.example.json) supplies review rules. All apps share this index, history and policy.
2. Copy the token once. Set `PINESCOPE_TOKEN` and the application's read-only `PINECONE_API_KEY` privately in its environment. Use a backend service so these secrets stay out of browser code. The token identifies the application. Pass only an end user verified by that service. Omit the actor for direct service activity.
3. Call the [example client](../examples/gateway_client.py) from the repository root or integrate the HTTP request below. Each document ID search uses an additional fetch. Each call can consume Pinecone read units.

```python
from examples.gateway_client import search

result = search("your-namespace", record_id="your-document-id",
                actor="verified-user", top_k=5)
for match in result["matches"]:
    print(match["id"], match["score"])
```

## HTTP contract

```http
POST /api/v1/search HTTP/1.1
Host: 127.0.0.1:8765
Authorization: Bearer <application token>
Api-Key: <Pinecone API key>
Content-Type: application/json

{"namespace":"your-namespace","actor":"verified-user","vector":[1,1,3,4],"top_k":5}
```

Send one JSON object under 1 MB with exactly one of `vector` or `record_id`. Match the embedding model and dimension to the index. Optional parameters include `top_k` (1–100), `filter` (JSON object), `vector_field` and `classification_field`. Use the example client or a server-side HTTP library with redirects and proxies disabled. The endpoint accepts a custom request format. Changing a Pinecone SDK host alone will not route SDK traffic through it.

HTTP 200 returns `matches` with ID, score and classification plus a `review` with request number, actor, caller, checks, response timing, reported read units and any available behavioral score. HTTP 400 indicates invalid input, 401 indicates invalid or missing credentials at the gateway, and 502 indicates a failed upstream request. Upstream failures have an unknown match count and can trigger a failure-burst alert. Unauthenticated or malformed inputs are rejected before forwarding. The allowlist and classification checks flag activity for review after execution. Pinecone enforces access to the index.

## Investigate and retain

The dashboard receives change notifications over server-sent events. The feed shows completed gateway requests, including upstream failures. Select a timestamp to inspect a review. Flags on individual searches and persistent account-day alerts have different scopes. **View graph** takes a snapshot of successful activity with the prior history. The graph highlights account-day alerts. **Restore previous audit** returns to the inventory audit. Return to Live monitor for fresh activity.

Each app token works until revoked, reset or server restart. Revoking stops new submissions. An already forwarded call can still consume read units. **Reset monitor** clears registrations, history, policy and reviews. The monitor holds the latest 500 attempts in memory in addition to supplied history. Older attempts drop out of scoring, so review the time coverage before interpreting risk. **Export** saves the retained review metadata, which includes actor names and namespaces. Protect this file. API keys, tokens, vectors, filter contents, document IDs and result bodies are excluded from telemetry. The client receives the actual matches.

No background capture is possible for applications that bypass this gateway. Use the historical audit for exported logs. For a multi-user or high-throughput deployment, add authenticated administration, TLS, a shared durable event store, rate limits and incremental scoring before exposing any service remotely.
