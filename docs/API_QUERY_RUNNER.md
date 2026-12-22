# Read-only API query runner

`api_query_runner.py` sends dense-vector searches to a Pinecone **document index** and reviews the activity. It does not write to Pinecone. The runner accepts a vector directly or fetches a stored vector by ID and searches with it. A vector must come from the same embedding model and dimension as the target index.

## Five review signals

1. **Past behavior:** the existing persistent detector compares an account-day with personal, peer and collection history. Its alert applies to the account-day, not proof that every request is suspicious.
2. **Sensitive results:** returned documents labelled confidential, restricted or secret are compared with the actor’s configured clearance and allowed namespaces. This requires a classification field in document metadata and a policy file.
3. **First-time namespace:** a namespace is flagged when the supplied prior event log shows no earlier access by that user.
4. **Broad search:** an unfiltered query with `top_k` at or above the configured value is flagged for review.
5. **Failure burst:** repeated consecutive failed API calls by one actor are flagged. This is a signal in the per-query review; failed calls are also written to the activity log.

These are review signals, not an authorization engine. A confidential result can be legitimate when the user is authorized. The policy file is an explicit input; the runner cannot infer real permissions. Missing classification metadata means the sensitive-result check is unavailable.

## Run

Set `PINECONE_HOST` to the index data-plane host and `PINECONE_API_KEY` privately in the terminal. Use the index host from the Pinecone console. To send 20 repeatable random searches using vectors sampled from your index, run:

```powershell
$env:PINECONE_HOST = "your-index-host.svc.region.pinecone.io"
$env:PINECONE_API_KEY = "your-key"
python api_query_runner.py --random-count 20 --namespace __default__ --policy examples/api_access_policy.example.json --out api-query-review
```

Random mode lists IDs in the selected namespace, samples existing vectors, and runs read-only searches with them. One in five uses `top_k=60` without a filter so the broad-search review rule is exercised. Actor names are synthetic labels for this practice workload, not authenticated Pinecone users. A count limit of 50 keeps the batch size explicit. The original two-query plan is still available with `--queries examples/api_queries.example.jsonl`.

For a repeatable, broader presentation run, use `--presentation-demo` with at least 15 random searches. It creates a clearly synthetic 14-day baseline, uses `sam`, `ana` and `lee` as practice actors, sends normal and broad searches, marks a first-time namespace and policy-scope case, and finishes with three deliberate wrong-dimension requests to demonstrate a failure burst. The index remains read-only. The output calls out whether this index returned classification metadata; the sample-movies records may not have such labels, so confidential-record access can be unavailable rather than falsely demonstrated.

```powershell
python api_query_runner.py --random-count 20 --presentation-demo --namespace __default__ --policy examples/api_presentation_policy.example.json --out api-presentation-demo
```

The runner writes:

- `events.jsonl`: standard query events that the existing behavior detector understands. On later runs, this file is used as history automatically.
- `query_report.txt`: readable batch summary with each request’s review checks and any historical account-day alerts.
- `query_reviews.jsonl`: per-request results and the four request-level review categories (sensitive access, namespace scope, broad searches and failure bursts).
- `behavior_findings.jsonl`: flagged account-days from the existing historical detector, when enough history is available.

Ordinary runs have no past history unless `--history-log` points to an existing application event log. The presentation demo creates a synthetic baseline and labels it as such. A real behavior baseline needs multiple prior active days; the persistent three-day check needs 14 usable history days. Example policies are fictional and must be replaced with approved access rules for real monitoring. Keep real API keys, logs and query vectors out of Git.
