"""Deterministic behavioral generalization benchmark. Run python -m benchmarks.benchmark."""

import csv
import json
import random
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO

import audit
from pc_analytics.behavior import ALERT, HIGH

ROOT = Path(__file__).resolve().parents[1] / "behavior-results"
SEEDS = [17, 43, 89]
START = date(2026, 5, 1)
HISTORY = 19
DAYS = 28
# name: collections, historical actors, typical daily volume, vector dimensions
SUITES = {
    "control": (["books", "papers"], 12, 6, 4),
    "support": (["cases", "manuals", "faq"], 18, 9, 8),
    "finance": (["invoices", "ledgers", "payroll", "expenses"], 16, 12, 16),
    "shifts": (["triage", "dispatch", "handover"], 15, 7, 12),
    "services": (["inventory", "prices", "stock", "returns"], 10, 16, 6),
    "onboarding": (["handbook", "policies", "benefits"], 12, 4, 10),
}


def save_rows(path, rows):
    with path.open("w", encoding="utf8", newline="") as f:
        if path.suffix == ".csv":
            if not rows:
                return
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        else:
            for row in rows:
                print(json.dumps(row, separators=(",", ":")), file=f)


def generate(suite, seed, folder):
    cols, actors, base, dim = SUITES[suite]
    rng = random.Random(f"{suite}-{seed}")
    records = []
    for c in cols:
        for i in range(160):
            records.append(
                dict(
                    id=f"{c}-{i}",
                    collection=c,
                    values=[round(rng.uniform(-1, 1), 5) for _ in range(dim)],
                    metadata={"visibility": "private", "text": f"{c} item {i}"},
                )
            )
    save_rows(folder / "records.jsonl", records)
    events = []
    labels = []
    # Labels encode scenario intent, independent of model outputs. No labels enter events.
    for d in range(DAYS):
        delta = d - HISTORY
        today = (START + timedelta(days=d)).isoformat()
        for i in range(actors + (4 if suite == "onboarding" and delta >= 0 else 0)):
            name = f"{suite}-{seed}-{i:02}"
            delegated = suite in ("support", "shifts")
            service = suite == "services"
            identity = (
                "user:" if delegated else "service:" if service else "principal:"
            ) + name
            home = i % len(cols)
            c = cols[home]
            hours = [8, 9, 10, 11, 13, 14, 15, 16]
            scenario = "routine"
            op = "query"
            volume = base + (i % 3) - 1
            ret = 6
            suspect = False
            if suite == "finance" and i in (10, 11):
                volume *= 4
                ret = 20
                scenario = "regular analyst"
            if suite == "shifts":
                hours = [(h + 8 * (i % 3)) % 24 for h in range(6, 14)]
                if delta >= 0 and i in (8, 9, 10):
                    hours = [(h + 8) % 24 for h in hours]
                    scenario = "approved rotation"
            if service:
                hours = list(range(24))
                op = "fetch"
                if i == 8:
                    scenario = "scheduled sync"
                    volume *= 3
            if i >= actors:
                scenario = "new employee"
            volume = max(1, round(volume * rng.uniform(0.72, 1.30)))
            if delta >= 0 and suite != "control":
                # Distinct authorized and suspicious activities can have similar traffic.
                if (i, delta) in [(0, 1), (1, 6)]:
                    scenario = "bulk retrieval"
                    suspect = True
                    volume *= 5
                    ret = 42
                    op = "fetch"
                    hours = [2, 3]
                    c = cols[(home + 1) % len(cols)]
                elif i == 2 and delta == 2:
                    suspect = True
                    scenario = "high return count only"
                    ret = 115
                elif i == 3 and delta == 3:
                    suspect = True
                    scenario = "unauthorized collection change"
                    c = cols[(home + 1) % len(cols)]
                elif i == 4 and delta >= 5:
                    suspect = True
                    scenario = "gradual increase"
                    volume = round(base * (1 + 0.25 * (delta - 4)))
                elif i == 5 and delta == 4:
                    scenario = "approved export"
                    volume *= 4
                    ret = 36
                    op = "fetch"
                elif i == 6 and delta == 7:
                    scenario = "approved overtime"
                    hours = [1, 2]
                    volume *= 2
                elif suite == "finance" and i >= 8 and delta == 8:
                    scenario = "month end close"
                    volume *= 3
                elif suite == "shifts" and i == 7 and delta == 1:
                    scenario = "emergency response"
                    volume *= 5
                    ret = 42
                    op = "fetch"
                    hours = [2, 3]
                    c = cols[(home + 1) % len(cols)]
                elif suite == "services" and i == 7 and delta == 0:
                    scenario = "unscheduled service burst"
                    volume *= 8
                    suspect = True
                elif suite == "onboarding" and i == actors and delta == 4:
                    scenario = "new account burst"
                    volume *= 10
                    ret = 75
                    suspect = True
                elif suite == "onboarding" and i == actors + 1 and delta == 0:
                    scenario = "new hire orientation"
                    volume *= 4
            if delta >= 0:
                labels.append(
                    dict(
                        suite=suite,
                        seed=seed,
                        actor=identity,
                        day=today,
                        scenario=scenario,
                        suspicious=int(suspect),
                    )
                )
            for _ in range(volume):
                count = max(1, ret + rng.randint(-2, 2))
                if service and (i == 1 or rng.random() < 0.05):
                    count = None
                events.append(
                    dict(
                        timestamp=f"{today}T{rng.choice(hours):02}:{rng.randrange(60):02}:{rng.randrange(60):02}Z",
                        actor="frontdesk" if delegated else name,
                        actor_type="service" if service or delegated else "person",
                        end_user=name if delegated else None,
                        operation=op,
                        collection=c,
                        records_returned=count,
                    )
                )
    events.sort(key=lambda e: e["timestamp"])
    log = folder / (
        "events.csv"
        if suite in ("finance", "onboarding", "services")
        else "events.jsonl"
    )
    save_rows(log, events)
    save_rows(folder / "truth.csv", labels)
    return log, labels, len(events), len(records)


def evaluate(folder, log, labels):
    out = folder / "audit"
    with redirect_stdout(StringIO()):
        audit.main(
            [
                "--records",
                str(folder / "records.jsonl"),
                "--detector",
                "baseline",
                "--log",
                str(log),
                "--out",
                str(out),
                "--as-of",
                "2026-05-28",
            ]
        )
    score = json.loads((out / "scorecard.json").read_text(encoding="utf8"))
    assert (
        score["baselines"]["eval_from"] == (START + timedelta(days=HISTORY)).isoformat()
    )
    predicted = {}
    for line in (out / "findings.jsonl").read_text(encoding="utf8").splitlines():
        f = json.loads(line)
        if f["check"] == "activity_shift":
            key = f["entity_id"], f["observed_value"]["day"]
            assert key not in predicted and f["evidence"] and f["explanation"]
            predicted[key] = f
    days = {(a["actor"], r["day"]): r for a in score["actor_risk"] for r in a["days"]}
    assert len(days) == len(labels) and set(days) == {
        (r["actor"], r["day"]) for r in labels
    }
    assert set(predicted) == {k for k, r in days.items() if r["flagged"]}
    for label in labels:
        k = label["actor"], label["day"]
        d = days[k]
        assert d["score"] is not None
        flagged = k in predicted
        case = ("T" if flagged == bool(label["suspicious"]) else "F") + (
            "P" if flagged else "N"
        )
        yield dict(
            **label,
            outcome=case,
            score=d["score"],
            severity=predicted[k]["severity"] if flagged else "",
            self_points=d["parts"].get("self"),
            peer_points=d["parts"].get("peer"),
            collection_points=d["parts"].get("collection"),
            reasons=" | ".join(d["reasons"]) or "No scored deviation",
        )


def metrics(rows):
    c = Counter(x["outcome"] for x in rows)
    tp, fn, fp, tn = [c[k] for k in ("TP", "FN", "FP", "TN")]

    def ratio(n, d):
        return round(100 * n / d, 2) if d else None

    return dict(
        TP=tp,
        FN=fn,
        FP=fp,
        TN=tn,
        recall=ratio(tp, tp + fn),
        precision=ratio(tp, tp + fp),
        false_positive_rate=ratio(fp, fp + tn),
        f1=ratio(2 * tp, 2 * tp + fp + fn),
    )


def write_report(s, rows):
    t = s["total"]
    alerts = t["TP"] + t["FP"]
    positives = t["TP"] + t["FN"]
    negatives = t["TN"] + t["FP"]

    def rate(n, d):
        return f"{n}/{d} ({n / d:.2%})" if d else "N/A"

    lines = [
        "# Behavioral detection on unseen synthetic logs",
        "",
        f"Across {len(s['runs'])} test runs, the detector flagged {rate(t['TP'], positives)} suspicious actor-days. "
        f"Of the {alerts} alerts, {rate(t['FP'], alerts)} were false alarms. "
        f"The false-positive rate among legitimate actor-days was {rate(t['FP'], negatives)}.",
        "",
        f"Precision was {rate(t['TP'], alerts)}. F1 was {t['f1']}%. "
        f"{s['FP_actors']} different identities received a false alert. "
        f"High severity included {s['high_severity'].get('FP', 0)} false alerts out of {sum(s['high_severity'].values())}.",
        "",
        "## By workload",
        "",
        "| Workload | Detected / suspicious | Missed | False alarms / legitimate | Precision |",
        "|---|---:|---:|---:|---:|",
    ]
    for name, m in s["by_suite"].items():
        lines.append(
            f"| {name} | {rate(m['TP'], m['TP'] + m['FN'])} | {m['FN']} | {rate(m['FP'], m['FP'] + m['TN'])} | {rate(m['TP'], m['TP'] + m['FP'])} |"
        )
    lines += [
        "",
        "## Scenarios",
        "",
        "A suspicious episode counts as detected if any of its labeled days raised an alert. The gradual increase lasts four days. All other suspicious episodes last one day.",
        "",
        "| Scenario | Label | Actor-days alerted | Episodes detected |",
        "|---|---|---:|---:|",
    ]
    for name, m in s["by_scenario"].items():
        subset = [r for r in rows if r["scenario"] == name]
        label = "suspicious" if subset[0]["suspicious"] else "legitimate"
        ep = s["episodes"].get(name)
        ratio = rate(ep["detected"], ep["total"]) if ep else "—"
        lines.append(
            f"| {name} | {label} | {rate(m['TP'] + m['FP'], len(subset))} | {ratio} |"
        )
    lines += [
        "",
        "## Method and limits",
        "",
        f"{s['records']:,} generated records and {s['events']:,} events across {s['actors']} identities. "
        f"The first {HISTORY} days of each log provided history and the final {DAYS - HISTORY} were evaluated. "
        f"The existing alert threshold was {s['alert']} and high severity started at {s['high']}.",
        "",
        "The benchmark generates synthetic dense records and separate CSV or JSONL event logs. Each workload uses three seeds. Seeds change volumes, returned counts, hours and vectors, but repeat the scenario design. Results are pooled counts, not independent estimates of production performance. The behavioral engine uses log events only. It has no authorization or scheduling feed.",
        "",
        "Ground truth represents scenario intent, including approvals invisible to the detector. The control contains no suspicious events. Finance includes a simulated closing period. Services include missing return counts. Onboarding adds users only after training. A flagged legitimate exception counts as a false alarm even when its activity is unusual.",
        "",
        "Run `python -m benchmarks.benchmark` from the project folder. This rebuilds synthetic fixtures and results locally. No Pinecone calls. Per-run folders contain inputs, truth.csv and the three audit outputs. The detector never receives truth.csv. In errors.csv, FP means a false alarm and FN means a miss. Use the actor and day to find the evidence in each run's scorecard.",
    ]
    (ROOT / "report.md").write_text("\n".join(lines) + "\n", encoding="utf8")


def main():
    ROOT.mkdir(exist_ok=True)
    allrows = []
    runs = []
    for name in SUITES:
        for seed in SEEDS:
            folder = ROOT / name / str(seed)
            folder.mkdir(parents=True, exist_ok=True)
            log, labels, n, r = generate(name, seed, folder)
            rows = list(evaluate(folder, log, labels))
            runs.append(
                dict(suite=name, seed=seed, events=n, records=r, **metrics(rows))
            )
            allrows.extend(rows)
    summary = dict(
        alert=ALERT,
        high=HIGH,
        runs=runs,
        events=sum(x["events"] for x in runs),
        records=sum(x["records"] for x in runs),
        total=metrics(allrows),
        by_suite={},
        by_scenario={},
        by_seed={},
    )
    for key in ["suite", "scenario", "seed"]:
        for v in sorted(set(x[key] for x in allrows)):
            summary["by_" + key][v] = metrics([x for x in allrows if x[key] == v])
    for k in ("TP", "FP", "FN", "TN"):
        summary[k + "_actors"] = len({r["actor"] for r in allrows if r["outcome"] == k})
    summary["actors"] = len({r["actor"] for r in allrows})
    summary["episodes"] = {}
    for scenario in sorted({r["scenario"] for r in allrows if r["suspicious"]}):
        subset = [r for r in allrows if r["scenario"] == scenario]
        summary["episodes"][scenario] = dict(
            total=len({r["actor"] for r in subset}),
            detected=len({r["actor"] for r in subset if r["outcome"] == "TP"}),
        )
    summary["high_severity"] = dict(
        Counter(r["outcome"] for r in allrows if r["severity"] == "high")
    )
    save_rows(ROOT / "actor-days.csv", allrows)
    save_rows(ROOT / "errors.csv", [r for r in allrows if r["outcome"].startswith("F")])
    save_rows(ROOT / "runs.csv", runs)
    (ROOT / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
    write_report(summary, allrows)
    print(summary["total"], ROOT / "report.md")


if __name__ == "__main__":
    main()
