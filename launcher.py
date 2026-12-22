"""Interactive audit launcher. Upload is a separate opt-in mode."""

import os
import json
import sys
from datetime import datetime
from pathlib import Path
from tkinter import Tk, StringVar, ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText
import threading
from queue import Queue, Empty
import audit
import api_query_runner
from pc_analytics.behavior import DEFAULT_DETECTOR, DETECTORS
from live_demo import HOST, SETTINGS

ROOT = Path(__file__).resolve().parent
AUTO = "Upload by dimension (create or reuse audit indexes)"
MODES = {
    "Scan Pinecone (read only)": "scan",
    "Send random API query batch (read only)": "query",
    "Presentation demo (controlled risk cases)": "demo",
    "Analyze local files": "local",
    "Upload new dataset and audit": "load",
    AUTO: "load",
}


def launch(verify=False, persistence_demo=False, dimension_demo=False):
    root = Tk()
    root.title(
        "Pinecone analytics — Persistent detection"
        if persistence_demo
        else "Pinecone analytics"
    )
    root.geometry("820x760")
    root.minsize(680, 680)
    root.columnconfigure(1, weight=1)
    root.rowconfigure(19, weight=1)
    fields = {}
    widgets = {}

    def row(label, value="", options=None, pick=None, hidden=False):
        i = len(fields) + 1
        fields[label] = v = StringVar(value=value)
        title = ttk.Label(root, text=label)
        title.grid(row=i, column=0, padx=12, pady=4, sticky="w")
        box = (
            ttk.Combobox(root, textvariable=v, state="readonly", values=options)
            if options
            else ttk.Entry(root, textvariable=v, show="*" if hidden else "")
        )
        box.grid(row=i, column=1, padx=5, pady=4, sticky="ew")
        widgets[label] = [title, box]
        if pick:

            def browse():
                path = (
                    filedialog.askdirectory()
                    if pick == "dir"
                    else filedialog.askopenfilename(
                        filetypes=[
                            (
                                "Data files",
                                "*.jsonl *.json *.csv *.tsv *.ndjson *.parquet",
                            ),
                            ("All files", "*"),
                        ]
                    )
                )
                if path:
                    v.set(path)

            b = ttk.Button(root, text="Browse", command=browse)
            b.grid(row=i, column=2, padx=12)
            widgets[label].append(b)
        return v

    ttk.Label(root, text="Pinecone analytics", font=("Segoe UI", 16, "bold")).grid(
        row=0, column=0, columnspan=3, padx=12, pady=10, sticky="w"
    )
    mode = row("Mode", AUTO if dimension_demo else next(iter(MODES)), list(MODES))
    freight = ROOT / "reviews/evaluator-rehearsal/freight"
    if dimension_demo:
        root.title("Pinecone analytics — 8D freight test")
    row("Dataset", str(freight / "records.csv") if dimension_demo else "", pick="file")
    sample_log = ROOT / (
        "sample/persistent.jsonl" if persistence_demo else "sample/events.jsonl"
    )
    if persistence_demo:
        from demo import persistent_log

        persistent_log(sample_log)
    row(
        "Query log",
        str(freight / "events.csv")
        if dimension_demo
        else str(sample_log)
        if verify
        else "",
        pick="file",
    )
    row("Behavior detector", DEFAULT_DETECTOR, list(DETECTORS))
    row("Column mapping", pick="file")
    row("Report folder", str(ROOT / "reviews"), pick="dir")
    row(
        "Review date",
        "2026-06-30" if dimension_demo else "2026-03-10" if verify else "",
    )
    row("Index host", HOST)
    index = row("Index type", "document", ["document", "vector"])
    row("Vector field", "embedding")
    row("Namespace", "")
    row(
        "Run prefix",
        SETTINGS.get("prefix", "") if verify and not dimension_demo else "",
    )
    row("API key", hidden=True)
    row("Query count", "20")
    row("Access policy", str(ROOT / "examples/api_access_policy.example.json"), pick="file")
    hint = StringVar()
    ttk.Label(root, textvariable=hint, wraplength=650).grid(
        row=16, column=0, columnspan=3, sticky="w", padx=12, pady=8
    )

    def refresh(*args):
        current = MODES[mode.get()]
        auto = mode.get() == AUTO
        for label, visible in {
            "Dataset": current not in ("scan", "query", "demo"),
            "Query log": current not in ("query", "demo"),
            "Behavior detector": True,
            "Column mapping": current not in ("query", "demo"),
            "Access policy": current == "query",
            "Query count": current in ("query", "demo"),
            "Report folder": True,
            "Review date": current not in ("query", "demo"),
            "Index host": current != "local" and not auto,
            "Index type": current not in ("local", "query", "demo") and not auto,
            "API key": current != "local",
            "Namespace": current in ("scan", "query", "demo"),
            "Run prefix": current not in ("local", "query", "demo"),
            "Vector field": current in ("query", "demo") or (current == "scan" and index.get() == "document"),
        }.items():
            for w in widgets[label]:
                w.grid() if visible else w.grid_remove()
        if auto:
            hint.set(
                "Creates or reuses pc-audit-dN indexes by vector dimension in the key's project. Fresh namespaces only. Logs stay local."
            )
            return
        hint.set(
            {
                "scan": "Read only. Leave namespace and prefix blank for all namespaces. Query log is optional. Review date is YYYY-MM-DD or blank for today.",
                "query": "Sends read-only searches using sampled vectors. One in five uses a broad top_k=60. Actor names are practice labels; events accumulate in the output folder for later baselines.",
                "demo": "Runs a controlled presentation scenario: synthetic history, new-namespace and policy cases, broad searches, and three deliberate invalid-vector requests. No index data is changed.",
                "local": "No network access. Choose a dense vector dataset. Fields are auto-detected when possible; logs, mapping and review date are optional.",
                "load": "Writes to fresh namespaces. Match the index dimension to the data. Document uploads use the embedding field. Logs stay local.",
            }[current]
        )

    mode.trace_add("write", refresh)
    index.trace_add("write", refresh)
    refresh()
    status = StringVar(value="Ready")
    ttk.Label(root, textvariable=status, wraplength=740).grid(
        row=18, column=0, columnspan=3, padx=12, sticky="w"
    )
    preview = ScrolledText(root, height=8, wrap="word")
    preview.grid(row=19, column=0, columnspan=3, padx=12, pady=8, sticky="nsew")
    queue = Queue()

    def worker(config, current, key, out):
        argv = [
            "--mode",
            current,
            "--out",
            str(out),
            "--detector",
            config["Behavior detector"],
        ]
        if persistence_demo and config["Query log"] == str(sample_log):
            argv.extend(["--eval-from", "2026-03-08"])
        old = {
            name: os.environ.get(name) for name in ("PINECONE_HOST", "PINECONE_API_KEY")
        }
        try:
            if current in ("query", "demo"):
                os.environ.update(
                    PINECONE_HOST=config["Index host"], PINECONE_API_KEY=key
                )
                reviews_path = out / "query_reviews.jsonl"
                previous_count = (
                    sum(1 for line in reviews_path.read_text(encoding="utf8").splitlines() if line.strip())
                    if reviews_path.exists()
                    else 0
                )
                query_args = [
                    "--random-count",
                    config["Query count"],
                    "--namespace",
                    config["Namespace"] or "__default__",
                    "--out",
                    str(out),
                    "--detector",
                    config["Behavior detector"],
                    "--vector-field",
                    config["Vector field"] or "embedding",
                ]
                if current == "demo":
                    query_args.append("--presentation-demo")
                    query_args.extend([
                        "--policy",
                        str(ROOT / "examples/api_presentation_policy.example.json"),
                    ])
                elif config["Access policy"]:
                    query_args.extend(["--policy", config["Access policy"]])
                api_query_runner.main(query_args)
                rows = [
                    json.loads(line)
                    for line in reviews_path.read_text(encoding="utf8").splitlines()[previous_count:]
                    if line.strip()
                ]
                flagged = sum(bool(item.get("review")) for item in rows)
                body = (
                    f"Searches sent: {len(rows)}\n"
                    f"Flagged for review: {flagged}\n"
                    f"No flag: {len(rows) - flagged}\n\n"
                    f"Open query_report.txt for the readable summary.\n"
                    f"Open query_reviews.jsonl for each search and its checks.\n"
                    f"Open events.jsonl for the activity log.\n"
                )
                if (out / "behavior_findings.jsonl").exists():
                    body += "Open behavior_findings.jsonl for historical account-day alerts.\n"
                queue.put((True, str(out), body))
                return

            for k, opt in [
                ("Query log", "--log"),
                ("Column mapping", "--map"),
                ("Review date", "--as-of"),
            ]:
                if config[k]:
                    argv.extend([opt, config[k]])
            if current != "local":
                os.environ.update(
                    PINECONE_HOST=config["Index host"], PINECONE_API_KEY=key
                )
                if config["Run prefix"]:
                    argv.extend(["--prefix", config["Run prefix"]])
            if current == "scan":
                argv.extend(
                    [
                        "--index-type",
                        config["Index type"],
                        "--vector-field",
                        config["Vector field"],
                    ]
                )
                if config["Namespace"]:
                    argv.extend(["--namespace", config["Namespace"]])
            else:
                argv.extend(["--records", config["Dataset"]])
                if config["Mode"] == AUTO:
                    argv.append("--auto-index")
                elif current == "load" and config["Index type"] == "document":
                    mapping = (
                        json.loads(
                            Path(config["Column mapping"]).read_text(
                                encoding="utf-8-sig"
                            )
                        )
                        if config["Column mapping"]
                        else {}
                    )
                    rows = audit.read(config["Dataset"], "records", mapping)
                    if not rows:
                        raise ValueError("Empty dataset")
                    dimensions = {
                        len(record["v"])
                        for record in rows
                        if record.get("v") is not None
                    }
                    if not dimensions:
                        raise ValueError(
                            "Pinecone upload needs dense vectors; this file has none."
                        )
                    if len(dimensions) != 1:
                        raise ValueError(
                            "Choose automatic dimension routing for mixed-size vectors."
                        )
                    argv.extend(["--document-dim", str(next(iter(dimensions)))])
                    del rows
            audit.main(argv)
            queue.put((True, str(out), (out / "report.txt").read_text(encoding="utf8")))
        except (Exception, SystemExit) as exc:
            msg = (
                "Check date and input options."
                if isinstance(exc, SystemExit)
                else str(exc)
            )
            if key:
                msg = msg.replace(key, "[hidden]")
            queue.put((False, type(exc).__name__, msg))
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def poll():
        try:
            ok, label, body = queue.get_nowait()
        except Empty:
            root.after(200, poll)
            return
        status.set(("Saved in " if ok else "Stopped: ") + label)
        preview.insert("end", body)
        button.config(state="normal")
        if verify:
            (ROOT / "verify-status.txt").write_text(
                "Complete " + label if ok else label + " " + body[:450], encoding="utf8"
            )

    def start():
        config = {k: v.get().strip() for k, v in fields.items()}
        current = MODES[config["Mode"]]
        key = config.pop("API key")
        if current not in ("scan", "query", "demo") and not config["Dataset"]:
            return status.set("Choose a dataset first.")
        if current in ("query", "demo"):
            try:
                count = int(config["Query count"])
                minimum = 15 if current == "demo" else 1
                if not minimum <= count <= 50:
                    raise ValueError
            except ValueError:
                return status.set(
                    "Presentation demo needs 15–50 valid searches."
                    if current == "demo"
                    else "Query count must be a number from 1 to 50."
                )
        if not config["Report folder"]:
            return status.set("Choose a report folder.")
        if current in ("scan", "query", "demo") and not config["Index host"]:
            return status.set("Enter the Pinecone index host from the console.")
        if current != "local" and (
            not key or not key.isascii() or any(x.isspace() for x in key)
        ):
            return status.set(
                "Enter just the Pinecone key. Check for spaces or non-ASCII characters."
            )
        if config["Mode"] == AUTO:
            try:
                mapping = (
                    json.loads(
                        Path(config["Column mapping"]).read_text(encoding="utf-8-sig")
                    )
                    if config["Column mapping"]
                    else {}
                )
                dims = sorted(
                    {
                        len(r["v"])
                        for r in audit.read(config["Dataset"], "records", mapping)
                        if r.get("v") is not None
                    }
                )
                if not dims:
                    raise ValueError("Empty dataset")
            except Exception as exc:
                return status.set(str(exc))
            destination = (
                "dedicated indexes "
                + ", ".join(f"pc-audit-d{d}" for d in dims)
                + " in the API key's project (create missing indexes in AWS us-east-1, no deletions)"
            )
        else:
            destination = config["Index host"]
        if current == "load" and not messagebox.askyesno(
            "Upload dataset",
            f"Upload vectors and metadata from {config['Dataset']} to {destination}?",
        ):
            return
        fields["API key"].set("")
        preview.delete("1.0", "end")
        button.config(state="disabled")
        status.set("Running " + current + " ...")
        out = (
            Path(config["Report folder"])
            / ("api-presentation-demo" if current == "demo" else "api-query-batches")
            if current in ("query", "demo")
            else Path(config["Report folder"]) / datetime.now().strftime(
                "%Y%m%d-%H%M%S-%f"
            )
        )
        threading.Thread(
            target=worker, args=(config, current, key, out), daemon=True
        ).start()
        root.after(200, poll)

    button = ttk.Button(root, text="Run audit", command=start)
    button.grid(row=17, column=1, pady=5, sticky="ew")

    def refresh_button(*args):
        button.configure(
            text="Run presentation demo"
            if MODES[mode.get()] == "demo"
            else "Send and review queries"
            if MODES[mode.get()] == "query"
            else "Run audit"
        )

    mode.trace_add("write", refresh_button)
    refresh_button()
    if verify:
        widgets["API key"][1].focus_set()
    root.mainloop()


if __name__ == "__main__":
    demo = "--verify-persistent" in sys.argv
    dimension_demo = "--verify-dimensions" in sys.argv
    launch(
        "--verify-sample" in sys.argv or demo or dimension_demo, demo, dimension_demo
    )
