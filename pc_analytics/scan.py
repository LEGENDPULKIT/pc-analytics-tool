"""Read-only namespace and ID discovery. Never call the ingestion pipeline."""

from urllib.parse import quote, urlencode
from collections import Counter
import json
import math
from pc_analytics.loader import api


def pages(request):
    token = None
    seen = set()
    while True:
        result = request(token)
        yield result
        page = result.get("pagination") or result.get("Pagination") or {}
        token = page.get("next") if isinstance(page, dict) else page
        token = token or result.get("pagination_token")
        if not token:
            return
        if token in seen:
            raise RuntimeError(
                "Repeated Pinecone page token. Scan stopped to avoid duplicate reads."
            )
        seen.add(token)


def inventory():
    inventory = {}
    for page in pages(
        lambda t: api(
            "/namespaces" + ("?" + urlencode({"pagination_token": t}) if t else "")
        )
    ):
        for item in page.get("namespaces", page.get("Namespaces", [])):
            name = item["name"] or "__default__"
            if name in inventory:
                raise RuntimeError("Namespace repeated during scan")
            count = item.get("record_count", item.get("recordCount"))
            inventory[name] = int(count) if count is not None else None
    return inventory


def scan(
    kind="document",
    field="embedding",
    prefix=None,
    namespaces=None,
    budget=100,
    aliases=None,
):
    if kind not in ("document", "vector") or not math.isfinite(budget) or budget <= 0:
        raise ValueError("Choose document or vector and a positive MB budget.")
    available = inventory()
    selected = list(dict.fromkeys(namespaces or available))
    unknown = set(selected) - available.keys()
    if unknown:
        raise ValueError(f"Unknown namespaces: {sorted(unknown)}")
    if prefix:
        selected = [n for n in selected if n.startswith(prefix + "-")]
    if not selected:
        raise ValueError(
            "No matching namespaces. Verify index host and namespace selection."
        )
    names = {}
    for name in selected:
        if name in (".", ".."):
            raise ValueError("Unsupported namespace path")
        label = (aliases or {}).get(
            name,
            name[len(prefix) + 1 :]
            if prefix
            else ("default" if name == "__default__" else name),
        )
        if not label or label in names:
            raise ValueError(
                "Ambiguous namespace mapping. Use distinct logical collection names."
            )
        names[label] = name
    records = []
    usage = Counter()
    counts = {}

    def meter(reply, action):
        usage[action + "_calls"] += 1
        units = reply.get("usage") or {}
        ru = units.get("read_units", units.get("readUnits"))
        if ru is None:
            usage["unmetered_" + action + "_calls"] += 1
        else:
            usage["reported_" + action + "_ru"] += ru

    for collection, ns in names.items():
        root = "/namespaces/" + quote(ns, safe="") + "/documents/"

        def listing(token):
            if kind == "document":
                return api(
                    root + "list",
                    {"limit": 100, **({"pagination_token": token} if token else {})},
                )
            return api(
                "/vectors/list?"
                + urlencode(
                    {
                        "namespace": ns,
                        "limit": 100,
                        **({"paginationToken": token} if token else {}),
                    }
                )
            )

        seen = set()
        for page in pages(listing):
            meter(page, "list")
            key, idkey = (
                ("documents", "_id") if kind == "document" else ("vectors", "id")
            )
            ids = [item[idkey] for item in page.get(key, [])]
            if len(set(ids)) != len(ids) or seen.intersection(ids):
                raise RuntimeError(
                    "Repeated IDs during scan. Please retry on a stable index."
                )
            seen.update(ids)
            while ids:
                chunk = ids[:100]

                def query():
                    return urlencode({"namespace": ns, "ids": chunk}, doseq=True)

                while kind == "vector" and len(chunk) > 1 and len(query()) > 6500:
                    chunk = chunk[: len(chunk) // 2]
                ids = ids[len(chunk) :]
                response = (
                    api(root + "fetch", {"ids": chunk})
                    if kind == "document"
                    else api("/vectors/fetch?" + query())
                )
                meter(response, "fetch")
                usage["fetch_json_bytes"] += len(
                    json.dumps(response, ensure_ascii=False).encode()
                )
                if usage["fetch_json_bytes"] > budget * 1_000_000:
                    raise ValueError(
                        "Scan exceeded local decoded JSON budget. Narrow namespaces or raise --budget-mb. No partial report generated."
                    )
                found = response.get(key, {})
                for rid in chunk:
                    if rid not in found:
                        raise RuntimeError(
                            "An ID disappeared between list and fetch. Retry on a stable index."
                        )
                    doc = dict(found[rid])
                    if kind == "document":
                        doc.pop("_id", None)
                        vector = doc.pop(field, None)
                        metadata = doc
                    else:
                        vector = doc.get("values")
                        metadata = doc.get("metadata", {})
                    if (
                        not isinstance(vector, list)
                        or not vector
                        or not all(
                            isinstance(v, (int, float)) and math.isfinite(v)
                            for v in vector
                        )
                    ):
                        raise ValueError(
                            f"Missing or invalid dense vector for {ns}/{rid}. Check the vector field ({field}) and index type."
                        )
                    records.append(dict(c=collection, id=rid, v=vector, m=metadata))
        counts[collection] = len(seen)
        if available[ns] is not None and available[ns] != len(seen):
            raise RuntimeError(
                f"{ns}: listed {len(seen)} records but inventory reported {available[ns]}. Retry when stable."
            )
    return records, dict(
        mode="scan",
        index_type=kind,
        namespaces=names,
        counts=counts,
        fetched_records=len(records),
        **usage,
    )


def align_events(events, names, aliases):
    """Accept logical names or exact database namespaces, never merge separate runs."""
    reverse = {ns: c for c, ns in names.items()}
    for event in events:
        value = event["c"]
        event["c"] = reverse.get(value, aliases.get(value, value))
    outside = sorted({e["c"] for e in events} - names.keys())
    if outside:
        raise ValueError(
            f"Log has unmatched collections {outside[:5]}. Select matching namespaces, use --prefix or map 'collections' in --map."
        )
