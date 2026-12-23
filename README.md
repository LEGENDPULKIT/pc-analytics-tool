# PC Analytics Tool

Audit Pinecone collections for duplicate and zero vectors, publicly labelled email addresses, expired records, unused collections and unusual access patterns. Run offline on exports or scan a hosted index with read-only credentials. Behavioral checks use application logs supplied separately.

## Web dashboard

From the project folder with Python 3.11 or newer, run

```sh
python -m pip install -r requirements-web.txt
python dashboard.py
```

Open [PineScope](http://127.0.0.1:8765/). The sample runs offline. Open **Unusual account activity** and choose **View matching requests** to see the logged actor and day. **Export** downloads the assessment files individually. Export before refreshing or starting another audit. The server uses temporary files and keeps no audit history.

Choose **New audit** for local files or a Pinecone read-only scan. Supply the application query log separately for behavior checks. Upload by dimension requires explicit confirmation and can create indexes and write records. Keep the server on loopback for individual use. Requests including multipart overhead must fit within 100 MB. Parquet needs the optional requirements.

### Monitor another application

Open **Live monitor → Connect app**, enter your Pinecone document index host and a service name, and copy the generated token into the server application's secret store as `PINESCOPE_TOKEN`. The application keeps its own read-only `PINECONE_API_KEY`. Use the same computer and route dense searches to the gateway. An example using an existing document ID is

```sh
python examples/gateway_client.py --namespace YOUR_NAMESPACE --record-id YOUR_DOCUMENT --actor test-user
```

The monitor updates as searches complete. Direct queries sent straight to Pinecone bypass it. See [the application integration guide](docs/LIVE_MONITOR.md) for the request format, history, policy, retention and limitations.

In the [live middleware test](docs/results/live-monitor/report.md), one submission produced four distinct searches, three expected alerts and no duplicates.

### Run a live search

See the [controlled live search results](docs/results/query-analyzer/report.md) for examples of broad searches, namespace policy violations and unusual retrieval volume.

Open **Query analyzer** and enter the Pinecone document index host, a read-only key, a physical namespace and an actor label. Choose an existing document ID, a dense JSON vector, raw JSON, or **Batch file (.jsonl)** (up to 25 queries, e.g. [examples/judge_queries_demo.jsonl](examples/judge_queries_demo.jsonl)). Set Top K (1–100) and optionally supply a filter. **Run search** sends the search(es). ID mode first fetches the source vector. Both calls may consume read units. Elapsed time includes network calls.

Under **Fields, policy and prior activity**, choose the field names, optionally attach a policy like [this example](examples/api_access_policy.example.json) and a prior application log with matching actor and namespace names. Use actual prior dates for behavioral scores. The actor label is supplied by the operator. Reviews do not enforce permissions or monitor other applications.

The key clears on submission. Results stay in the current tab until cleared or refreshed. **Export session** saves per-request reviews and events, including failed attempts. **View graph** opens successful activity plus supplied history, and **Restore previous audit** returns to the original inventory. Query flags and behavioral account-day alerts have different scopes.

### Investigate relationships

Open **Relationships** and select **Flagged days only**. In the sample, follow Sam through search-api to the 12 fetches from billing. Select an operation to inspect exact log rows, then choose **Why flagged?** to compare daily scores with the threshold. Users, callers and collections filter the entire log. The graph displays six paths per page.

Paths group requests by actor, caller, operation and collection. Each flagged day stays separate. Other dates are grouped unless you select a date. An alert applies to the account on that day. The graph cannot establish which individual request was malicious. Direct service calls start in the caller column. A missing return count stays unknown.

## Project flow

PineScope has two read-only workflows built on the same analysis engine (`pc_analytics/`):

```mermaid
flowchart TD
    subgraph Batch["1. Batch Audit (stored records + past logs)"]
        A1["Local files or Pinecone scan\n(loader.py / scan.py / dimensions.py)"] --> A2["6 Core Checks\n(audit.py)"]
        A1 --> A3["Behavioral Engine\n(behavior.py + explain.py)"]
        A2 --> A4["findings.jsonl · scorecard.json · report.txt"]
        A3 --> A4
        A4 --> UI["PineScope Web UI\n(dashboard.py + web/)"]
    end

    subgraph Live["2. Live Query Review (real-time searches)"]
        L1["External App / Query Analyzer\n(catalog_demo.py or batch .jsonl)"] --> L2["Local Gateway\n(live_gateway.py / query_dashboard.py)"]
        L2 --> L3["Pinecone Search + 6 Live Rules\n(api_query_runner.py)"]
        L3 --> L4["Sanitized Telemetry + SSE Live Feed"]
        L3 -.-> A3
        L4 -.-> UI
    end
```

- **Batch audit** inspects stored records (`zero_vector`, `duplicate_vector`, `public_email`, `expired`) + past application logs (`no_reads`, `activity_shift`) and writes traceable `findings.jsonl`, `scorecard.json`, and `report.txt`.
- **Live monitor & Query analyzer** route dense searches through the local gateway (`POST /api/v1/search`) or UI (`/api/query`, `/api/query/batch`), run per-request rules (`broad_unfiltered_query`, `namespace_policy_violation`, `sensitive_result_access`, `new_collection`, `failure_burst`, `past_activity_deviation`), strip secrets/vectors/doc IDs from telemetry, and push updates live over SSE.

## CLI quick start

Python 3.11+ is enough for the CLI, sample demo, and tests. Run these commands from the project folder.

```sh
git clone https://github.com/LEGENDPULKIT/pc-analytics-tool.git
cd pc-analytics-tool
python demo.py
python -m unittest discover -v
python dashboard.py
```

For the live middleware demo once `dashboard.py` is running, open a second terminal and run `python start_demo.py` (auto-connects `catalog-demo` using `local_settings.json` and `reviews/controlled-checks/`, saving only the local gateway token to gitignored `.env.demo`).

The offline demo checks 100 fictional records and 130 log events against ten known findings. No credentials are needed for the demo or tests. Keep secrets and live outputs out of Git.

| Output in sample-output/ | Contents |
|---|---|
| findings.jsonl | Individual findings, evidence and explanations |
| scorecard.json | Collection metrics and ranked actors |
| report.txt | Readable summary built from the two files |
| validation.md | Planted, detected, missed and false alerts for the demo |

## Project structure

```text
pc-analytics-tool/
├── audit.py                 # Main CLI & batch audit pipeline (local | scan | load | fetch)
├── dashboard.py             # FastAPI web server (127.0.0.1:8765) for PineScope UI & APIs
├── api_query_runner.py      # Shared read-only Pinecone search + 6 per-request risk checks
├── demo.py                  # Offline fixture generator (sample/) & 10/10 ground-truth check
├── start_demo.py            # One-command helper to connect & start Catalog Demo (port 8768)
├── live_demo.py             # Interactive one-session upload rehearsal (4D document index)
├── pc_analytics/            # Core analytics package
│   ├── loader.py            # Multi-format reader, auto schema inference & safe Pinecone HTTP client
│   ├── scan.py              # Read-only namespace/ID pagination & fetch scanner
│   ├── dimensions.py        # Opt-in --auto-index router for pc-audit-dN indexes
│   ├── behavior.py          # 5-detector chronological anomaly engine (default: persistent)
│   ├── explain.py           # Plain-English narrative generator (review_steps)
│   ├── query_dashboard.py   # Backend for Query analyzer (single & batch .jsonl)
│   └── live_gateway.py      # Loopback proxy (/api/v1/search), idempotency, SSE live stream
├── web/                     # PineScope frontend (vanilla HTML/CSS/JS — no build step)
│   ├── index.html, app.js   # Shell, routing, tables, modals & Export downloads
│   ├── insights.js          # Overview KPIs, SVG timeline, actor modal & finding charts
│   ├── relationships.js     # 4-column interactive flow graph (End user → Caller → Op → Collection)
│   ├── query.js             # Query analyzer UI (ID, vector, raw JSON & batch .jsonl)
│   └── live.js              # Live monitor SSE feed & app token management
├── sample/ & sample-output/ # Fictional fixtures & regenerated batch audit outputs (gitignored)
├── examples/                # Alternate TSV/JSON fixture, policies, gateway_client.py, catalog_demo.py, judge_queries_demo.jsonl
├── tests/                   # 12 offline Python unittest modules (56 tests) + relationships.test.js
├── benchmarks/              # Synthetic workloads, detector comparisons & Redset scripts
├── deliverables/            # Ready-to-submit copies (.md, styled PDFs, outputs & HTML slides)
└── docs/                    # CATALOG.md, ROADMAP.md, DECISIONS.md, LIVE_MONITOR.md, results/, presentation/
```

Generated data stays outside Git. Local demo exports go to `sample-output/`, and private audit runs stay in `reviews/` or the selected output directory. Keep credentials and local settings private.

## Send and review read-only Pinecone queries

Use `api_query_runner.py` with `--random-count` for practice traffic, `--presentation-demo` to exercise history, namespace, broad-query and failed-request checks in one run, or `--queries FILE.jsonl` to run a custom query batch. The demo uses clearly synthetic history and actor labels and never writes index records. The tool saves a readable `query_report.txt` plus JSONL evidence. See [`docs/API_QUERY_RUNNER.md`](docs/API_QUERY_RUNNER.md) for setup and the sensitive-data limitation.

## Reproduce the experiments

The CLI defaults to **persistent**. The CLI option `--detector` also offers `adaptive`, `trend`, `aggregate` and `baseline` for comparisons. Scores prioritize human review. They do not establish malicious intent.

For completed daily logs, try `--detector adaptive` to adjust the alert threshold for peer mismatches and shared volume peaks. The scorecard records each day's threshold and reasons. Use separate runs for unrelated tenants because the shared-peak check groups identities by type within each log. See the [adaptive evaluation](docs/results/adaptive/report.md) and reproduce it with `python -m benchmarks.adaptive` after installing the optional dependencies.

Persistent mode adds a three-day check for sustained request volume or response size to adaptive mode. This check requires 14 historical active days with usable measurements. Shorter logs still receive the other applicable checks. The tool reports evidence for review and never blocks requests. See the [walkthrough and evaluation](docs/results/persistence/report.md).

For the live rehearsal, run `python launcher.py --verify-persistent` with the original demo namespaces already present. Verify the host and sample run prefix before starting the read-only scan. This option generates a fictional application log in `sample/persistent.jsonl`, sets the evaluation start to March 8, 2026 for that file and reviews through March 10. Expect Sam's spike and a separate three-day increase for `report-worker`. The ordinary launcher uses your selected log and its normal chronological split.

| Experiment | Command from project root | Results |
|---|---|---|
| Original synthetic workloads | `python -m benchmarks.benchmark` | [18 runs](docs/results/behavior-results/report.md) |
| Paired detector comparison | `python -m benchmarks.compare_detectors` | [16 fresh workloads](docs/results/detector-comparison/report.md) |
| Real query metadata | Run the paired comparison first, then follow the public study instructions | [Redset analysis](docs/results/public-results/report.md) |
| Fresh Redset validation | After the synthetic comparison, run `python -m benchmarks.validation` | [Controlled comparison and limitations](docs/results/validation/report.md) |

For Parquet or Redset, install the optional dependency with `python -m pip install -r requirements-optional.txt`. Redset © 2024 Amazon, [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). The repository includes aggregate results and attribution. The [source data](https://github.com/amazon-science/redset) has no confirmed attack labels.

## Choose a workflow

| Mode | Inputs | Effect |
|---|---|---|
| Scan Pinecone (read only) | Host, key, index type, optional namespace, log and mapping | Discovers existing records. No dataset or writes. Use a read-only key where possible. |
| Analyze local files | Dataset, optional log and mapping | No network, key or index needed. |
| Upload new dataset and audit | Dataset, index host, type, key and optional log | Explicit confirmation before writing to fresh namespaces. Only use with approved data. |
| Upload by dimension (create or reuse audit indexes) | Dataset, key, optional log and mapping | Detects vector lengths, confirms the destination names and writes to fresh namespaces in dedicated indexes. |

### When the evaluator brings a different vector dimension

1. Run **Analyze local files** with the new dataset and log. Check the dimension counts in the report. Mixed lengths are called out explicitly. Use local mode if upload is not approved or the project lacks capacity.
2. For a known compatible host use **Upload new dataset and audit**. Otherwise choose **Upload by dimension**. Verify that the key belongs to the intended project and review the proposed names before confirming. Leave the prefix empty for fresh namespaces.
3. Inspect `scorecard.json` under `source.routes` for the index, dimension, namespaces and number fetched. For a later read-only scan, use the corresponding host from the Pinecone console and the reported prefix. Scan one index at a time and supply the matching log.

The equivalent CLI command below authorizes index creation and upload. Set `PINECONE_API_KEY` privately. This mode ignores the host setting. It needs permission to list and describe indexes, create missing ones and write and fetch documents.

    python audit.py --mode load --auto-index --records records.jsonl --log events.jsonl --out review

The tool groups nonzero dense vectors by length. It uses only `pc-audit-dN` indexes (for example, `pc-audit-d8`), checks the [dense embedding schema](https://docs.pinecone.io/guides/indexes/create-an-index) and waits for readiness. New indexes use cosine similarity on AWS us-east-1. No padding, truncation, re-embedding or deletion occurs. Zero vectors stay local. For a mixed input, the tool merges fetched records by logical collection and evaluates the log once. Equal dimensions do not establish that embeddings came from the same model.

Automatic routing enforces the [Starter limits](https://docs.pinecone.io/reference/api/database-limits/object-limits) of five indexes per project and 100 namespaces per index, and checks the [dense dimension limit](https://docs.pinecone.io/reference/api/database-limits/operation-limits) of 20,000. Check remaining storage and usage separately. An interrupted operation can leave created indexes or partial uploads. Inspect the project before retrying. See the [8D live verification](docs/results/dimension-validation.md).

**Read-only CLI example.** With PINECONE_HOST and PINECONE_API_KEY already set in your private environment, use the following command. Omit the prefix and log for an inventory-wide scan without behavioral scoring.

    python audit.py --mode scan --prefix RUN_PREFIX --log sample/events.jsonl --as-of 2026-03-10 --out existing-review

Use the prefix printed by a previous upload. The optional live_demo.py script writes a fresh synthetic dataset. It requires a four-dimensional document index with an embedding field.

**Another existing index.** Use its data-plane host and select document or vector. For documents enter the actual dense vector field. Scan all namespaces with the prefix and namespace blank or select one exact namespace. On the CLI repeat --namespace to select several. A run prefix selects names starting with that prefix plus a hyphen and strips it for comparison to the log. A log must reference selected collections, directly or by alias. Filter it first if auditing one namespace. Omit the log to skip behavioral and unused-collection checks.

Scan follows [namespace pages](https://docs.pinecone.io/guides/manage-data/manage-namespaces), [ID pages](https://docs.pinecone.io/guides/manage-data/list-record-ids) and [fetch batches](https://docs.pinecone.io/guides/manage-data/fetch-data). It does not call upsert or delete. Results are in memory. The default scan guard is 100 MB of reserialized fetch JSON, checked after each response. Reads already made can consume quota. Retry on a stable dataset if counts change. This is not a transactional snapshot.

## Walkthrough with new files

For upload runs the zero-vector check is local preflight. Scanning existing data applies all record checks to fetched records. Activity always comes from the local event log.

Run `python audit.py --records records.jsonl --log events.jsonl --out review` to check dimensions and local results before uploading. Use --as-of YYYY-MM-DD for a fixed UTC retention day, --utc-offset 5.5 for IST and --eval-from YYYY-MM-DD to select the first evaluation date. Default review date is today in UTC. With no training days the tool reports unavailable scores.

For approved cloud data set PINECONE_HOST and PINECONE_API_KEY using a private environment or secret manager. Add `--mode load --document-dim 4` for a document index with an embedding field. Match the dimension to the dataset and index. Omit --document-dim for legacy vector indexes. To repeat a read without writing use `--mode fetch --prefix PREFIX` with the original dimension flag and manifest. The prefix is printed at upload. Do not rerun load for the same snapshot. Partial uploads may remain after an interrupted run.

### Files

TSV and NDJSON are also supported. The reader automatically recognizes common ID, vector, collection, timestamp, actor and operation names, including nested fields. For unfamiliar vector names it looks for consistently shaped numeric arrays; if none exist, it can assemble a numeric feature vector from numeric columns. The report records what it inferred and labels assembled features as not verified embeddings. If IDs are absent, local row-based IDs are generated. Metadata-only records can still be audited for governance, with vector checks marked N/A. Pinecone upload and fetch still require a dense vector for every record. For unusual formats and manually selected fields see examples/mapping.json. Mapping keys are canonical names and values are source fields. A dotted path selects a nested JSON field. Use collections to map a physical namespace or event alias to a shared logical label. Try the alternate fixture without credentials

    python audit.py --records examples/products.tsv --log examples/activity.json --map examples/mapping.json --out alternate-review

Use CSV, JSON arrays, JSONL or directories of matching files. Parquet needs optional pyarrow. In CSV encode vector arrays and metadata objects as JSON strings. Examples are in sample/. IDs are optional for local review. Events need timestamp, actor and operation. Include collection, records_returned, actor_type and trusted end_user for full coverage. Missing collections become default. Row numbers refer to one-based parsed events. Map alternate column names with --map mapping.json, for example

    {"records":{"values":"dense","collection":"dataset"},"events":{"actor":"account","timestamp":"when","collection":"dataset"}}

Review report.txt, then findings.jsonl and scorecard.json in the selected output directory. Treat identifiers as sensitive. Do not submit keys or real logs. See the documents in docs/ for scoring, limitations and AI disclosure.

### Cloud limits

Check [remaining quotas](https://docs.pinecone.io/reference/api/database-limits/rate-limits) and [storage](https://docs.pinecone.io/reference/api/database-limits/object-limits) before loading. The 100 MB default estimate (--budget-mb) is a local guard, not an account balance. Use a fresh prefix for each new dataset. This tool never deletes data. [Document upsert](https://docs.pinecone.io/guides/index-data/upsert-data) and [fetch](https://docs.pinecone.io/guides/manage-data/fetch-data) use the field embedding. Metadata must have flat scalar or string-list values. Review the [batch limits](https://docs.pinecone.io/reference/api/database-limits/operation-limits).
