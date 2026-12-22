"""Compare adaptive and persistent decisions on the same identity-days."""

import csv
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date

from benchmarks import RESULTS
from benchmarks.adaptive import datasets_for
from benchmarks.download_redset import ROOT
from benchmarks.validation import metrics
from pc_analytics.behavior import bucket

OUT = RESULTS / "persistence"
METHODS = ("adaptive", "persistent")


def augment(events, history):
    """Add one historical median of traffic per day, preserving natural variation."""
    recent = [x for x in events if x["day"] >= history["eval_from"]]
    augmented = events.copy()
    endpoints = []
    for actor, items in bucket(recent, "actor").items():
        own = history["actors"].get(actor)
        if not own or own["active_days"] < 14:
            continue
        extra = round(own["volume"]["median"])
        by_day = bucket(items, "day")
        window = []
        for day in sorted(by_day):
            if (
                window
                and (date.fromisoformat(day) - date.fromisoformat(window[-1])).days != 1
            ):
                window = []
            window.append(day)
            if len(window) == 5:
                for target in window[2:]:
                    batch = by_day[target]
                    augmented.extend(batch[i % len(batch)] for i in range(extra))
                endpoints.append((actor, day))
                window = []
    return augmented, endpoints


def compare(events):
    from benchmarks.public_benchmark import score

    history, before = score(events, "adaptive")
    other, after = score(events, "persistent")
    assert history["actors"] == other["actors"] and before.keys() == after.keys()
    flags = {}
    for key, old in before.items():
        new = after[key]
        assert old["threshold"] == new["threshold"]
        assert not old["flagged"] or new["flagged"]
        assert (old["score"] is None) == (new["score"] is None)
        if old["score"] is not None:
            flags[key] = (old["flagged"], new["flagged"])
    return history, flags


def evaluate(source, datasets):
    totals = Counter()

    def count(test, label, flags):
        for method, flag in zip(METHODS, flags):
            totals[test, method, label, flag] += 1

    for name, events, _, truth in datasets:
        history, flags = compare(events)
        if truth is not None:
            assert set(truth) == set(flags)
            for key, record in truth.items():
                label = int(record["suspicious"])
                count("original", label, flags[key])
                if record["scenario"] == "sustained plateau":
                    count("plateau", label, flags[key])
        else:
            for pair in flags.values():
                count("original", None, pair)
            modified, endpoints = augment(events, history)
            revised, changed = compare(modified)
            assert history["actors"] == revised["actors"]
            assert history["collections"] == revised["collections"]
            for key in endpoints:
                count("injected", 0, flags[key])
                count("injected", 1, changed[key])
            del modified
    rows = []
    for test, method in sorted({key[:2] for key in totals}):
        counts = Counter(
            {
                (label, flag): n
                for (t, m, label, flag), n in totals.items()
                if (t, m) == (test, method)
            }
        )
        row = dict(
            source=source,
            test=test,
            method=method,
            days=sum(counts.values()),
            alerts=sum(n for (_, flag), n in counts.items() if flag),
        )
        if not any(label is None for label, _ in counts):
            row.update(
                metrics(
                    counts[1, True],
                    counts[0, True],
                    counts[1, True] + counts[1, False],
                    counts[0, True] + counts[0, False],
                )
            )
        rows.append(row)
    print(
        source,
        [(r["test"], r["alerts"], r.get("tp"), r.get("fp")) for r in rows],
        flush=True,
    )
    return rows


def run(source):
    return evaluate(source, datasets_for(source, detail=True))


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    sources = [
        f"{group}-{mode}"
        for group in ("synthetic", "fresh", "holdout", "unseen", "final")
        for mode in ("full", "masked")
    ] + ["redset", "redset-earlier"]
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = [row for group in pool.map(run, sources) for row in group]
    with (OUT / "comparison.csv").open("w", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)


if __name__ == "__main__":
    main()
