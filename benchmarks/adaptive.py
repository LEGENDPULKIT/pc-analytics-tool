"""Compare fixed and adaptive decisions on identical scored days."""

import csv
from tempfile import TemporaryDirectory
from pathlib import Path

from benchmarks.compare_detectors import generate, WORKLOADS, SEEDS
from benchmarks import RESULTS
from benchmarks.download_redset import FILES, ROOT, download
from benchmarks.validation import FRESH, metrics, paired
from pc_analytics.loader import read

OUT = RESULTS / "adaptive"


def summarize(source, runs, cases):
    rows = []
    for fixed in (True, False):

        def add(key):
            return sum(r[key] for r in runs)

        base = dict(source=source, detector="trend" if fixed else "adaptive")
        alerts = add("alerts") + fixed * add("suppressed")
        result = dict(
            **base, test="original", observations=add("scored"), alerts=alerts
        )
        if "tp" in runs[0]:
            tp = add("tp") + fixed * add("lost_tp")
            result.update(
                metrics(
                    tp, alerts - tp, add("positives"), add("scored") - add("positives")
                )
            )
        rows.append(result)
        for trial in ("burst", "growth", "pooled"):
            subset = [r for r in cases if trial in ("pooled", r["trial"])]
            if not subset:
                continue
            if fixed:
                subset = [
                    dict(old_alert=r["fixed_old"], new_alert=r["fixed_new"])
                    for r in subset
                ]
            rows.append(
                dict(**base, test=trial, observations=2 * len(subset), **paired(subset))
            )
    return rows


def datasets_for(source, *, detail=False):
    from benchmarks.public_benchmark import redset

    def simulations(seeds, masked):
        with TemporaryDirectory() as tmp:
            for workload in WORKLOADS:
                for seed in seeds:
                    log = generate(Path(tmp), workload, seed)
                    events = read(log, "events", {})
                    if masked:
                        for e in events:
                            e["n"] = None
                    with (Path(tmp) / "truth.csv").open(encoding="utf8") as stream:
                        truth = {
                            (r["actor"], r["day"]): (
                                r if detail else int(r["suspicious"])
                            )
                            for r in csv.DictReader(stream)
                        }
                    yield f"{workload}-{seed}", events, 0, truth

    if source.startswith("redset"):
        files = FRESH if source == "redset" else FILES
        for kind, sizes in files.items():
            for i, size in sizes.items():
                download((kind, i, size))
                name = f"{kind}-{i}"
                yield name, *redset(ROOT / (name + ".parquet")), None
        return
    seeds = {
        "synthetic": SEEDS,
        "fresh": (811, 929, 1061, 1163),
        "holdout": (1277, 1381, 1493, 1559),
        "unseen": (1709, 1811, 1931, 2027),
        "final": (2161, 2281, 2333, 2467),
    }[source.split("-")[0]]
    yield from simulations(seeds, source.endswith("masked"))


def evaluate_source(source):
    from benchmarks.public_benchmark import assess

    def evaluate(source, datasets):
        runs, cases = [], []
        for name, events, skipped, truth in datasets:
            stats, pairs, _ = assess(
                source + "-controlled",
                name,
                events,
                skipped,
                truth,
                methods=("adaptive",),
            )
            runs.extend(stats)
            cases.extend(pairs)
        results = summarize(source, runs, cases)
        print(
            source,
            [
                (r["test"], r.get("alerts"), r.get("tp"), r.get("fp"))
                for r in results
                if r["source"] == source
            ],
            flush=True,
        )
        return results

    return evaluate(source, datasets_for(source))


def main():
    from concurrent.futures import ProcessPoolExecutor

    ROOT.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    sources = (
        "synthetic-full",
        "fresh-full",
        "synthetic-masked",
        "fresh-masked",
        "redset",
        "redset-earlier",
        "holdout-full",
        "holdout-masked",
    )
    with ProcessPoolExecutor(max_workers=3) as pool:
        results = [r for group in pool.map(evaluate_source, sources) for r in group]
    with (OUT / "comparison.csv").open("w", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=list(dict.fromkeys(k for r in results for k in r))
        )
        writer.writeheader()
        writer.writerows(results)


if __name__ == "__main__":
    main()
