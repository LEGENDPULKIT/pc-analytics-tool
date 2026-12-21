"""One-session, interactive Pinecone sample audit."""

from tkinter import Tk, simpledialog
import json
import os
from pathlib import Path
import sys
from urllib.error import URLError
import audit
import demo

SETTINGS_PATH = Path(__file__).resolve().with_name("local_settings.json")
SETTINGS = (
    json.loads(SETTINGS_PATH.read_text(encoding="utf-8-sig"))
    if SETTINGS_PATH.is_file()
    else {}
)
HOST = os.environ.get("PINECONE_HOST") or SETTINGS.get("host", "")


def main():
    if not HOST:
        raise SystemExit("Set PINECONE_HOST before running the upload demo.")
    root = Path(__file__).resolve().parent
    os.chdir(root)
    print(f"Pinecone | {HOST} | 100 fictional records | three fresh namespaces")
    print("The event log stays local. The key is hidden and used for this run only.")
    window = Tk()
    window.withdraw()
    window.attributes("-topmost", True)
    key = (
        simpledialog.askstring(
            "Pinecone sample audit",
            f"Paste your API key once (Ctrl+V), then click OK.\n98 sample records will be sent to {HOST}.\nTwo zero vectors stay local. Your key will not be saved.",
            show="*",
            parent=window,
        )
        or ""
    ).strip()
    window.destroy()
    half = len(key) // 2
    if half and key[:half] == key[half:]:
        key = key[:half]
    if not key or not key.isascii() or any(x.isspace() for x in key):
        raise SystemExit("Missing or invalid key. Nothing sent.")
    demo.generate()
    os.environ["PINECONE_HOST"] = HOST
    os.environ["PINECONE_API_KEY"] = key
    try:
        sys.argv = [
            "audit.py",
            "--records",
            "sample/records.jsonl",
            "--log",
            "sample/events.jsonl",
            "--mode",
            "load",
            "--document-dim",
            "4",
            "--as-of",
            "2026-03-10",
            "--out",
            "live-output",
        ]
        audit.main()
    finally:
        os.environ.pop("PINECONE_API_KEY", None)
    out = root / "live-output"
    summary = json.loads((out / "scorecard.json").read_text(encoding="utf8"))
    count = sum(c["records"] for c in summary["collections"].values())
    print(
        f"Read back {count} documents. Reported fetch RU: {summary['source']['reported_fetch_ru']}"
    )
    print(out / "report.txt")


if __name__ == "__main__":
    status = Path(__file__).with_name("live-status.txt")
    status.write_text("Waiting for key")
    try:
        main()
    except BaseException as exc:
        reason = type(exc).__name__
        if isinstance(exc, RuntimeError) and str(exc).startswith("Pinecone HTTP"):
            reason = str(exc)
        if isinstance(exc, URLError):
            reason = type(exc.reason).__name__
        status.write_text(reason, encoding="utf8")
        raise SystemExit("Audit did not finish. " + reason) from None
    status.write_text("Complete")
