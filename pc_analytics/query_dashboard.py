"""One live search at a time. Sessions live in the requesting browser tab."""

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import api_query_runner as runner
import audit
from pc_analytics.loader import connection, read, parse_date, index_host


def safe_json(raw):
    try:
        return json.loads(raw, parse_constant=lambda _: None)
    except (TypeError, ValueError):
        raise ValueError(
            "Check the JSON syntax in the vector, policy or filter."
        ) from None


def run_query(form, save):
    key = form.get("key", "").strip()
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise ValueError("Enter a valid Pinecone key.")
    host = index_host(form.get("host", "").strip())
    namespace = form.get("namespace", "").strip()
    actor = form.get("actor", "").strip()
    field = form.get("vector_field", "embedding").strip()
    classification = form.get("classification", "classification").strip()
    if not all((host, namespace, actor, field, classification)) or namespace in {
        ".",
        "..",
    }:
        raise ValueError("Enter host, namespace, actor and field names.")
    try:
        k = int(form.get("top_k", "5"))
    except ValueError:
        raise ValueError("Top K must be an integer.") from None
    if not 1 <= k <= 100:
        raise ValueError("Choose 1 to 100 results for interactive review.")
    item = {"top_k": k}
    if form.get("record_id", "").strip():
        item["vector_record_id"] = form["record_id"].strip()
    if form.get("vector", "").strip():
        item["vector"] = safe_json(form["vector"])
    if form.get("filter", "").strip():
        item["filter"] = safe_json(form["filter"])
        if not isinstance(item["filter"], dict):
            raise ValueError("Use a JSON object for the filter.")
    prior = safe_json(form.get("session", "[]"))
    if not isinstance(prior, list) or len(prior) >= 100:
        raise ValueError(
            "Export and clear the session before running more than 100 searches."
        )
    failures = defaultdict(int)
    successful = []
    for e in prior:
        if (
            not isinstance(e, dict)
            or e.get("status") not in ("success", "failed")
            or not isinstance(e.get("end_user"), str)
        ):
            raise ValueError("Invalid session history.")
        user = e["end_user"]
        if e["status"] == "failed":
            failures[user] += 1
        else:
            failures[user] = 0
            successful.append(e)
    with TemporaryDirectory(prefix="query-review-") as tmp:
        folder = Path(tmp)
        history_file = save(form, "log", folder)
        policy_file = save(form, "map", folder)
        settings_path = Path(__file__).resolve().parent.parent / "local_settings.json"
        default_dir = Path(__file__).resolve().parent.parent / "reviews" / "controlled-checks"
        use_defaults = False
        if settings_path.is_file():
            try:
                use_defaults = (
                    json.loads(settings_path.read_text(encoding="utf-8-sig")).get("host", "").strip()
                    == host
                )
            except (OSError, ValueError):
                use_defaults = False
        if not history_file and use_defaults and (default_dir / "history.jsonl").is_file():
            history_file = default_dir / "history.jsonl"
        if not policy_file and use_defaults and (default_dir / "policy.json").is_file():
            policy_file = default_dir / "policy.json"
        policy = (
            safe_json(policy_file.read_text(encoding="utf-8-sig"))
            if policy_file
            else {}
        )
        if not isinstance(policy, dict) or not isinstance(
            policy.get("actors", {}), dict
        ):
            raise ValueError("Policy needs an actors object.")
        for access in policy.get("actors", {}).values():
            if not isinstance(access, dict) or not isinstance(
                access.get("allowed_namespaces", []), list
            ):
                raise ValueError(
                    "Each policy entry needs an object with an optional namespace list."
                )
        history = read(history_file, "events", {}) if history_file else []
        history = [e for e in history if e.get("status") != "failed"]
        recent = runner.read_events_from_rows(successful) if successful else []
        timeline = history + recent
        now = datetime.now(timezone.utc)
        if any(parse_date(e["timestamp"]) > now for e in timeline):
            raise ValueError(
                "History contains future timestamps. Choose a prior activity log."
            )
        known = defaultdict(set)
        for e in timeline:
            known[e["actor"]].add(e["c"])
        with connection(host, key):
            review, event, hits = runner.execute_search(
                item,
                actor,
                namespace,
                now.isoformat(),
                len(prior) + 1,
                policy,
                known,
                failures,
                "query-runner",
                field,
                classification,
            )
        if review["status"] == "failed":
            review["error"] = review["error"].replace(key, "[hidden]")[:450]
        else:
            timeline.extend(runner.read_events_from_rows([event]))
        for i, e in enumerate(timeline, 1):
            e["row"] = i
        findings, score = audit.run([], timeline, now.date(), now.date().isoformat())
        person = next(
            (a for a in score["actor_risk"] if a["actor"] == "user:" + actor), None
        )
        risk = person["days"][-1] if person and person["days"] else None
        if risk and risk["flagged"] and review["status"] == "success":
            review["checks"].append(
                dict(
                    check="past_activity_deviation",
                    severity="high",
                    message=f"Account-day risk {risk['score']} reached the threshold of {risk['threshold']}.",
                )
            )
        review["review"] = bool(review["checks"])
        review["judgement"] = (
            "flagged_for_review"
            if review["review"]
            else ("failed" if review["status"] == "failed" else "no_flag")
        )
        review["policy_configured"] = actor in policy.get("actors", {})
        review["risk"] = risk
        review["history_days"] = len(
            {
                e["day"]
                for e in timeline
                if e["actor"] == "user:" + actor and e["day"] < now.date().isoformat()
            }
        )
        score.update(source={"mode": "queries"}, utc_offset=0)
        (folder / "findings.jsonl").write_text(
            "".join(json.dumps(f) + "\n" for f in findings), encoding="utf8"
        )
        (folder / "scorecard.json").write_text(json.dumps(score), encoding="utf8")
        audit.report(folder)
        files = {
            name: (folder / name).read_text(encoding="utf8")
            for name in ("scorecard.json", "findings.jsonl", "report.txt")
        }
        return dict(
            review=review,
            event=event,
            hits=hits,
            graph=dict(mode="queries", events=timeline, files=files),
        )


def run_query_batch(form, save):
    key = form.get("key", "").strip()
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise ValueError("Enter a valid Pinecone key.")
    host = index_host(form.get("host", "").strip())
    field = form.get("vector_field", "embedding").strip() or "embedding"
    classification = form.get("classification", "classification").strip() or "classification"
    prior = safe_json(form.get("session", "[]"))
    if not isinstance(prior, list) or len(prior) >= 100:
        raise ValueError(
            "Export and clear the session before running more than 100 searches."
        )
    failures = defaultdict(int)
    successful = []
    for e in prior:
        if (
            not isinstance(e, dict)
            or e.get("status") not in ("success", "failed")
            or not isinstance(e.get("end_user"), str)
        ):
            raise ValueError("Invalid session history.")
        user = e["end_user"]
        if e["status"] == "failed":
            failures[user] += 1
        else:
            failures[user] = 0
            successful.append(e)
    with TemporaryDirectory(prefix="query-batch-") as tmp:
        folder = Path(tmp)
        queries_file = save(form, "queries", folder)
        if not queries_file:
            raise ValueError("Choose a .jsonl queries file.")
        raw_lines = [
            line.strip()
            for line in queries_file.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()
        ]
        if not raw_lines:
            raise ValueError("The queries file is empty.")
        if len(raw_lines) > 25:
            raise ValueError("Upload at most 25 queries per batch in the web UI.")
        if len(prior) + len(raw_lines) > 100:
            raise ValueError(
                "Export and clear the session before exceeding 100 searches."
            )
        items = []
        for idx, line in enumerate(raw_lines, 1):
            obj = safe_json(line)
            if not isinstance(obj, dict):
                raise ValueError(f"Query line {idx} must be a JSON object.")
            actor = str(obj.get("actor", "")).strip()
            namespace = str(obj.get("namespace", "")).strip()
            if not actor or not namespace or namespace in {".", ".."}:
                raise ValueError(f"Query line {idx} needs a valid actor and namespace.")
            items.append((actor, namespace, obj))

        history_file = save(form, "log", folder)
        policy_file = save(form, "map", folder)
        settings_path = Path(__file__).resolve().parent.parent / "local_settings.json"
        default_dir = Path(__file__).resolve().parent.parent / "reviews" / "controlled-checks"
        use_defaults = False
        if settings_path.is_file():
            try:
                use_defaults = (
                    json.loads(settings_path.read_text(encoding="utf-8-sig")).get("host", "").strip()
                    == host
                )
            except (OSError, ValueError):
                use_defaults = False
        if not history_file and use_defaults and (default_dir / "history.jsonl").is_file():
            history_file = default_dir / "history.jsonl"
        if not policy_file and use_defaults and (default_dir / "policy.json").is_file():
            policy_file = default_dir / "policy.json"
        policy = (
            safe_json(policy_file.read_text(encoding="utf-8-sig"))
            if policy_file
            else {}
        )
        if not isinstance(policy, dict) or not isinstance(
            policy.get("actors", {}), dict
        ):
            raise ValueError("Policy needs an actors object.")
        for access in policy.get("actors", {}).values():
            if not isinstance(access, dict) or not isinstance(
                access.get("allowed_namespaces", []), list
            ):
                raise ValueError(
                    "Each policy entry needs an object with an optional namespace list."
                )
        history = read(history_file, "events", {}) if history_file else []
        history = [e for e in history if e.get("status") != "failed"]
        recent = runner.read_events_from_rows(successful) if successful else []
        timeline = history + recent
        now = datetime.now(timezone.utc)
        if any(parse_date(e["timestamp"]) > now for e in timeline):
            raise ValueError(
                "History contains future timestamps. Choose a prior activity log."
            )
        known = defaultdict(set)
        for e in timeline:
            known[e["actor"]].add(e["c"])

        runs = []
        new_events = []
        with connection(host, key):
            for offset, (actor, namespace, item) in enumerate(items, 1):
                review, event, hits = runner.execute_search(
                    item,
                    actor,
                    namespace,
                    now.isoformat(),
                    len(prior) + offset,
                    policy,
                    known,
                    failures,
                    "query-runner",
                    field,
                    classification,
                )
                if review["status"] == "failed":
                    review["error"] = review["error"].replace(key, "[hidden]")[:450]
                else:
                    new_events.append(event)
                runs.append((review, event, hits))

        if new_events:
            timeline.extend(runner.read_events_from_rows(new_events))
        for i, e in enumerate(timeline, 1):
            e["row"] = i
        findings, score = audit.run([], timeline, now.date(), now.date().isoformat())
        by_actor = {a["actor"]: a for a in score["actor_risk"]}
        today_iso = now.date().isoformat()
        results = []
        for review, event, hits in runs:
            person = by_actor.get("user:" + review["actor"])
            risk = next(
                (d for d in (person["days"] if person else []) if d["day"] == today_iso),
                None,
            )
            if risk and risk["flagged"] and review["status"] == "success":
                review["checks"].append(
                    dict(
                        check="past_activity_deviation",
                        severity="high",
                        message=f"Account-day risk {risk['score']} reached the threshold of {risk['threshold']}.",
                    )
                )
            review["review"] = bool(review["checks"])
            review["judgement"] = (
                "flagged_for_review"
                if review["review"]
                else ("failed" if review["status"] == "failed" else "no_flag")
            )
            review["policy_configured"] = review["actor"] in policy.get("actors", {})
            review["risk"] = risk
            review["history_days"] = len(
                {
                    e["day"]
                    for e in timeline
                    if e["actor"] == "user:" + review["actor"]
                    and e["day"] < today_iso
                }
            )
            results.append(dict(review=review, event=event, hits=hits))

        score.update(source={"mode": "queries"}, utc_offset=0)
        (folder / "findings.jsonl").write_text(
            "".join(json.dumps(f) + "\n" for f in findings), encoding="utf8"
        )
        (folder / "scorecard.json").write_text(json.dumps(score), encoding="utf8")
        audit.report(folder)
        files = {
            name: (folder / name).read_text(encoding="utf8")
            for name in ("scorecard.json", "findings.jsonl", "report.txt")
        }
        return dict(
            runs=results,
            graph=dict(mode="queries", events=timeline, files=files),
        )
