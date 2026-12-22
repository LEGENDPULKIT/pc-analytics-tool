"""Noncommercial classroom evaluation. See public-results/report.md for interpretation."""

import csv
from datetime import date

import pyarrow.parquet as pq

from pc_analytics.behavior import analyze, bucket
from benchmarks.download_redset import FILES, ROOT
from pc_analytics.loader import read

OUT = ROOT.parent / "public-results"
DETECTORS = ("baseline", "aggregate", "trend")


def redset(path):
    cols = ["user_id", "database_id", "arrival_timestamp", "query_type", "was_aborted"]
    table = pq.read_table(path, columns=cols)
    events = []
    for batch in table.to_batches(max_chunksize=25000):
        for row in batch.to_pylist():
            if row["was_aborted"]:
                continue
            ts = row["arrival_timestamp"]
            actor = str(row["user_id"])
            events.append(
                dict(
                    actor="principal:" + actor,
                    via=actor,
                    c=str(row["database_id"]),
                    op=row["query_type"].lower(),
                    n=None,
                    group="principal",
                    day=ts.date().isoformat(),
                    hour=ts.hour,
                    row=len(events) + 1,
                )
            )
    return events, len(table) - len(events)


def score(events, method):
    flags = []
    history, rank = analyze(events, None, lambda *args: flags.append(args), method)
    days = {(u["actor"], d["day"]): d for u in rank for d in u["days"]}
    assert sum(d["flagged"] for d in days.values()) == len(flags)
    return history, days


def assess(source, instance, events, skipped, truth=None, *, methods=DETECTORS):
    out = []
    cases = []
    evidence = []
    for method in methods:
        profile, days = score(events, method)
        known = [k for k, v in days.items() if v["score"] is not None]
        flagged = {k for k in known if days[k]["flagged"]}
        stats = dict(
            source=source,
            instance=instance,
            method=method,
            queries=len(events),
            excluded_aborted=skipped,
            actors=len({x["actor"] for x in events}),
            databases=len({x["c"] for x in events}),
            eval_from=profile["eval_from"],
            eval_events=profile["evaluated_events"],
            actor_days=len(days),
            scored=len(known),
            alerts=len(flagged),
            high=sum(days[k]["score"] >= 10 for k in known),
            flagged_actors=len({a for a, _ in flagged}),
            added_by_trend=sum(days[k]["daily_score"] < 6 for k in flagged),
        )
        if truth is not None:
            assert set(days) == set(truth) and len(known) == len(days)
            stats.update(
                tp=len(flagged & truth.keys()) - sum(not truth[k] for k in flagged),
                fp=sum(not truth[k] for k in flagged),
                positives=sum(truth.values()),
            )
        if method == "adaptive":
            suppressed = {k for k in known if days[k]["score"] >= 6} - flagged
            stats["suppressed"] = len(suppressed)
            if truth is not None:
                stats["lost_tp"] = sum(truth[k] for k in suppressed)
        out.append(stats)
    if source == "synthetic-full":
        return out, cases, evidence
    for k in sorted(days):
        d = days[k]
        if d["flagged"] and source == "redset":
            evidence.append(
                dict(
                    instance=instance,
                    actor=k[0],
                    day=k[1],
                    score=d["score"],
                    reasons=" | ".join(d["reasons"]),
                )
            )
    # Both experiments add events only in memory, in the evaluation window.
    # Same dates and completeness checks in both sources. No detector tuning.
    test = [x for x in events if x["day"] >= profile["eval_from"]]
    batches = bucket(test, "actor")
    for trial, factors in [("burst", [5]), ("growth", [1.25, 1.5, 2])]:
        augmented = events.copy()
        endpoints = []
        for actor, actor_events in batches.items():
            own = profile["actors"].get(actor)
            if not own or own["active_days"] < 5:
                continue
            by_day = bucket(actor_events, "day")
            window = []
            for day in sorted(by_day):
                if (
                    window
                    and (date.fromisoformat(day) - date.fromisoformat(window[-1])).days
                    != 1
                ):
                    window = []
                window.append(day)
                # Two unchanged days between modified windows prevent carryover.
                if len(window) < len(factors) + 2:
                    continue
                targets = window[2:]
                window = []
                if truth and any(truth[actor, t] for t in targets):
                    continue
                for t, f in zip(targets, factors):
                    batch = by_day[t]
                    extra = round((f - 1) * len(batch))
                    augmented.extend((batch * int(f))[:extra])
                endpoints.append((actor, day))
        if endpoints:
            after, changed = score(augmented, methods[-1])
            assert all(
                profile[k] == after[k] for k in profile if k != "evaluated_events"
            )
            assert set(days) == set(changed)
            for k in endpoints:
                cases.append(
                    dict(
                        source=source,
                        instance=instance,
                        trial=trial,
                        actor=k[0],
                        day=k[1],
                        before=days[k]["score"],
                        after=changed[k]["score"],
                        old_alert=int(days[k]["flagged"]),
                        new_alert=int(changed[k]["flagged"]),
                        **(
                            dict(
                                fixed_old=int(days[k]["score"] >= 6),
                                fixed_new=int(changed[k]["score"] >= 6),
                            )
                            if methods[-1] == "adaptive"
                            else {}
                        ),
                    )
                )
        del augmented
    return out, cases, evidence


def save(name, rows):
    with (OUT / name).open("w", newline="", encoding="utf8") as file:
        writer = csv.DictWriter(
            file, fieldnames=list(dict.fromkeys(k for r in rows for k in r))
        )
        writer.writeheader()
        writer.writerows(rows)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    runs, cases, evidence = [], [], []

    def add(result):
        for target, rows in zip((runs, cases, evidence), result):
            target.extend(rows)

    for kind, files in FILES.items():
        for num in files:
            instance = f"{kind}-{num}"
            events, skipped = redset(ROOT / (instance + ".parquet"))
            add(assess("redset", instance, events, skipped))
            print(instance, len(events), "complete", flush=True)
            del events
    files = sorted((ROOT.parent / "detector-comparison").glob("*/*/truth.csv"))
    assert len(files) == 16
    for file in files:
        with file.open(encoding="utf8") as f:
            truth = {
                (x["actor"], x["day"]): int(x["suspicious"]) for x in csv.DictReader(f)
            }
        events = read(next(file.parent.glob("events.*")), "events", {})
        instance = "-".join(file.parent.parts[-2:])
        add(assess("synthetic-full", instance, events, 0, truth))
        for x in events:
            x["n"] = None
        add(assess("synthetic-masked", instance, events, 0, truth))
    save("runs.csv", runs)
    save("perturbations.csv", cases)
    save("alerts.csv", evidence)
    totals = []
    for source in ("redset", "synthetic-full", "synthetic-masked"):
        for method in DETECTORS:
            subset = [
                r for r in runs if r["source"] == source and r["method"] == method
            ]
            totals.append(
                dict(
                    source=source,
                    method=method,
                    **{
                        k: sum(r[k] for r in subset)
                        for k in subset[0]
                        if isinstance(subset[0][k], int)
                    },
                )
            )
    results = []
    for source in ("redset", "synthetic-masked"):
        for trial in ("burst", "growth"):
            subset = [x for x in cases if x["source"] == source and x["trial"] == trial]
            clean = [x for x in subset if not x["old_alert"]]
            results.append(
                dict(
                    source=source,
                    trial=trial,
                    endpoints=len(subset),
                    previously_unflagged=len(clean),
                    new_alerts=sum(x["new_alert"] for x in clean),
                )
            )
    save("totals.csv", totals)
    save("response.csv", results)
    print((OUT / "totals.csv").read_text(), (OUT / "response.csv").read_text())


if __name__ == "__main__":
    main()
