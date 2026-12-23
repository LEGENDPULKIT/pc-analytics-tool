"""One-command demo helper: registers catalog-demo with PineScope and starts it.

Saves only the local gateway PINESCOPE_TOKEN and DEMO_NAMESPACE to .env.demo
(already gitignored via .env*). Never touches or stores your Pinecone API key.
"""

import json
import os
from pathlib import Path
import subprocess
import sys

import httpx

ROOT = Path(__file__).resolve().parent
DASHBOARD = "http://127.0.0.1:8765"
SETTINGS = ROOT / "local_settings.json"
HISTORY = ROOT / "reviews" / "controlled-checks" / "history.jsonl"
POLICY = ROOT / "reviews" / "controlled-checks" / "policy.json"
ENV_FILE = ROOT / ".env.demo"
APP_NAME = "catalog-demo"
HEADERS = {"X-Audit-Client": "dashboard"}


def load_config():
    if not SETTINGS.is_file():
        raise SystemExit(
            "Missing local_settings.json. Create it with your Pinecone 'host' and 'prefix'."
        )
    data = json.loads(SETTINGS.read_text(encoding="utf-8-sig"))
    host = data.get("host", "").strip()
    prefix = data.get("prefix", "").strip()
    if not host or not prefix:
        raise SystemExit("local_settings.json needs both 'host' and 'prefix'.")
    return host, f"{prefix}-help"


def connect_app(host, *, force_reset=False):
    with httpx.Client(timeout=15) as client:
        try:
            state = client.get(f"{DASHBOARD}/api/live").raise_for_status().json()
        except httpx.HTTPError:
            raise SystemExit(
                "PineScope dashboard is not running on http://127.0.0.1:8765/.\n"
                "Start Terminal 1 first: python dashboard.py"
            ) from None

        needs_reset = force_reset or (
            state.get("host")
            and (
                state["host"] != host
                or APP_NAME in state.get("apps", [])
                or (HISTORY.is_file() and state.get("history", 0) == 0)
                or (POLICY.is_file() and not state.get("policy"))
            )
        )
        if needs_reset:
            client.post(
                f"{DASHBOARD}/api/live/disconnect",
                headers=HEADERS,
                json={"reset": True},
            ).raise_for_status()
            print("Reset live monitor to apply clean demo configuration.")

        files = {}
        opened = []
        try:
            if HISTORY.is_file():
                f = HISTORY.open("rb")
                opened.append(f)
                files["log"] = (HISTORY.name, f, "application/x-ndjson")
            if POLICY.is_file():
                f = POLICY.open("rb")
                opened.append(f)
                files["map"] = (POLICY.name, f, "application/json")
            resp = client.post(
                f"{DASHBOARD}/api/live/connect",
                headers=HEADERS,
                data={"app": APP_NAME, "host": host},
                files=files or None,
            )
            if resp.status_code != 200:
                detail = resp.text[:300]
                raise SystemExit(f"Could not connect {APP_NAME}: HTTP {resp.status_code} {detail}")
            return resp.json()["token"]
        finally:
            for f in opened:
                f.close()


def main():
    force_reset = "--reset" in sys.argv
    host, namespace = load_config()
    token = connect_app(host, force_reset=force_reset)

    # Save local-only gateway config (gitignored by .env* rule).
    # Your Pinecone API key is never written to this file.
    ENV_FILE.write_text(
        f"DEMO_NAMESPACE={namespace}\n"
        f"PINESCOPE_TOKEN={token}\n",
        encoding="utf-8",
    )

    print(f"Connected '{APP_NAME}' -> {host}")
    print(f"Namespace : {namespace}")
    print(f"History   : {'loaded (' + HISTORY.name + ')' if HISTORY.is_file() else 'none'}")
    print(f"Policy    : {'loaded (' + POLICY.name + ')' if POLICY.is_file() else 'none'}")
    print(f"Saved local token to {ENV_FILE.name} (gitignored; Pinecone API key not stored).")
    print("Starting Catalog Demo on http://127.0.0.1:8768/ ...")

    env = os.environ.copy()
    env["PINESCOPE_TOKEN"] = token
    env["DEMO_NAMESPACE"] = namespace
    subprocess.run([sys.executable, "-m", "examples.catalog_demo"], env=env, cwd=ROOT)


if __name__ == "__main__":
    main()
