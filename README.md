# PC Analytics Tool

Audit Pinecone collections for duplicate and zero vectors, publicly labelled email addresses, expired records, unused collections and unusual access patterns. Run offline on exports or scan a hosted index with read-only credentials. Behavioral checks use application logs supplied separately.

## Quick start

Python 3.11+ is enough for the CLI and sample. The desktop launcher uses Tk. Run these commands from a terminal.

```sh
git clone https://github.com/LEGENDPULKIT/pc-analytics-tool.git
cd pc-analytics-tool
python demo.py
python -m unittest discover -v
python launcher.py
```

The offline demo checks 100 fictional records and 130 log events against ten known findings. No credentials are needed for the demo or tests. On Windows, **Run Pinecone.cmd** opens the launcher. It defaults to a read-only scan. Paste a key only into the masked field for a cloud operation. Keep secrets and live outputs out of Git.

| Output in sample-output/ | Contents |
|---|---|
| findings.jsonl | Individual findings, evidence and explanations |
| scorecard.json | Collection metrics and ranked actors |
| report.txt | Readable summary built from the two files |
| validation.md | Planted, detected, missed and false alerts for the demo |

## Repository guide

| Location | Purpose |
|---|---|
| [pc_analytics/](pc_analytics/) | Input normalization, Pinecone adapters and behavioral scoring |
| [audit.py](audit.py) and [launcher.py](launcher.py) | Command line and desktop entry points |
| [sample/](sample/) and [examples/](examples/) | Fictional inputs and alternative field mappings |
| [tests/](tests/) | Offline tests with simulated cloud requests |
| [benchmarks/](benchmarks/) | Workload generators and public-data evaluation |
| [docs/](docs/) | [Metric catalog](docs/CATALOG.md), [portability roadmap](docs/ROADMAP.md) and [decisions](docs/DECISIONS.md) |

## Reproduce the experiments

The default detector is `trend`. Compare against `--detector baseline` and `--detector aggregate`. Scores prioritize human review. They do not establish malicious intent.

| Experiment | Command from project root | Results |
|---|---|---|
| Original synthetic workloads | `python -m benchmarks.benchmark` | [18 runs](docs/results/behavior-results/report.md) |
| Paired detector comparison | `python -m benchmarks.compare_detectors` | [16 fresh workloads](docs/results/detector-comparison/report.md) |
| Real query metadata | Run the paired comparison first, then follow the public study instructions | [Redset analysis](docs/results/public-results/report.md) |

For Parquet or Redset, install the optional dependency with `python -m pip install -r requirements-optional.txt`. Redset © 2024 Amazon, [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). The repository includes aggregate results and attribution. The [source data](https://github.com/amazon-science/redset) has no confirmed attack labels.

## Choose a workflow

| Mode | Inputs | Effect |
|---|---|---|
| Scan Pinecone (read only) | Host, key, index type, optional namespace, log and mapping | Discovers existing records. No dataset or writes. Use a read-only key where possible. |
| Analyze local files | Dataset, optional log and mapping | No network, key or index needed. |
| Upload new dataset and audit | Dataset, index host, type, key and optional log | Explicit confirmation before writing to fresh namespaces. Only use with approved data. |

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

TSV and NDJSON are also supported. For columns containing separate numeric coordinates, nested event fields and custom operation names see examples/mapping.json. Mapping keys are canonical names and values are source fields. A dotted path selects a nested JSON field. Only include fields that exist in your input. Use collections to map a physical namespace or event alias to a shared logical label. Try the alternate fixture without credentials

    python audit.py --records examples/products.tsv --log examples/activity.json --map examples/mapping.json --out alternate-review

Use CSV, JSON arrays, JSONL or directories of matching files. Parquet needs optional pyarrow. In CSV encode vectors and metadata as JSON strings. Examples are in sample/. Records require id, values (a dense numeric array), optional collection and flat metadata. Events need timestamp, actor and operation. Include collection, records_returned, actor_type and trusted end_user for full coverage. Missing collections become default. Row numbers refer to one-based parsed events. Map alternate column names with --map mapping.json, for example

    {"records":{"values":"dense","collection":"dataset"},"events":{"actor":"account","timestamp":"when","collection":"dataset"}}

Review report.txt, then findings.jsonl and scorecard.json in the selected output directory. Treat identifiers as sensitive. Do not submit keys or real logs. See the documents in docs/ for scoring, limitations and AI disclosure.

### Cloud limits

Check [remaining quotas](https://docs.pinecone.io/reference/api/database-limits/rate-limits) and [storage](https://docs.pinecone.io/reference/api/database-limits/object-limits) before loading. The 100 MB default estimate (--budget-mb) is a local guard, not an account balance. Use a fresh prefix for each new dataset. This tool never deletes data. [Document upsert](https://docs.pinecone.io/guides/index-data/upsert-data) and [fetch](https://docs.pinecone.io/guides/manage-data/fetch-data) use the field embedding. Metadata must have flat scalar or string-list values. Review the [batch limits](https://docs.pinecone.io/reference/api/database-limits/operation-limits).
