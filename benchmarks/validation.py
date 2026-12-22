"""Held-out Redset comparison. Run after benchmarks.compare_detectors."""

import csv
from collections import Counter

from benchmarks import RESULTS
from benchmarks.download_redset import ROOT, download
from pc_analytics.loader import read

FRESH = {
    "provisioned": {18: 745528, 159: 1703608, 60: 2446848, 74: 2976386, 136: 4931968},
    "serverless": {182: 649510, 24: 1485947, 105: 3055827, 153: 3231221, 57: 4833682},
}
OUT = RESULTS / "validation"


def metrics(tp, fp, positives, negatives):
    def rate(n, d):
        return round(100 * n / d, 4) if d else None

    return dict(
        tp=tp,
        fp=fp,
        fn=positives - tp,
        tn=negatives - fp,
        precision_pct=rate(tp, tp + fp),
        recall_pct=rate(tp, positives),
        fpr_pct=rate(fp, negatives),
    )


def paired(cases):
    # Each endpoint contributes both its untouched and its changed observation.
    counts = Counter((r["old_alert"], r["new_alert"]) for r in cases)
    return dict(
        **metrics(
            counts[0, 1] + counts[1, 1],
            counts[1, 0] + counts[1, 1],
            len(cases),
            len(cases),
        ),
        newly_flagged=counts[0, 1],
        lost_alerts=counts[1, 0],
        already_flagged=counts[1, 1],
    )


def save(name, rows):
    with (OUT / name).open("w", newline="", encoding="utf8") as file:
        writer = csv.DictWriter(
            file, fieldnames=list(dict.fromkeys(k for r in rows for k in r))
        )
        writer.writeheader()
        writer.writerows(rows)


def main():
    from benchmarks.public_benchmark import assess, redset

    ROOT.mkdir(parents=True, exist_ok=True)
    files = sorted((ROOT.parent / "detector-comparison").glob("*/*/truth.csv"))
    if len(files) != 16:
        raise ValueError("Run python -m benchmarks.compare_detectors first")
    runs, cases = [], []

    def add(*args):
        rows, pairs, _ = assess(*args)
        runs.extend(rows)
        cases.extend(pairs)
        print(*args[:2], len(pairs), flush=True)

    for kind, sizes in FRESH.items():
        for i, size in sizes.items():
            download((kind, i, size))
            name = f"{kind}-{i}"
            events, skipped = redset(ROOT / (name + ".parquet"))
            add("redset", name, events, skipped)
            del events
    for path in files:
        with path.open(encoding="utf8") as file:
            truth = {
                (r["actor"], r["day"]): int(r["suspicious"])
                for r in csv.DictReader(file)
            }
        events = read(next(path.parent.glob("events.*")), "events", {})
        name = "-".join(path.parent.parts[-2:])
        add("synthetic-full", name, events, 0, truth)
        for event in events:
            event["n"] = None
        add("synthetic-masked", name, events, 0, truth)

    totals, trials = [], []
    for source, method in sorted({(r["source"], r["method"]) for r in runs}):
        subset = [r for r in runs if (r["source"], r["method"]) == (source, method)]
        sums = {
            k: sum(r[k] for r in subset)
            for k in subset[0]
            if isinstance(subset[0][k], int)
        }
        if "positives" in sums:
            sums.update(
                metrics(
                    sums["tp"],
                    sums["fp"],
                    sums["positives"],
                    sums["scored"] - sums["positives"],
                )
            )
        totals.append(dict(source=source, method=method, **sums))
    for source in ("redset", "synthetic-masked"):
        for trial in ("burst", "growth", "pooled"):
            rows = [
                r
                for r in cases
                if r["source"] == source and trial in (r["trial"], "pooled")
            ]
            trials.append(
                dict(source=source, trial=trial, pairs=len(rows), **paired(rows))
            )
    OUT.mkdir(parents=True, exist_ok=True)
    save("runs.csv", runs)
    save("totals.csv", totals)
    save("paired.csv", trials)


if __name__ == "__main__":
    main()
