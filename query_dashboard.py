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
