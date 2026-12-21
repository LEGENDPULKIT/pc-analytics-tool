"""Generate an entirely fictional assessment rehearsal and measure labelled outcomes."""

from pathlib import Path
from collections import defaultdict
from datetime import date, timedelta
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "sample"
OUT = ROOT / "sample-output"


def persistent_log(path):
    """Add a service with two weeks of history and a three-day plateau."""
    rows = (DATA / "events.jsonl").read_text(encoding="utf8").splitlines()
    for i, volume in enumerate([16] * 14 + [28, 29, 28]):
        day = date(2026, 2, 22) + timedelta(days=i)
        for minute in range(volume):
            rows.append(
                json.dumps(
                    dict(
                        timestamp=f"{day}T09:{minute:02}:00Z",
                        actor="report-worker",
                        actor_type="service",
                        operation="query",
                        collection="help",
                        records_returned=4,
                    )
                )
            )
    path.write_text("\n".join(rows) + "\n", encoding="utf8")


def generate():
    DATA.mkdir(exist_ok=True)
    with (DATA / "records.jsonl").open("w", encoding="utf8") as f:
        for c, size in [("help", 60), ("billing", 30), ("archive", 10)]:
            for i in range(size):
                v = [1, i + 1, 3, 4]
                md = dict(
                    visibility="private", expires_at="2030-01-01", text="Internal guide"
                )
                if c == "help":
                    if i in (20, 21):
                        v = [0] * 4
                    if i in (30, 31):
                        v = [1, 1, 3, 4]
                    if i in (40, 41):
                        md.update(visibility="public", text="Ask desk@example.org")
                    if i == 42:
                        md.update(text="Private desk@example.org")
                    if i == 43:
                        md.update(visibility="public", text="See team page")
                    if i in (50, 51):
                        md.update(expires_at="2025-01-01")
                    if i == 52:
                        md.update(expires_at="2026-03-10")
                print(
                    json.dumps(
                        dict(collection=c, id=f"r{i:03}", values=v, metadata=md)
                    ),
                    file=f,
                )
    with (DATA / "events.jsonl").open("w", encoding="utf8") as f:
        for day in range(1, 11):
            for who in ["sam", "lin", "lee", "ana", "jay", "kim"]:
                c = "help" if who in ("sam", "lin", "lee") else "billing"
                spike = day == 9 and who == "sam"
                for j in range(12 if spike else 2):
                    h = 2 if spike else 9 + j
                    event = dict(
                        timestamp=f"2026-03-{day:02}T{h:02}:{j:02}:00Z",
                        actor="search-api",
                        actor_type="service",
                        end_user=who,
                        operation="fetch" if spike else "query",
                        collection="billing" if spike else c,
                        records_returned=100 if spike else 5,
                    )
                    print(json.dumps(event), file=f)


def evaluate():
    expected = {
        k: {json.dumps(["help", f"r{i:03}"]) for i in pair}
        for k, pair in [
            ("zero_vector", [20, 21]),
            ("duplicate_vector", [30, 31]),
            ("public_email", [40, 41]),
            ("expired", [50, 51]),
        ]
    }
    expected.update(no_reads={"archive"}, activity_shift={"user:sam/2026-03-09"})
    got = defaultdict(set)
    for line in (OUT / "findings.jsonl").read_text().splitlines():
        f = json.loads(line)
        key = f["entity_id"]
        if f["check"] == "activity_shift":
            key += "/" + f["observed_value"]["day"]
        got[f["check"]].add(key)
    assert not got.keys() - expected.keys()
    lines = [
        "# Synthetic validation",
        "",
        "100 records, 130 events, 6 attributed users, 7 training days, 3 evaluation days.",
        "The label unit is a record, collection or actor-day. Exactly one actor-day is anomalous.",
        "Ground truth is defined in demo.py independently of the analyzer.",
        "",
        "| Check | Planted | Caught | Missed | False alarms |",
        "|---|---:|---:|---:|---:|",
    ]
    for k, truth in expected.items():
        lines.append(
            f"| {k} | {len(truth)} | {len(truth & got[k])} | {len(truth - got[k])} | {len(got[k] - truth)} |"
        )
    lines.extend(
        [
            "",
            "These results apply only to this fixture. They do not estimate production accuracy.",
            "Controls include a private email, a public record without an email, repeated zero vectors and an expiry exactly on the review date.",
        ]
    )
    (OUT / "validation.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    assert got == expected


if __name__ == "__main__":
    generate()
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "audit.py"),
            "--records",
            str(DATA / "records.jsonl"),
            "--log",
            str(DATA / "events.jsonl"),
            "--as-of",
            "2026-03-10",
            "--out",
            str(OUT),
        ],
        check=True,
    )
    evaluate()
    print((OUT / "validation.md").read_text())
