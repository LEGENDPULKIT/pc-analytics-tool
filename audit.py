"""Run a Pinecone snapshot audit or repeatable offline rehearsal."""

import argparse
from collections import Counter
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from textwrap import fill
from struct import pack
import uuid

from pc_analytics.behavior import analyze, bucket, DETECTORS, DEFAULT_DETECTOR
from pc_analytics.loader import read, snapshot, parse_date
from pc_analytics.scan import scan, align_events
from pc_analytics.dimensions import routed_load

EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
CHECKS = ["zero_vector", "duplicate_vector", "public_email", "expired"]


def metric(n, d, unit="% records"):
    return dict(
        value=round(100 * n / d, 3) if d else None, count=n, denominator=d, unit=unit
    )


def vector_bytes(values):
    """Normalize signed zero, including negative values that round to float32 zero."""
    return pack(f"<{len(values)}f", *(0 if abs(x) <= 2**-150 else x for x in values))


def run(
    records,
    events,
    asof,
    cutoff=None,
    inventory=(),
    detector=DEFAULT_DETECTOR,
    utc_offset=0,
):
    findings = []

    def emit(
        area,
        check,
        kind,
        entity,
        observed,
        expected,
        severity,
        confidence,
        evidence,
        explanation,
    ):
        findings.append(
            dict(
                finding_id=f"F{len(findings) + 1:06}",
                area=area,
                check=check,
                entity_type=kind,
                entity_id=entity,
                observed_value=observed,
                expected_value=expected,
                severity=severity,
                confidence=confidence,
                evidence=evidence,
                explanation=explanation,
            )
        )

    profiles, ranking = analyze(events, cutoff, emit, detector, utc_offset)
    recs, logs = bucket(records, "c"), bucket(events, "c")
    shifts = Counter()
    scored = Counter()
    for a in ranking:
        for d in a["days"]:
            if d["score"] is not None:
                scored.update(d["collections"])
                if d["flagged"]:
                    shifts.update(d["collections"])
    output = {}
    for c in sorted(recs.keys() | logs.keys() | set(inventory)):
        data = recs[c]
        counts = Counter()
        seen = {}
        eligible = Counter()
        for r in sorted(data, key=lambda x: x["id"]):
            rid, v, m = r["id"], r["v"], r["m"]

            def flag(check, obs, exp, level, why, other=None):
                counts[check] += 1
                gov = check in ("public_email", "expired")
                emit(
                    "governance" if gov else "data_quality",
                    check,
                    "record",
                    json.dumps([c, rid], ensure_ascii=False),
                    obs,
                    exp,
                    level,
                    0.8 if check == "public_email" else 0.99,
                    [rid] + ([other] if other else []),
                    f"{c} / {rid} — {why}",
                )

            if v is not None:
                raw = vector_bytes(v)
                eligible["vectors"] += 1
                if not any(raw):
                    flag(
                        "zero_vector",
                        0,
                        "nonzero",
                        "high",
                        "All coordinates are zero. Re-embed the source.",
                    )
                else:
                    eligible["duplicate_vector"] += 1
                    digest = sha256(raw).digest()
                    if digest in seen:
                        flag(
                            "duplicate_vector",
                            seen[digest],
                            "unique",
                            "medium",
                            f"Same float32 vector as {seen[digest]}. Compare sources before merging.",
                            seen[digest],
                        )
                    else:
                        seen[digest] = rid
            visibility = str(m.get("visibility", m.get("access", m.get("public")))).strip().lower()
            if visibility in (
                "public",
                "true",
                "private",
                "false",
                "internal",
                "restricted",
            ):
                eligible["public_email"] += 1
                if visibility in ("public", "true") and EMAIL.search(
                    json.dumps(m, ensure_ascii=False)
                ):
                    flag(
                        "public_email",
                        "public label and email pattern",
                        "no public email",
                        "high",
                        "Public label and email-like text in metadata. Verify permissions and redact if needed.",
                    )
            expiry = m.get("expires_at", m.get("expiry_date"))
            if expiry is not None and not isinstance(expiry, bool):
                try:
                    dt = parse_date(str(expiry).strip()).astimezone(timezone.utc).date()
                except (ValueError, TypeError, OverflowError, OSError):
                    continue
                eligible["expired"] += 1
                if dt < asof:
                    flag(
                        "expired",
                        dt.isoformat(),
                        f">= {asof}",
                        "high",
                        f"Expiry {dt} precedes {asof}. Reconcile with retention policy.",
                    )
        eligible["zero_vector"] = eligible["vectors"]
        metrics = {k: metric(counts[k], eligible[k]) for k in CHECKS}
        metrics["activity_shift"] = metric(
            shifts[c], scored[c], "% scored actor-days touching collection"
        )
        # Only explicit retrieval events establish observed usage.
        reads = sum(
            x.get("status") != "failed"
            and x["op"] in ("query", "search", "fetch", "read", "get", "retrieve")
            for x in logs[c]
        )
        unused = bool(events and data and not reads)
        metrics["no_reads"] = dict(
            value=reads if events and data else None,
            unit="read events",
            count=reads,
            denominator=len(logs[c]),
        )
        if unused:
            emit(
                "usage_behavior",
                "no_reads",
                "collection",
                c,
                0,
                ">=1 read",
                "low",
                0.55,
                [data[0]["id"], f"{len(events)} events checked"],
                f"{c} has no observed retrieval in this log. Verify log coverage before archiving.",
            )
        output[c] = dict(records=len(data), events=len(logs[c]), metrics=metrics)
    days = [x["day"] for x in events]
    return findings, dict(
        as_of=str(asof),
        log_range=[min(days), max(days)] if days else [],
        missing_return_counts=sum(x["n"] is None for x in events),
        collections=output,
        actor_risk=ranking,
        baselines=profiles,
    )


def report(folder):
    s = json.loads((folder / "scorecard.json").read_text(encoding="utf8"))
    issues = [
        json.loads(line)
        for line in (folder / "findings.jsonl").read_text(encoding="utf8").splitlines()
    ]
    lines = [
        "PINECONE  /  COLLECTION REVIEW",
        f"Behavior detector {s['baselines'].get('detector', 'baseline')}",
        f"Source {s['source']['mode']}    Retention as of {s['as_of']}",
        f"Log {s['log_range']}    Evaluation from {s['baselines']['eval_from']}    UTC offset {s['utc_offset']}",
        f"{len(issues)} findings  |  {s['missing_return_counts']} events without return counts",
        "N/A means no eligible observations. Risk scores are review priorities, not proof of abuse.",
    ]
    source = s["source"]
    if source.get("input_dimensions"):
        lines.append(
            "Input vectors  "
            + ", ".join(f"{v} at {d}D" for d, v in source["input_dimensions"].items())
        )
        if len(source["input_dimensions"]) > 1:
            lines.append(
                "Mixed dimensions. A single dense field cannot store this dataset. Keep embedding spaces separate."
            )
    coverage = source.get("vector_coverage")
    if coverage and coverage["vectors"] < coverage["records"]:
        if coverage["vectors"]:
            lines.append(
                f"Vectors available for {coverage['vectors']} of {coverage['records']} records."
            )
        else:
            lines.append(
                "No dense vectors detected. Vector checks unavailable; metadata checks still ran."
            )
    auto_mapping = source.get("auto_mapping", {})
    if auto_mapping:
        parts = []
        for kind, columns in auto_mapping.items():
            parts.extend(f"{kind} {field} ← {column}" for field, column in columns.items())
        lines.append("Auto-detected fields  " + "; ".join(parts))
    if source.get("generated_ids"):
        lines.append("Record IDs were generated from row numbers where the input had no ID field.")
    if source.get("constructed_vectors_from"):
        lines.append(
            "Vector values assembled from numeric feature columns: "
            + ", ".join(source["constructed_vectors_from"])
            + ". These are numeric features, not verified model embeddings."
        )
    for route in source.get("routes", []):
        lines.append(
            f"{route['index']}  |  {route['dimension']}D  |  {route['records']} fetched  |  "
            + ("new index" if route["created"] else "reused index")
        )
    if "fetched_records" in source:
        lines.append(
            f"Fetched {source['fetched_records']} records. Reported RU for listing {source.get('reported_list_ru', 0)}, fetch {source.get('reported_fetch_ru', 0)}. See scorecard for coverage."
        )
    if not s["log_range"]:
        lines.append("No log events supplied. Usage and behavioral checks unavailable.")
    elif not s["baselines"]["history_events"]:
        lines.append("WARNING  No training history. Activity scores unavailable.")
    for c, x in s["collections"].items():
        lines.append(f"\n{c}   /   {x['records']} records   /   {x['events']} events")
        for k, m in x["metrics"].items():
            val = "N/A" if m["value"] is None else (str(m["value"]) + " " + m["unit"])
            counts = f" ({m['count']} of {m['denominator']})"
            if k == "no_reads":
                counts = f" ({m['denominator']} collection events)"
            lines.append(f"  {k:20} {val}{counts}")
    alerts = {}
    for f in issues:
        if f["check"] == "activity_shift":
            alerts.setdefault(f["entity_id"], []).append(f)
    if alerts:
        lines.append(
            f"\nACTIVITY TO REVIEW  /  {len(alerts)} account{'s' if len(alerts) != 1 else ''}  /  highest flagged score per account"
        )
        for actor in sorted(
            alerts, key=lambda k: -max(x["observed_value"]["score"] for x in alerts[k])
        )[:10]:
            group = alerts[actor]
            top = max(group, key=lambda x: x["observed_value"]["score"])
            lines.append(
                f"\n  {top['severity'].upper()}  {top['finding_id']}  {actor}  |  {len(group)} flagged day{'s' if len(group) != 1 else ''}"
            )
            steps = top["observed_value"].get("review_steps", [top["explanation"]])
            for i, sentence in enumerate(steps):
                prefix = (
                    "  "
                    if i == 0
                    else "  Review  "
                    if i == len(steps) - 1
                    else "    - "
                )
                lines.append(
                    fill(
                        sentence,
                        width=96,
                        initial_indent=prefix,
                        subsequent_indent=" " * len(prefix),
                    )
                )
            lines.append("  Evidence  " + ", ".join(top["evidence"][:2]))
        if len(alerts) > 10:
            lines.append(
                f"  See findings.jsonl for the other {len(alerts) - 10} accounts."
            )
    lines.append("\nACTORS  /  peak deviation points")
    for a in s["actor_risk"][:10]:
        lines.append(
            f"  {a['actor']}  {a['risk'] if a['risk'] is not None else 'N/A'}  "
            + (
                "Flagged for review"
                if a["actor"] in alerts
                else "No score available"
                if a["risk"] is None
                else "Below alert threshold"
            )
        )
    if any(f["check"] != "activity_shift" for f in issues):
        lines.append("\nOTHER FINDINGS  /  first example per check")
    done = {"activity_shift"}
    for f in sorted(
        issues, key=lambda f: ["high", "medium", "low"].index(f["severity"])
    ):
        if f["check"] not in done:
            lines.append(
                f"  {f['severity'].upper()} {f['finding_id']}  {f['explanation']}"
            )
            done.add(f["check"])
    lines.append(
        "\nSee findings.jsonl for every finding and scorecard.json for all actors and baselines."
    )
    (folder / "report.txt").write_text("\n".join(lines) + "\n", encoding="utf8")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--records")
    p.add_argument("--log")
    p.add_argument("--out", default="out")
    p.add_argument("--map", type=Path)
    p.add_argument(
        "--as-of", type=date.fromisoformat, default=datetime.now(timezone.utc).date()
    )
    p.add_argument("--eval-from", type=date.fromisoformat)
    p.add_argument(
        "--detector",
        choices=DETECTORS,
        default=DEFAULT_DETECTOR,
        help="Behavior detector (default: %(default)s)",
    )
    p.add_argument("--utc-offset", type=float, default=0)
    p.add_argument(
        "--mode", choices=["local", "load", "fetch", "scan"], default="local"
    )
    p.add_argument("--index-type", choices=["document", "vector"], default="document")
    p.add_argument("--vector-field", default="embedding")
    p.add_argument(
        "--namespace",
        action="append",
        help="Exact namespace to scan. Repeat to select more than one.",
    )
    p.add_argument("--prefix")
    p.add_argument(
        "--document-dim",
        type=int,
        help="Dimension for a document index with an embedding field",
    )
    p.add_argument("--budget-mb", type=float, default=100)
    p.add_argument(
        "--auto-index",
        action="store_true",
        help="Load into dedicated pc-audit-dN document indexes, creating missing ones on Starter",
    )
    args = p.parse_args(argv)
    if args.auto_index and (
        args.mode != "load"
        or args.document_dim is not None
        or args.index_type != "document"
    ):
        p.error(
            "--auto-index requires --mode load without --document-dim or legacy vector mode"
        )
    if args.mode == "scan" and args.records:
        p.error("Scan reads existing namespaces directly. Omit --records.")
    if args.mode != "scan" and not args.records:
        p.error("--records is required except in scan mode")
    if args.mode != "scan" and args.namespace:
        p.error("--namespace is for scan only")
    if args.mode == "fetch" and not args.prefix:
        p.error("fetch requires --prefix")
    mapping = json.loads(args.map.read_text(encoding="utf-8-sig")) if args.map else {}
    records = read(args.records, "records", mapping) if args.records else []
    events = read(args.log, "events", mapping, args.utc_offset) if args.log else []
    aliases = mapping.get("collections", {})
    if args.mode == "scan":
        records, source = scan(
            args.index_type,
            args.vector_field,
            args.prefix,
            args.namespace,
            args.budget_mb,
            aliases,
        )
        align_events(events, source["namespaces"], aliases)
    else:
        for event in events:
            event["c"] = aliases.get(event["c"], event["c"])
    if not records and args.mode != "scan":
        p.error("empty data file")
    vector_records = [r for r in records if r.get("v") is not None]
    if args.mode != "local" and len(vector_records) != len(records):
        raise ValueError(
            "Pinecone upload and fetch require a dense vector for every record. "
            "Use local mode for metadata-only datasets."
        )
    dimensions = dict(sorted(Counter(len(r["v"]) for r in vector_records).items()))
    print(
        f"{len(records)} records, vector dimensions {dimensions}, {len(events)} events"
    )
    if len(dimensions) > 1 and args.mode in ("load", "fetch") and not args.auto_index:
        raise ValueError(
            f"Mixed vector dimensions {dimensions}. Use local mode or --mode load --auto-index."
        )
    quarantined = []
    if args.mode in ("load", "fetch"):
        valid = []
        for record in records:
            values = record["v"]
            if not any(vector_bytes(values)):
                quarantined.append(record)
            else:
                valid.append(record)
        records = valid
        if not records:
            p.error("All vectors are zero. Run local mode for the preflight report.")
    if args.auto_index:
        records, source = routed_load(
            records, args.prefix or "audit-" + uuid.uuid4().hex[:10], args.budget_mb
        )
    elif args.mode != "scan":
        records, source = snapshot(
            records,
            args.mode,
            args.prefix or "audit-" + uuid.uuid4().hex[:10],
            args.budget_mb,
            args.document_dim,
        )
    source["input_dimensions"] = dimensions
    source["vector_coverage"] = {
        "vectors": sum(r.get("v") is not None for r in records),
        "records": len(records),
    }
    findings, score = run(
        records,
        events,
        args.as_of,
        str(args.eval_from) if args.eval_from else None,
        set(source.get("namespaces", {})) | {r["c"] for r in quarantined},
        args.detector,
        args.utc_offset,
    )
    if args.mode != "local":
        source.update(fetched_records=len(records), local_rejects=len(quarantined))
        for r in quarantined:
            findings.append(
                dict(
                    finding_id=f"F{len(findings) + 1:06}",
                    area="data_quality",
                    check="zero_vector",
                    entity_type="record",
                    entity_id=json.dumps([r["c"], r["id"]]),
                    observed_value=0,
                    expected_value="nonzero",
                    severity="high",
                    confidence=0.99,
                    evidence=[r["id"]],
                    explanation=f"{r['c']} / {r['id']} — Local preflight found a zero vector. Excluded from Pinecone. Re-embed source.",
                )
            )
        for f in findings:
            f["source"] = (
                "application_log"
                if f["area"] == "usage_behavior"
                else (
                    "local_preflight"
                    if f["check"] == "zero_vector" and args.mode != "scan"
                    else "pinecone_fetch"
                )
            )
        for c, rows in bucket(quarantined, "c").items():
            entry = score["collections"][c]
            entry["metrics"]["zero_vector"] = metric(
                len(rows),
                len(rows) + entry["records"],
                "% input records (local preflight)",
            )
    score.update(source=source, utc_offset=args.utc_offset)
    if mapping.get("_auto_detected"):
        source["auto_mapping"] = mapping["_auto_detected"]
    if mapping.get("_generated_ids"):
        source["generated_ids"] = True
    if mapping.get("_auto_vector_columns", {}).get("records"):
        source["constructed_vectors_from"] = mapping["_auto_vector_columns"]["records"]
    folder = Path(args.out)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "findings.jsonl").write_text(
        "".join(json.dumps(f, allow_nan=False) + "\n" for f in findings),
        encoding="utf8",
    )
    (folder / "scorecard.json").write_text(
        json.dumps(score, indent=2, allow_nan=False), encoding="utf8"
    )
    report(folder)
    print("Review", folder / "report.txt")
    return events


if __name__ == "__main__":
    main()
