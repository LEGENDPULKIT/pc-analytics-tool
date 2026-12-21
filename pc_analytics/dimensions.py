"""Opt-in routing to isolated document indexes for the Pinecone Starter project."""

from collections import defaultdict
import re
import time

from pc_analytics.loader import (
    api,
    check_names,
    request_json,
    snapshot,
    validate_upload,
)


def control(path, body=None):
    return request_json("api.pinecone.io", path, body, "2026-10")


def index_host(name, dimension, create):
    if create:
        control(
            "/indexes",
            {
                "name": name,
                "deployment": {
                    "deployment_type": "managed",
                    "cloud": "aws",
                    "region": "us-east-1",
                },
                "schema": {
                    "fields": {
                        "embedding": {
                            "type": "dense_vector",
                            "dimension": dimension,
                            "metric": "cosine",
                        }
                    }
                },
            },
        )
    for attempt in range(31):
        if attempt:
            time.sleep(2)
        index = control("/indexes/" + name)
        if index.get("status", {}).get("ready"):
            field = (index.get("schema") or {}).get("fields", {}).get("embedding", {})
            if (
                field.get("type") != "dense_vector"
                or field.get("dimension") != dimension
            ):
                raise ValueError(
                    f"Cannot verify the {dimension}D embedding schema of {name}. No records sent."
                )
            host = index.get("host")
            if not host:
                raise ValueError(f"Missing host for {name}")
            return host
    raise RuntimeError(f"{name} is still starting. Wait for readiness before retrying.")


def routed_load(records, prefix, budget):
    if not records or not re.fullmatch("[a-zA-Z0-9_-]{1,40}", prefix):
        raise ValueError("Supply records and a valid namespace prefix")
    groups = defaultdict(list)
    for record in records:
        groups[len(record["v"])].append(record)
    names = {r["c"]: prefix + "-" + r["c"] for r in records}
    total = 0
    for dim, batch in groups.items():
        if not 1 <= dim <= 20000:
            raise ValueError(f"{dim}D exceeds the dense vector limit. Use local mode.")
        total += validate_upload(batch, names, dim, dim, budget)
        check_names({r["c"]: names[r["c"]] for r in batch}, {})
    if total > budget * 1_000_000:
        raise ValueError("Combined dataset exceeds --budget-mb")
    existing = {x["name"] for x in control("/indexes")["indexes"]}
    targets = {d: f"pc-audit-d{d}" for d in sorted(groups)}
    if len(existing | set(targets.values())) > 5:
        raise ValueError(
            "Not enough Starter index slots. Use local mode or a matching existing host. Nothing created."
        )
    hosts = {}
    # Check existing destinations before provisioning missing ones.
    for dim in sorted(targets, key=lambda d: targets[d] not in existing):
        name = targets[dim]
        host = index_host(name, dim, name not in existing)
        stats = api("/describe_index_stats", {}, host=host)
        if stats.get("dimension") and stats["dimension"] != dim:
            raise ValueError(f"Unexpected index dimension for {name}")
        check_names(
            {r["c"]: names[r["c"]] for r in groups[dim]}, stats.get("namespaces", {})
        )
        hosts[dim] = host
    result = []
    source = dict(
        mode="load",
        index_type="document",
        namespaces=names,
        routes=[],
        estimated_record_bytes=total,
        fetch_calls=0,
        reported_fetch_ru=0,
        unmetered_fetch_calls=0,
    )
    for dim, name in targets.items():
        rows, info = snapshot(groups[dim], "load", prefix, budget, dim, host=hosts[dim])
        result.extend(rows)
        for key in ("fetch_calls", "reported_fetch_ru", "unmetered_fetch_calls"):
            source[key] += info[key]
        source["routes"].append(
            dict(
                index=name,
                dimension=dim,
                created=name not in existing,
                records=len(rows),
                namespaces=info["namespaces"],
            )
        )
    return result, source
