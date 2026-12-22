"""Run read-only Pinecone document searches and review their access risk.

The runner accepts query vectors (or fetches a stored vector by document ID),
records a standard application event log for audit.py, and writes per-request
review findings. It never writes to Pinecone.
"""

import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import random
from time import perf_counter
from urllib.parse import quote

from pc_analytics.behavior import DEFAULT_DETECTOR, DETECTORS, analyze
from pc_analytics.loader import api, parse_date, read
from pc_analytics.scan import pages


LEVELS = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3, "secret": 4}
SENSITIVE = {"confidential", "restricted", "secret"}


def jsonl(path):
    with Path(path).open(encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, 1):
            if line.strip():
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"Invalid JSON on line {line_number}: {exc}"
                    ) from None


def append_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")


def write_query_report(
    output, reviews, behavior_findings, history, cutoff, presentation_demo=False
):
    flagged = [item for item in reviews if item.get("review")]
    historical_days = {
        item["day"] for item in history if cutoff and item["day"] < cutoff
    }
    lines = [
        "PINECONE API QUERY REVIEW",
        *(
            [
                "PRESENTATION SCENARIO: synthetic history and test actor labels; index records were not modified."
            ]
            if presentation_demo
            else []
        ),
        f"Searches in this batch: {len(reviews)}",
        f"Flagged for review: {len(flagged)}",
        f"No flags: {len(reviews) - len(flagged)}",
        "",
        (
            f"Past-activity baseline: available from {len(historical_days)} earlier active day(s)."
            if historical_days
            else "Past-activity baseline: unavailable; no earlier activity dates were supplied."
        ),
        "A flag is a prompt to investigate, not proof of misuse.",
        (
            "Sensitive-data check: classification metadata was returned by this index."
            if any(item.get("classification_metadata_present") for item in reviews)
            else "Sensitive-data check: unavailable; the returned records had no classification field."
        ),
        "",
        "REQUESTS",
    ]
    for item in reviews:
        result = item.get(
            "judgement", "flagged_for_review" if item.get("review") else "no_flag"
        )
        lines.append(
            f"{item['query_number']:03d} | {item['actor']} | {item['namespace']} | "
            f"{item['status']} | {item['returned_count']} results | {result}"
        )
        for check in item.get("checks", []):
            lines.append(f"      - {check['check']}: {check['message']}")
        if item.get("error"):
            lines.append(f"      - Error: {item['error']}")
    lines.append("")
    lines.append(f"Historical account-day alerts: {len(behavior_findings)}")
    if behavior_findings:
        for finding in behavior_findings:
            lines.append(
                f"- {finding[3]}: {finding[4]['day']}, score {finding[4]['score']:.3f} "
                f"({finding[5]['alert']} threshold)"
            )
    else:
        lines.append("- None raised in this batch.")
    (Path(output) / "query_report.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def write_presentation_history(path):
    """Create clearly synthetic prior activity for a repeatable demo baseline."""
    now = datetime.now(timezone.utc).date()
    rows = []
    profiles = (("sam", "help", 10), ("ana", "__default__", 8), ("lee", "billing", 6))
    for age in range(14, 0, -1):
        day = now - timedelta(days=age)
        for actor, namespace, returned in profiles:
            for request in range(2):
                timestamp = datetime.combine(
                    day, datetime.min.time(), timezone.utc
                ).replace(hour=9 + request)
                rows.append(
                    {
                        "timestamp": timestamp.isoformat(),
                        "actor": "query-runner",
                        "actor_type": "service",
                        "end_user": actor,
                        "operation": "query",
                        "collection": namespace,
                        "records_returned": returned,
                    }
                )
    Path(path).write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def record_usage(response, metrics, name):
    if metrics is not None:
        usage = response.get("usage") or {}
        units = usage.get("read_units", usage.get("readUnits"))
        metrics[name] = units if isinstance(units, (int, float)) else None


def fetch_vector(namespace, record_id, field, metrics=None):
    response = api(
        f"/namespaces/{quote(namespace, safe='')}/documents/fetch",
        {"ids": [record_id]},
        "2026-10",
    )
    record_usage(response, metrics, "fetch_ru")
    documents = response.get("documents", {})
    if isinstance(documents, list):
        document = next(
            (x for x in documents if x.get("_id", x.get("id")) == record_id), None
        )
    else:
        document = documents.get(record_id)
    document = document or {}
    values = document.get(field)
    if values is None:
        values = (document.get("fields") or {}).get(field)
    if not isinstance(values, list) or not values:
        raise ValueError(
            f"Fetched document {record_id!r} has no vector field {field!r}"
        )
    return values


def random_query_plan(namespace, count, actors, seed, presentation_demo=False):
    root = f"/namespaces/{quote(namespace, safe='')}/documents/"

    def listing(token):
        body = {"limit": 100}
        if token:
            body["pagination_token"] = token
        return api(root + "list", body, "2026-10")

    ids = []
    for page in pages(listing):
        documents = page.get("documents", page.get("Documents", []))
        ids.extend(str(item.get("_id", item.get("id"))) for item in documents)
    ids = [value for value in ids if value and value != "None"]
    if not ids:
        raise ValueError(f"No documents found in namespace {namespace!r}")

    generator = random.Random(seed)
    plan = []
    for i in range(count):
        # One in five requests deliberately uses a broad top_k to exercise the review rule.
        top_k = 60 if (i + 1) % 5 == 0 else generator.choice((5, 10, 20))
        if presentation_demo:
            actor = "sam" if i < 12 else "ana" if i < count - 4 else "lee"
        else:
            actor = generator.choice(actors)
        plan.append(
            {
                "actor": actor,
                "namespace": namespace,
                "vector_record_id": generator.choice(ids),
                "top_k": top_k,
            }
        )
    if presentation_demo:
        for _ in range(3):
            plan.append(
                {
                    "actor": "lee",
                    "namespace": namespace,
                    "vector_record_id": generator.choice(ids),
                    "top_k": 5,
                    "_force_failure": True,
                }
            )
    return plan, len(ids)


def search(
    namespace, vector, top_k, vector_field, query_filter, include_fields, metrics=None
):
    body = {
        "top_k": top_k,
        "score_by": [
            {"type": "dense_vector", "fields": [vector_field], "values": vector}
        ],
        "include_fields": include_fields,
    }
    if query_filter is not None:
        body["filter"] = query_filter
    response = api(
        f"/namespaces/{quote(namespace, safe='')}/documents/search", body, "2026-10"
    )
    record_usage(response, metrics, "search_ru")
    result = response.get("result", response)
    if not isinstance(result, dict):
        raise ValueError("Unexpected Pinecone search response: result is not an object")
    if "hits" in result:
        hits = result["hits"]
    elif "matches" in result:
        hits = result["matches"]
    elif "documents" in result:
        hits = result["documents"]
    else:
        keys = ", ".join(sorted(str(key) for key in result)) or "none"
        raise ValueError(f"Unexpected Pinecone search response; result keys: {keys}")
    if not isinstance(hits, list):
        raise ValueError("Pinecone search response did not contain a hit list")
    return hits


def actor_policy(actor, policy):
    actors = policy.get("actors", {})
    return actors.get(actor, {}) if isinstance(actors, dict) else {}


def review_hit_sensitivity(hits, actor, namespace, policy, field):
    levels = []
    for hit in hits:
        fields = hit.get("fields", hit.get("metadata", {})) or {}
        value = str(fields.get(field, "")).strip().lower()
        if value in SENSITIVE:
            levels.append(value)
    if not levels:
        return None, []
    needed = max(LEVELS[level] for level in levels)
    access = actor_policy(actor, policy)
    clearance = str(access.get("clearance", "")).lower()
    allowed = access.get("allowed_namespaces")
    unauthorized = clearance not in LEVELS or needed > LEVELS[clearance]
    unauthorized = unauthorized or (allowed is not None and namespace not in allowed)
    if clearance not in LEVELS and (allowed is None or namespace in allowed):
        return None, [
            {
                "check": "sensitive_result_access",
                "severity": "medium",
                "message": "Sensitive results returned. No matching clearance is configured.",
                "count": len(levels),
                "maximum_classification": max(levels, key=LEVELS.get),
            }
        ]
    label = (
        "access to confidential/restricted results"
        if not unauthorized
        else "sensitive results beyond configured access policy"
    )
    return unauthorized, [
        {
            "check": "sensitive_result_access",
            "severity": "high" if unauthorized else "medium",
            "message": label,
            "count": len(levels),
            "maximum_classification": max(levels, key=LEVELS.get),
        }
    ]


def event(timestamp, caller, actor, namespace, returned):
    dt = parse_date(timestamp).astimezone(timezone.utc)
    return {
        "timestamp": dt.isoformat(),
        "actor": caller,
        "actor_type": "service",
        "end_user": actor,
        "operation": "query",
        "collection": namespace,
        "records_returned": returned,
    }


def execute_search(
    item,
    actor,
    namespace,
    timestamp,
    number,
    policy,
    known_collections,
    failures,
    caller,
    vector_field,
    classification_field,
    broad_top_k=50,
    failure_burst=3,
    *,
    delegated=True,
):
    """Execute one document search. The dashboard and CLI share these checks."""
    vector = item.get("vector")
    record_id = item.get("vector_record_id")
    if (vector is None) == (record_id is None):
        raise ValueError("Specify a vector or a stored document ID.")
    if vector is not None and (
        not isinstance(vector, list)
        or not vector
        or any(type(x) not in (int, float) or not math.isfinite(x) for x in vector)
    ):
        raise ValueError("Expected a nonempty JSON array of finite numbers.")
    top_k = int(item.get("top_k", 10))
    if not 1 <= top_k <= 10000:
        raise ValueError("top_k must be between 1 and 10000.")
    query_filter = item.get("filter")
    if query_filter is not None and not isinstance(query_filter, dict):
        raise ValueError("A filter must be a JSON object.")
    flags, metrics, matches = [], {}, []
    internal_actor = ("user:" if delegated else "service:") + actor
    seen = known_collections.get(internal_actor, set())
    if seen and namespace not in seen:
        flags.append(
            {
                "check": "new_collection",
                "severity": "medium",
                "message": "First observed access to this namespace in supplied history.",
            }
        )
    allowed = actor_policy(actor, policy).get("allowed_namespaces")
    if allowed is not None and namespace not in allowed:
        flags.append(
            {
                "check": "namespace_policy_violation",
                "severity": "high",
                "message": "Namespace is outside this actor's configured allowlist.",
            }
        )
    if top_k >= broad_top_k and not query_filter:
        flags.append(
            {
                "check": "broad_unfiltered_query",
                "severity": "medium",
                "message": f"Unfiltered search requested top_k={top_k}.",
            }
        )
    review = dict(
        query_number=number,
        timestamp=timestamp,
        actor=actor,
        namespace=namespace,
        top_k=top_k,
        filtered=bool(query_filter),
        checks=flags,
        metrics=metrics,
        has_prior_access=bool(seen),
        classification_count=0,
    )
    started = perf_counter()
    try:
        if record_id is not None:
            vector = fetch_vector(namespace, str(record_id), vector_field, metrics)
        if item.get("_force_failure"):
            vector = vector + [0.0]
        hits = search(
            namespace,
            vector,
            top_k,
            vector_field,
            query_filter,
            [classification_field],
            metrics,
        )
        for h in hits:
            fields = h.get("fields", h.get("metadata")) or {}
            label = fields.get(classification_field, h.get(classification_field))
            if label is not None:
                review["classification_count"] += 1
            matches.append(
                dict(
                    id=h.get("_id", h.get("id")),
                    score=h.get("_score", h.get("score")),
                    classification=label,
                )
            )
        _, sensitive = review_hit_sensitivity(
            [{"fields": {classification_field: m["classification"]}} for m in matches],
            actor,
            namespace,
            policy,
            classification_field,
        )
        flags.extend(sensitive)
        review.update(
            status="success",
            returned_count=len(hits),
            classification_metadata_present=bool(review["classification_count"]),
            evidence_ids=[m["id"] for m in matches[:10]],
        )
        failures[actor] = 0
        known_collections.setdefault(internal_actor, set()).add(namespace)
    except (RuntimeError, ValueError, OSError) as exc:
        failures[actor] += 1
        matches = []
        review.update(status="failed", returned_count=None, error=str(exc))
        if failures[actor] >= failure_burst:
            flags.append(
                {
                    "check": "failure_burst",
                    "severity": "high",
                    "message": f"At least {failure_burst} consecutive calls failed for this account.",
                }
            )
    metrics["elapsed_ms"] = round((perf_counter() - started) * 1000, 1)
    review["review"] = bool(flags)
    logged = event(timestamp, caller, actor, namespace, review["returned_count"])
    if not delegated:
        logged.pop("end_user")
    logged["status"] = review["status"]
    return review, logged, matches


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", help="JSONL query plan")
    parser.add_argument(
        "--random-count", type=int, help="Generate this many random read-only searches"
    )
    parser.add_argument(
        "--presentation-demo",
        action="store_true",
        help="Use synthetic history and controlled risk cases",
    )
    parser.add_argument(
        "--namespace", default="__default__", help="Namespace used in random mode"
    )
    parser.add_argument(
        "--actors",
        default="sam,ana,jay,kim,lee,lin",
        help="Comma-separated demo actor labels",
    )
    parser.add_argument(
        "--seed", type=int, default=42, help="Seed for repeatable random selection"
    )
    parser.add_argument("--host", help="Pinecone index host; defaults to PINECONE_HOST")
    parser.add_argument("--caller", default="query-runner", help="Calling service name")
    parser.add_argument("--vector-field", default="embedding")
    parser.add_argument("--classification-field", default="classification")
    parser.add_argument("--policy", help="JSON access policy keyed by end-user name")
    parser.add_argument("--history-log", help="Past application events JSON/JSONL/CSV")
    parser.add_argument("--out", default="api-query-review")
    parser.add_argument("--broad-top-k", type=int, default=50)
    parser.add_argument("--failure-burst", type=int, default=3)
    parser.add_argument("--detector", choices=DETECTORS, default=DEFAULT_DETECTOR)
    args = parser.parse_args(argv)
    if bool(args.queries) == bool(args.random_count):
        parser.error("choose exactly one of --queries or --random-count")
    if args.random_count is not None and not 1 <= args.random_count <= 50:
        parser.error("--random-count must be between 1 and 50")
    if args.broad_top_k < 1 or args.failure_burst < 2:
        parser.error("--broad-top-k must be positive and --failure-burst at least 2")

    host = args.host
    if host:
        import os

        os.environ["PINECONE_HOST"] = host
    policy = (
        json.loads(Path(args.policy).read_text(encoding="utf-8")) if args.policy else {}
    )
    output = Path(args.out)
    output.mkdir(parents=True, exist_ok=True)
    if args.presentation_demo and args.random_count is None:
        parser.error("--presentation-demo requires --random-count")
    if args.presentation_demo and args.random_count < 15:
        parser.error("presentation demo needs --random-count of at least 15")
    if args.presentation_demo:
        history_path = output / "presentation-history.jsonl"
        write_presentation_history(history_path)
    else:
        history_path = (
            Path(args.history_log) if args.history_log else output / "events.jsonl"
        )
    history = read(history_path, "events", {}) if history_path.exists() else []
    history = [e for e in history if e.get("status") != "failed"]
    known_collections = defaultdict(set)
    for item in history:
        known_collections[item["actor"]].add(item["c"])
    if not history:
        known_collections = defaultdict(set)

    new_events, reviews = [], []
    failures = defaultdict(int)
    if args.random_count is not None:
        actors = [name.strip() for name in args.actors.split(",") if name.strip()]
        if not actors:
            parser.error("--actors must include at least one name")
        query_items, inventory_count = random_query_plan(
            args.namespace, args.random_count, actors, args.seed, args.presentation_demo
        )
        print(
            f"Generated {len(query_items)} searches from {inventory_count} documents "
            f"in namespace {args.namespace!r} (seed {args.seed})."
        )
    else:
        query_items = jsonl(args.queries)
    for number, item in enumerate(query_items, 1):
        actor = str(item.get("actor", "")).strip()
        namespace = str(item.get("namespace", "")).strip()
        timestamp = item.get("timestamp") or datetime.now(timezone.utc).isoformat()
        if not actor or not namespace:
            raise ValueError(f"Query line {number} needs actor and namespace")
        review, logged, _ = execute_search(
            item,
            actor,
            namespace,
            timestamp,
            number,
            policy,
            known_collections,
            failures,
            args.caller,
            args.vector_field,
            args.classification_field,
            args.broad_top_k,
            args.failure_burst,
        )
        reviews.append(review)
        new_events.append(logged)
        print(
            f"{number}: {actor} -> {namespace}: {review['status']}, {review['returned_count']} hits"
        )

    # Analyze the combined timeline; only evaluation dates can be flagged.
    completed = read_events_from_rows(
        [e for e in new_events if e["status"] == "success"]
    )
    events = history + completed
    cutoff = min((e["day"] for e in completed), default=None)
    behavior_findings = []
    if history and cutoff:
        analyze(
            events,
            cutoff,
            lambda *finding: behavior_findings.append(finding),
            args.detector,
        )
        flagged = {
            (f[3], f[4]["day"]) for f in behavior_findings if f[1] == "activity_shift"
        }
        for review in reviews:
            key = (
                "user:" + review["actor"],
                parse_date(review["timestamp"]).date().isoformat(),
            )
            if review["status"] == "success" and key in flagged:
                review["checks"].append(
                    {
                        "check": "past_activity_deviation",
                        "severity": "high",
                        "message": "This account-day exceeded the historical behavior threshold",
                    }
                )
                review["review"] = True
    for review in reviews:
        review["review"] = bool(review["checks"])
        review["judgement"] = (
            "flagged_for_review"
            if review["review"]
            else ("failed" if review["status"] == "failed" else "no_flag")
        )
    append_jsonl(output / "events.jsonl", new_events)
    append_jsonl(output / "query_reviews.jsonl", reviews)
    if behavior_findings:
        append_jsonl(
            output / "behavior_findings.jsonl",
            [
                {
                    "area": a,
                    "check": c,
                    "entity_type": t,
                    "entity_id": i,
                    "observed_value": o,
                    "expected_value": x,
                    "severity": s,
                    "confidence": conf,
                    "evidence": e,
                    "explanation": m,
                }
                for a, c, t, i, o, x, s, conf, e, m in behavior_findings
            ],
        )
    write_query_report(
        output, reviews, behavior_findings, history, cutoff, args.presentation_demo
    )
    if not history:
        print(
            "Past-activity scoring is unavailable until earlier active days are logged."
        )
    print(f"Saved query reviews and audit events under {output.resolve()}")


def read_events_from_rows(rows):
    """Normalize freshly collected rows with the same loader as the audit CLI."""
    import tempfile

    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", suffix=".jsonl", delete=False
    ) as stream:
        temp_path = Path(stream.name)
        for row in rows:
            stream.write(json.dumps(row) + "\n")
    try:
        return read(temp_path, "events", {})
    finally:
        temp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
