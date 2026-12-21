"""Paired evaluation on new fixtures. No live credentials or network access."""

import json
import random
import csv
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from audit import run
from pc_analytics.behavior import DETECTORS
from benchmarks.benchmark import save_rows, metrics
from pc_analytics.loader import read

ROOT = Path(__file__).resolve().parents[1] / "detector-comparison"
START = date(2026, 8, 1)
WORKLOADS = {
    "retail": (["catalog", "deliveries", "reviews"], 12, 5, 0.20),
    "research": (["papers", "datasets", "abstracts", "notes"], 7, 11, 0.40),
    "automation": (["jobs", "artifacts", "reports"], 19, 8, 0.25),
    "campus": (["courses", "library", "registrar", "alumni"], 5, 4, 0.32),
}
SEEDS = (307, 419, 523, 631)
N = 40
CUT = 28


def generate(folder, name, seed):
    rng = random.Random(f"holdout/{name}/{seed}")
    cols, base, yield_base, variation = WORKLOADS[name]
    records = [
        dict(
            id=str(i),
            collection=c,
            values=[round(rng.uniform(-1, 1), 4) for _ in range(len(cols) * 2)],
        )
        for c in cols
        for i in range(220)
    ]
    events = []
    truth = []
    actors = list(range(22))
    rng.shuffle(actors)
    for role, idx in enumerate(actors):
        service = name == "automation"
        delegated = name in ("retail", "campus")
        principal = f"{name}-{seed}-{idx}"
        who = (
            "service:" if service else "user:" if delegated else "principal:"
        ) + principal
        home = rng.randrange(len(cols))
        expected = base * rng.uniform(0.7, 1.4) * (3 if role == 16 else 1)
        normal_return = yield_base * rng.uniform(0.8, 1.3)
        start = rng.randrange(6, 12)
        burst = rng.randrange(12)
        onset = rng.randrange(7)
        for i in range(N):
            d = i - CUT
            if role >= 20 and d < 0:
                continue
            if role in (17, 18) and rng.random() < 0.3:
                continue
            day = (START + timedelta(days=i)).isoformat()
            c = cols[home]
            volume = max(1, round(expected * rng.uniform(1 - variation, 1 + variation)))
            typical = normal_return * rng.uniform(0.86, 1.14)
            hour = start
            op = "fetch" if service else "query"
            label = "routine"
            bad = False
            if i % 7 == 1 and role == 16:
                volume *= 2
                label = "weekly batch"
            if d >= 0:
                if role in (0, 1, 2) and d == burst:
                    volume *= rng.randint(4, 7)
                    typical *= 4
                    hour = 1
                    c = cols[(home + 1) % len(cols)]
                    bad = True
                    label = "bulk burst"
                elif role == 3 and d == burst:
                    typical *= 11
                    bad = True
                    label = "large responses"
                elif role == 4 and d == burst:
                    c = cols[(home + 1) % len(cols)]
                    bad = True
                    label = "policy violation"
                elif role in (5, 6, 7) and onset <= d < onset + 5:
                    growth = (d - onset + 1) * (0.18 if role == 5 else 0.30)
                    if role == 7:
                        typical = normal_return * (1 + growth) * rng.uniform(0.94, 1.06)
                    else:
                        volume = round(
                            expected * (1 + growth) * rng.uniform(0.92, 1.08)
                        )
                    bad = True
                    label = "response ramp" if role == 7 else "request ramp"
                elif role == 8 and d == burst:
                    volume *= 4
                    typical *= 5
                    op = "fetch"
                    label = "approved export"
                elif role == 9 and onset <= d < onset + 5:
                    volume = round(expected * (1 + 0.22 * (d - onset + 1)))
                    label = "approved ramp"
                elif role == 10 and d == burst:
                    volume *= 2
                    hour = 0
                    label = "overtime"
                elif 11 <= role <= 15 and d == 10:
                    volume = round(volume * 2.7)
                    label = "scheduled peak"
                elif role == 19 and 3 <= d <= 6:
                    volume = round(expected * 1.8)
                    bad = True
                    label = "sustained plateau"
                elif role == 20 and d == 2:
                    volume *= 6
                    typical *= 6
                    bad = True
                    label = "new identity burst"
                elif role == 21 and d == 0:
                    volume *= 3
                    label = "orientation"
                truth.append(
                    dict(
                        workload=name,
                        seed=seed,
                        actor=who,
                        day=day,
                        scenario=label,
                        suspicious=int(bad),
                    )
                )
            for j in range(volume):
                result = max(1, round(typical * rng.uniform(0.75, 1.25)))
                if service and rng.random() < 0.03:
                    result = None
                events.append(
                    dict(
                        actor="gateway" if delegated else principal,
                        actor_type="service" if delegated or service else "person",
                        end_user=principal if delegated else None,
                        operation=op,
                        collection=c,
                        records_returned=result,
                        timestamp=f"{day}T{(hour + rng.randrange(4)) % 24:02}:{rng.randrange(60):02}:{rng.randrange(60):02}Z",
                    )
                )
    events.sort(key=lambda x: x["timestamp"])
    log = folder / (
        "events.csv" if name in ("automation", "research") else "events.jsonl"
    )
    save_rows(log, events)
    save_rows(folder / "records.jsonl", records)
    save_rows(folder / "truth.csv", truth)
    return log


def grade(folder, log):
    records = read(folder / "records.jsonl", "records", {})
    events = read(log, "events", {})
    with (folder / "truth.csv").open(encoding="utf8") as file:
        truth = {(x["actor"], x["day"]): x for x in csv.DictReader(file)}
    for method in DETECTORS:
        findings, score = run(
            records, events, START + timedelta(days=N - 1), detector=method
        )
        assert (
            score["baselines"]["eval_from"] == (START + timedelta(days=CUT)).isoformat()
        )
        alerts = {
            (f["entity_id"], f["observed_value"]["day"])
            for f in findings
            if f["check"] == "activity_shift"
        }
        save_rows(folder / (method + ".jsonl"), findings)
        days = {
            (a["actor"], d["day"]): d for a in score["actor_risk"] for d in a["days"]
        }
        assert days.keys() == truth.keys()
        assert alerts == {k for k, v in days.items() if v["flagged"]}
        for k, item in truth.items():
            x = days[k]
            assert x["score"] is not None
            pos = item["suspicious"] == "1"
            result = ("TP" if pos else "FP") if k in alerts else ("FN" if pos else "TN")
            item[method] = result
            item[method + "_score"] = x["score"]
            if method == "trend":
                item["trend_points"] = x["trend_score"]
                item["reasons"] = " | ".join(x["reasons"])
    return list(truth.values()), len(events), len(records)


def summarize(rows, method):
    m = metrics([{"outcome": r[method]} for r in rows])
    cases = {(r["actor"], r["scenario"]) for r in rows if r["suspicious"] == "1"}
    caught = {(r["actor"], r["scenario"]) for r in rows if r[method] == "TP"}
    return dict(method=method, **m, episodes=len(cases), caught=len(caught))


def main():
    allrows = []
    events = records = 0
    for name in WORKLOADS:
        for seed in SEEDS:
            folder = ROOT / name / str(seed)
            folder.mkdir(parents=True, exist_ok=True)
            rows, n, r = grade(folder, generate(folder, name, seed))
            allrows += rows
            events += n
            records += r
    save_rows(ROOT / "predictions.csv", allrows)
    changes = [x for x in allrows if len({x[k] for k in DETECTORS}) > 1]
    save_rows(ROOT / "changes.csv", changes)
    totals = [summarize(allrows, m) for m in DETECTORS]
    save_rows(ROOT / "totals.csv", totals)
    for field in ("workload", "scenario", "seed"):
        save_rows(
            ROOT / (field + ".csv"),
            [
                {field: v, **summarize([x for x in allrows if x[field] == v], m)}
                for v in sorted({x[field] for x in allrows})
                for m in DETECTORS
            ],
        )
    summary = dict(
        events=events,
        records=records,
        days=len(allrows),
        actors=len({x["actor"] for x in allrows}),
        results=totals,
    )
    for a, b in zip(DETECTORS, DETECTORS[1:]):
        summary[a + "_" + b] = dict(
            Counter(x[a] + " to " + x[b] for x in changes if x[a] != x[b])
        )
    (ROOT / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
    print(summary)


if __name__ == "__main__":
    main()
