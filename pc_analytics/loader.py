"""Read exports and optionally round-trip a fresh, isolated Pinecone snapshot."""

import csv
from copy import deepcopy
import json
import math
import os
import re
import time
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timezone, timedelta
from functools import partial
from itertools import chain, islice
from pathlib import Path
from urllib.parse import urlencode, quote
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError

_credentials = ContextVar("audit_credentials", default=None)


@contextmanager
def connection(host, key):
    """Keep web requests isolated from one another and from CLI credentials."""
    token = _credentials.set((host, key))
    try:
        yield
    finally:
        _credentials.reset(token)


def rows(path):
    path = Path(path)
    if path.is_dir():
        for file in sorted(path.iterdir()):
            if file.suffix.lower() in (
                ".csv",
                ".tsv",
                ".jsonl",
                ".ndjson",
                ".json",
                ".parquet",
            ):
                yield from rows(file)
        return
    if path.suffix.lower() == ".parquet":
        import pyarrow.parquet as pq

        for batch in pq.ParquetFile(path).iter_batches():
            yield from batch.to_pylist()
        return
    with path.open(encoding="utf-8-sig", newline="") as f:
        ext = path.suffix.lower()
        if ext in (".csv", ".tsv"):
            yield from csv.DictReader(f, delimiter="\t" if ext == ".tsv" else ",")
        elif ext == ".json":
            data = json.load(f)
            if isinstance(data, dict):
                for key in ("documents", "vectors"):
                    if isinstance(data.get(key), dict):
                        for rid, item in data[key].items():
                            yield {
                                "id": rid,
                                "namespace": data.get("namespace", "default"),
                                **item,
                            }
                        return
                data = next(
                    (
                        data[k]
                        for k in (
                            "records",
                            "vectors",
                            "documents",
                            "events",
                            "logs",
                            "queries",
                            "data",
                        )
                        if isinstance(data.get(k), list)
                    ),
                    [data],
                )
            yield from data
        else:
            for line in f:
                if line.strip():
                    yield json.loads(line)


def get(row, keys, default=None):
    for k in keys.split():
        if row.get(k) is not None and row[k] != "":
            return row[k]
    return default


def parse_date(x):
    if isinstance(x, datetime):
        dt = x
    elif str(x).isdigit():
        dt = datetime.fromtimestamp(
            int(x) / (1000 if len(str(x)) > 10 else 1), timezone.utc
        )
    else:
        dt = datetime.fromisoformat(str(x))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def mapped(raw, columns, optional=()):
    row = deepcopy(raw)
    for key, source in columns.items():
        if key == source:
            continue
        parts = source.split(".")
        parent = row
        for part in parts[:-1]:
            parent = parent.get(part) if isinstance(parent, dict) else None
        if isinstance(parent, dict):
            parent.pop(parts[-1], None)
    for key, source in columns.items():
        value = raw
        for part in [source] if source in raw else source.split("."):
            if not isinstance(value, dict) or part not in value:
                if key in optional:
                    break
                raise ValueError(
                    f"Missing mapped column {source}. Available fields: {list(raw)[:20]}"
                )
            value = value[part]
        else:
            row[key] = value
    return row


def _field_key(value):
    """Normalize a column name for safe alias matching."""
    value = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(value).strip())
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def _numeric_vector(value):
    """Return a parsed vector for common JSON/CSV encodings, else None."""
    if isinstance(value, str):
        value = value.strip()
        try:
            parsed = json.loads(value) if value.startswith("[") else None
        except json.JSONDecodeError:
            parsed = None
        if parsed is None and any(separator in value for separator in (",", ";", " ")):
            try:
                parsed = [float(x) for x in re.split(r"[,;\s]+", value) if x]
            except ValueError:
                parsed = None
        value = parsed
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        return None
    try:
        parsed = [float(x) for x in value]
    except (TypeError, ValueError):
        return None
    return parsed if all(math.isfinite(x) for x in parsed) else None


def _nested_fields(row, prefix=""):
    fields = {}
    for key, value in row.items():
        name = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, dict):
            fields.update(_nested_fields(value, name))
        else:
            fields[name] = value
    return fields


def infer_columns(samples, kind, explicit=None):
    """Infer common fields and an unfamiliar dense-vector column from sample rows."""
    explicit = dict(explicit or {})
    rows = [dict(x) if isinstance(x, dict) else {"values": x} for x in samples]
    if not rows:
        return explicit, {}, None
    fields = [_nested_fields(row) for row in rows]
    keys = list(dict.fromkeys(k for row in fields for k in row))
    normalized = {}
    for key in keys:
        for alias in {_field_key(key), _field_key(key.rsplit(".", 1)[-1])}:
            normalized.setdefault(alias, []).append(key)

    aliases = {
        "records": {
            "id": ("id", "_id", "record_id", "vector_id", "document_id", "doc_id", "key"),
            "values": ("values", "embedding", "embeddings", "vector", "dense_vector", "dense", "vector_values", "features"),
            "collection": ("collection", "collection_name", "namespace", "namespace_name", "index_name", "index"),
            "metadata": ("metadata", "payload", "attributes", "properties"),
        },
        "events": {
            "timestamp": ("timestamp", "time", "ts", "datetime", "created_at", "event_time", "request_time"),
            "actor": ("actor", "actor_id", "principal", "principal_id", "caller", "user", "user_id", "user_name", "account", "account_name"),
            "operation": ("operation", "op", "action", "method", "query_type", "request_type", "event_type"),
            "collection": ("collection", "collection_name", "namespace", "namespace_name", "index_name", "index"),
            "records_returned": ("records_returned", "returned_count", "result_count", "results_count", "num_results", "returned", "results"),
            "actor_type": ("actor_type", "principal_type", "caller_type"),
            "end_user": ("end_user", "end_user_id", "on_behalf_of", "effective_user", "delegated_user"),
        },
    }
    if kind not in aliases:
        return explicit, {}, None

    inferred = {}
    for canonical, names in aliases[kind].items():
        if canonical in explicit:
            continue
        for name in names:
            matches = normalized.get(_field_key(name), [])
            if matches:
                inferred[canonical] = matches[0]
                break

    # Unknown event schemas can still be inferred from timestamp and category values.
    if kind == "events":
        if "timestamp" not in explicit and "timestamp" not in inferred:
            for key in keys:
                if all(_can_parse_date(row.get(key)) for row in fields):
                    inferred["timestamp"] = key
                    break
        if "operation" not in explicit and "operation" not in inferred:
            operations = {
                "query", "search", "fetch", "read", "get", "retrieve", "upsert",
                "insert", "delete", "update", "write", "describe", "lookup",
                "nearest_neighbor", "knn", "execute", "select",
            }
            candidates = []
            for key in keys:
                values = [row.get(key) for row in fields]
                if all(isinstance(x, str) and x.strip() for x in values):
                    overlap = sum(
                        _field_key(x) in operations
                        or any(_field_key(x).startswith(op + "_") for op in operations)
                        for x in values
                    )
                    if overlap:
                        candidates.append((overlap, key))
            if candidates:
                inferred["operation"] = max(candidates)[1]
        if "collection" not in explicit and "collection" not in inferred:
            for key in keys:
                name = _field_key(key.rsplit(".", 1)[-1])
                if any(word in name for word in ("collection", "namespace", "index", "dataset", "table")):
                    inferred["collection"] = key
                    break
        if "actor" not in explicit and "actor" not in inferred:
            excluded = {
                value for field in ("timestamp", "operation", "collection")
                if (value := inferred.get(field)) is not None
            }
            candidates = []
            for key in keys:
                name = _field_key(key.rsplit(".", 1)[-1])
                if key in excluded or any(word in name for word in ("id", "time", "date", "request", "operation", "action")):
                    continue
                values = [row.get(key) for row in fields]
                if all(isinstance(x, (str, int)) and not isinstance(x, bool) for x in values):
                    distinct = len({str(x) for x in values})
                    if distinct > 1:
                        candidates.append((distinct, key))
            if candidates:
                inferred["actor"] = max(candidates)[1]

    if kind == "records" and "values" not in explicit and "values" not in inferred:
        candidates = []
        for key in keys:
            vectors = [_numeric_vector(row.get(key)) for row in fields]
            if all(v is not None for v in vectors) and len({len(v) for v in vectors}) == 1:
                candidates.append((key, len(vectors[0])))
        if candidates:
            # Prefer the longest dense array; in real exports, short numeric arrays
            # are often labels or auxiliary features next to the embedding.
            candidates.sort(key=lambda x: (-x[1], _field_key(x[0])))
            inferred["values"] = candidates[0][0]

    vector_columns = None
    if kind == "records" and "values" not in explicit and "values" not in inferred:
        protected = {
            "id", "_id", "record_id", "vector_id", "document_id", "doc_id", "key",
            "timestamp", "time", "date", "created_at", "updated_at", "year",
            "label", "class", "target", "category", "type", "count", "index",
        }
        numeric = []
        for key in keys:
            if "." in key:
                continue
            name = _field_key(key.rsplit(".", 1)[-1])
            if (
                name in protected
                or name.endswith("_id")
                or any(
                    word in name
                    for word in ("email", "phone", "price", "count", "date", "time")
                )
            ):
                continue
            values = [row.get(key) for row in fields]
            if any(isinstance(x, bool) for x in values):
                continue
            try:
                parsed = [float(x) for x in values]
            except (TypeError, ValueError):
                continue
            if all(math.isfinite(x) for x in parsed):
                numeric.append(key)
        if numeric:
            vector_columns = numeric
            inferred["values"] = "assembled from numeric columns: " + ", ".join(numeric)

    merged = {**inferred, **explicit}
    if vector_columns:
        merged.pop("values", None)
    return merged, inferred, vector_columns


def _can_parse_date(value):
    text = str(value).strip()
    if text.isdigit() and len(text) < 10:
        return False
    if not text.isdigit() and not isinstance(value, datetime) and not any(
        mark in text for mark in ("-", "/", "T", ":")
    ):
        return False
    try:
        parse_date(value)
        return value is not None and text != ""
    except (ValueError, TypeError, OverflowError, OSError):
        return False


def adapt_value(value):
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: adapt_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [adapt_value(v) for v in value]
    return value


def read(path, kind, mapping, offset=0):
    out = []
    seen = set()
    source_rows = iter(rows(path))
    sample = list(islice(source_rows, 12))
    columns, inferred, vector_columns = infer_columns(
        sample, kind, mapping.get(kind, {})
    )
    if kind == "records" and mapping.get("vector_columns"):
        vector_columns = mapping["vector_columns"]
        inferred.pop("values", None)
        columns.pop("values", None)
    optional = set(inferred) - {"timestamp", "actor", "operation"}
    if inferred:
        mapping.setdefault("_auto_detected", {})[kind] = dict(inferred)
    if vector_columns and not mapping.get("vector_columns"):
        mapping.setdefault("_auto_vector_columns", {})[kind] = vector_columns
    for i, raw in enumerate(chain(sample, source_rows), 1):
        if kind == "records" and isinstance(raw, (list, tuple)):
            raw = {"values": raw}
        if not isinstance(raw, dict):
            raise ValueError(f"{kind} row {i} must be a JSON object or tabular row")
        row = mapped(raw, columns, optional)
        for key in list(row):
            canonical = (
                re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key.strip())
                .replace(" ", "_")
                .lower()
            )
            if canonical not in row and canonical in {
                "id",
                "record_id",
                "vector_id",
                "doc_id",
                "document_id",
                "values",
                "embedding",
                "vector",
                "metadata",
                "payload",
                "collection",
                "namespace",
                "collection_name",
                "index_name",
                "visibility",
                "expires_at",
                "timestamp",
                "actor",
                "actor_type",
                "user_id",
                "actor_id",
                "operation",
                "end_user_id",
                "records_returned",
                "result_count",
            }:
                row[canonical] = row.pop(key)
        if kind == "records" and vector_columns:
            row["values"] = [row.pop(k) for k in vector_columns]
        elif kind == "records" and mapping.get("vector_columns"):
            row["values"] = [row.pop(k) for k in mapping["vector_columns"]]
        c = str(
            get(row, "collection namespace collection_name index_name index", "default")
        )
        if kind == "records":
            c = mapping.get("collections", {}).get(c, c)
            rid = get(row, "id _id record_id vector_id doc_id document_id")
            v = get(row, "values embedding vector")
            if isinstance(v, str):
                try:
                    v = (
                        json.loads(v)
                        if v.strip().startswith("[")
                        else re.split(r"[,;\s]+", v.strip())
                    )
                except json.JSONDecodeError:
                    v = None
            try:
                v = [float(x) for x in v] if isinstance(v, (tuple, list)) else None
                if v is not None and not v:
                    v = None
                if v is not None and not all(math.isfinite(x) for x in v):
                    v = None
            except (ValueError, TypeError):
                v = None
            if rid is None:
                rid = f"row-{i:06}"
                mapping.setdefault("_generated_ids", True)
            rid = str(rid)
            if (c, rid) in seen:
                raise ValueError(f"Duplicate ID {rid} in {c}. Resolve before upsert.")
            seen.add((c, rid))
            md = get(row, "metadata payload", {})
            md = json.loads(md) if isinstance(md, str) else dict(md)
            for k, x in row.items():
                if (
                    k
                    not in "values vector embedding metadata payload id _id record_id vector_id doc_id document_id collection namespace collection_name index_name index".split()
                    and x is not None
                ):
                    md.setdefault(k, x)
            out.append(dict(c=c, id=rid, v=v, m=adapt_value(md)))
        else:
            ts = get(row, "timestamp time ts datetime created_at")
            actor = get(row, "actor actor_id principal service_account user user_id")
            op = get(row, "operation op action method query_type")
            if ts is None or actor is None or op is None:
                raise ValueError(
                    f"Event {i} needs timestamp, actor and operation. Check --map."
                )
            dt = parse_date(ts).astimezone(timezone(timedelta(hours=offset)))
            user = get(row, "end_user end_user_id on_behalf_of effective_user")
            service = str(get(row, "actor_type principal_type", "")).lower() in (
                "service",
                "service_account",
                "app",
            ) or bool(row.get("service_account"))
            group = (
                "user" if user is not None else ("service" if service else "principal")
            )
            who = group + ":" + str(user if user is not None else actor)
            n = get(
                row,
                "records_returned returned_count result_count results_count num_results returned results",
            )
            if isinstance(n, list):
                n = len(n)
            n = int(n) if n is not None else None
            if n is not None and n < 0:
                raise ValueError(f"Negative returned count in event {i}")
            status = str(row.get("status")).strip().lower()
            failed = status in {"failed", "failure", "error", "denied", "aborted"}
            out.append(
                dict(
                    c=c,
                    actor=who,
                    via=str(actor),
                    via_type="service" if service else "principal",
                    group=group,
                    op=mapping.get("operations", {})
                    .get(str(op), str(op))
                    .strip()
                    .lower(),
                    **({"status": "failed"} if failed else {}),
                    n=n,
                    day=dt.date().isoformat(),
                    timestamp=dt.isoformat(),
                    hour=dt.hour,
                    row=i,
                )
            )
    return out


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def index_host(host):
    host = host.removeprefix("https://").rstrip("/")
    if not re.fullmatch(r"[a-zA-Z0-9.-]+\.svc\.[a-zA-Z0-9.-]+\.pinecone\.io", host):
        raise ValueError("Use the index host from the Pinecone console")
    return host


def api(path, body=None, version="2026-07", *, host=None):
    current = _credentials.get()
    host = index_host(host or (current[0] if current else os.environ["PINECONE_HOST"]))
    return request_json(host, path, body, version)


def request_json(host, path, body, version):
    current = _credentials.get()
    key = current[1] if current else os.environ["PINECONE_API_KEY"]
    request = Request(
        "https://" + host + path,
        data=None if body is None else json.dumps(body, allow_nan=False).encode(),
        headers={
            "Api-Key": key,
            "X-Pinecone-Api-Version": version,
            "Content-Type": "application/json",
        },
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=45) as resp:
            return json.loads(resp.read() or b"{}")
    except HTTPError as e:
        detail = e.read(4096).decode("utf8", "replace").replace(key, "[hidden]")
        stage = path.split("?")[0].split("/")[-1]
        if e.code == 400 and "version" in detail.lower() and version == "2026-07":
            return request_json(host, path, body, "2026-10")
        if (
            e.code == 400
            and "version" in detail.lower()
            and version == "2026-10"
            and host != "api.pinecone.io"
        ):
            return request_json(host, path, body, "2026-01.alpha")
        safe = (
            re.sub(r"[a-zA-Z0-9_-]{22,}", "[hidden]", detail)[:360]
            if e.code == 400
            else ""
        )
        raise RuntimeError(
            f"Pinecone HTTP {e.code} during {stage} ({version}) {safe}"
        ) from None


def snapshot(records, mode, prefix, budget, document_dim=None, *, host=None):
    """Never delete data. Insert only in fresh namespaces. Fetch only supplied IDs."""
    groups = defaultdict(list)
    for r in records:
        groups[r["c"]].append(r)
    if mode == "local":
        return records, dict(mode="local", read_units=0)
    if not records or not re.fullmatch("[a-zA-Z0-9_-]{1,40}", prefix):
        raise ValueError("Need records and an alphanumeric run prefix")

    send_request = partial(api, host=host) if host else api
    stats = send_request("/describe_index_stats", {})
    names = {c: prefix + "-" + c for c in groups}
    existing = stats.get("namespaces", {})
    total = validate_upload(
        records, names, stats.get("dimension") or document_dim, document_dim, budget
    )
    if mode == "load":
        check_names(names, existing)
    return transfer(groups, mode, prefix, names, document_dim, total, send_request)


def validate_upload(records, names, dimension, document_dim, budget):
    total = 0
    for r in records:
        if document_dim and any(
            k == "embedding" or not k or k.startswith("_") or len(k.encode()) > 64
            for k in r["m"]
        ):
            raise ValueError("Invalid or reserved document field name")
        if len(r["v"]) != dimension:
            raise ValueError(f"Expected dimension {dimension}. Check record {r['id']}")
        if len(r["id"].encode()) > 512 or len(names[r["c"]].encode()) > 512:
            raise ValueError("ID or namespace too long")
        if len(json.dumps(r["m"], allow_nan=False).encode()) > 39000:
            raise ValueError("Metadata too large for demo loader")
        if any(
            k.startswith("$")
            or not (
                isinstance(x, (str, bool, int, float))
                or isinstance(x, list)
                and all(isinstance(y, str) for y in x)
            )
            for k, x in r["m"].items()
        ):
            raise ValueError(
                "Pinecone mode requires flat metadata with scalar values or string lists"
            )
        total += 4 * len(r["v"]) + len(json.dumps(r["m"])) + len(r["id"].encode()) + 128
    if not math.isfinite(budget) or budget <= 0 or total > budget * 1_000_000:
        raise ValueError(
            "Estimated data exceeds --budget-mb. Check remaining storage and egress."
        )
    return total


def check_names(names, existing):
    if set(names.values()) & existing.keys() or len(names) + len(existing) > 100:
        raise ValueError(
            "Use a fresh prefix and stay within the Starter namespace limit"
        )


def transfer(groups, mode, prefix, names, document_dim, total, api):
    if mode == "load":
        print("Loading new namespaces with prefix", prefix, flush=True)
        for c, group in groups.items():

            def send(batch):
                if document_dim:
                    reply = api(
                        f"/namespaces/{quote(names[c], safe='')}/documents/upsert",
                        {"documents": batch},
                    )
                    if reply.get("errors") or reply.get(
                        "upserted_count", len(batch)
                    ) != len(batch):
                        raise RuntimeError("Incomplete document upsert")
                    return
                reply = api("/vectors/upsert", dict(namespace=names[c], vectors=batch))
                if reply.get("upsertedCount") != len(batch):
                    raise RuntimeError("Incomplete upsert")

            batch, size = [], 0
            for r in group:
                item = (
                    dict(_id=r["id"], embedding=r["v"], **r["m"])
                    if document_dim
                    else dict(id=r["id"], values=r["v"], metadata=r["m"])
                )
                length = len(json.dumps(item)) + 2
                if batch and (size + length > 1_800_000 or len(batch) >= 500):
                    send(batch)
                    batch, size = [], 0
                batch.append(item)
                size += length
            if batch:
                send(batch)
    result, ru, missing, calls = [], 0, 0, 0
    for c, group in groups.items():
        start = 0
        while start < len(group):
            chunk = [r["id"] for r in group[start : start + 100]]
            while (
                len(urlencode({"ids": chunk, "namespace": names[c]}, doseq=True)) > 6500
            ):
                chunk = chunk[: len(chunk) // 2]
            start += len(chunk)
            for wait in [0, 1, 2, 4, 8, 16]:
                if wait:
                    time.sleep(wait)
                reply = (
                    api(
                        f"/namespaces/{quote(names[c], safe='')}/documents/fetch",
                        {"ids": chunk},
                    )
                    if document_dim
                    else api(
                        "/vectors/fetch?"
                        + urlencode({"namespace": names[c], "ids": chunk}, doseq=True)
                    )
                )
                calls += 1
                units = reply.get("usage", {}).get(
                    "read_units" if document_dim else "readUnits"
                )
                if units is None:
                    missing += 1
                else:
                    ru += units
                found = reply.get("documents" if document_dim else "vectors", {})
                if all(k in found for k in chunk):
                    break
            else:
                raise RuntimeError(
                    f"Incomplete snapshot in {names[c]}. Retry --mode fetch with same prefix."
                )
            for k in chunk:
                if document_dim:
                    doc = dict(found[k])
                    doc.pop("_id", None)
                    result.append(dict(id=k, c=c, v=doc.pop("embedding"), m=doc))
                    continue
                result.append(
                    dict(
                        id=k, c=c, v=found[k]["values"], m=found[k].get("metadata", {})
                    )
                )
    return result, dict(
        mode=mode,
        namespaces=names,
        fetch_calls=calls,
        reported_fetch_ru=ru,
        unmetered_fetch_calls=missing,
        estimated_record_bytes=total,
    )
