"""Local web UI for the same audit pipeline used by the CLI."""

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

import audit
import demo
from pc_analytics import live_gateway
from pc_analytics.query_dashboard import run_query, run_query_batch
from pc_analytics.loader import connection
from pc_analytics.behavior import DEFAULT_DETECTOR, DETECTORS

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(live_gateway.router)
app.mount("/assets", StaticFiles(directory=WEB), name="assets")
EXTENSIONS = {".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".parquet"}


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    if host.split(":")[0] not in ("127.0.0.1", "localhost") or (
        origin and origin != "http://" + host
    ):
        return JSONResponse({"detail": "Use the local dashboard address."}, 403)
    if request.method == "POST":
        external = request.url.path == "/api/v1/search"
        if external and origin:
            return JSONResponse({"detail": "Use a server-side client."}, 403)
        if not external and request.headers.get("x-audit-client") != "dashboard":
            return JSONResponse({"detail": "Open the dashboard to run an audit."}, 403)
        length = request.headers.get("content-length", "")
        if external and (not length.isdigit() or int(length) > 1_000_000):
            return JSONResponse({"detail": "Search requests must fit in 1 MB."}, 413)
        if not length.isdigit() or int(length) > 100_000_000:
            return JSONResponse({"detail": "Upload at most 100 MB per run."}, 413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"
    )
    return response


@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


def save(form, name, folder):
    file = form.get(name)
    if not isinstance(file, UploadFile) or not file.filename:
        return None
    ext = Path(file.filename).suffix.lower()
    if ext not in ({".json"} if name == "map" else EXTENSIONS):
        raise ValueError("Unsupported file type for " + name)
    path = folder / (name + ext)
    with path.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    return path


def execute(form):
    mode = form.get("mode", "sample")
    if mode not in ("sample", "local", "scan", "load"):
        raise ValueError("Unknown mode.")
    detector = form.get("detector", DEFAULT_DETECTOR)
    if detector not in DETECTORS:
        raise ValueError("Choose a supported detector.")
    host, key = "", ""
    with TemporaryDirectory(prefix="pc-audit-") as tmp:
        folder = Path(tmp)
        args = ["--detector", detector, "--out", tmp]
        if mode == "sample":
            log = folder / "example.jsonl"
            demo.persistent_log(log)
            args.extend(
                [
                    "--records",
                    str(demo.DATA / "records.jsonl"),
                    "--log",
                    str(log),
                    "--as-of",
                    "2026-12-21",
                    "--eval-from",
                    "2026-03-08",
                ]
            )
        else:
            args.extend(["--mode", mode])
            for name in ("records", "log", "map"):
                file = save(form, name, folder)
                if name == "records" and mode != "scan" and not file:
                    raise ValueError("Choose a dataset.")
                if file:
                    args.extend(["--" + name, str(file)])
            for name in ("as-of", "eval-from", "utc-offset"):
                if form.get(name):
                    args.append("--" + name + "=" + form[name])
            if mode in ("scan", "load"):
                key = form.get("key", "").strip()
                if not key or not key.isascii() or not key.isprintable() or " " in key:
                    raise ValueError("Enter the Pinecone key without spaces.")
            if mode == "load":
                if form.get("confirm") != "yes":
                    raise ValueError(
                        "Confirm index creation and upload before continuing."
                    )
                args.append("--auto-index")
            if mode == "scan":
                host = form.get("host", "").strip()
                if not host:
                    raise ValueError("Enter your Pinecone index host.")
                for name in ("index-type", "vector-field", "namespace", "prefix"):
                    if form.get(name):
                        args.append("--" + name + "=" + form[name].strip())
        try:
            with connection(host, key):
                events = audit.main(args)
        except SystemExit:
            raise ValueError("Check the dates, index type and UTC offset.") from None
        except (ValueError, RuntimeError) as exc:
            text = str(exc)
            raise ValueError(text.replace(key, "[hidden]") if key else text) from None
        files = {
            name: (folder / name).read_text(encoding="utf8")
            for name in ("scorecard.json", "findings.jsonl", "report.txt")
        }
        return dict(mode=mode, events=events, files=files)


@app.get("/api/sample")
def sample():
    return execute({})


@app.get("/api/query/namespaces")
def query_namespaces():
    settings_path = ROOT / "local_settings.json"
    namespaces = []
    if settings_path.is_file():
        import json

        try:
            settings = json.loads(settings_path.read_text(encoding="utf-8-sig"))
            prefix = str(settings.get("prefix", "")).strip()
            if prefix:
                namespaces.extend(
                    [f"{prefix}-help", f"{prefix}-billing", f"{prefix}-archive"]
                )
        except (OSError, ValueError):
            pass
    namespaces.append("__default__")
    return {"namespaces": namespaces}


@app.post("/api/audit")
@app.post("/api/query")
@app.post("/api/query/batch")
@app.post("/api/live/connect")
async def new_audit(request: Request):
    try:
        async with request.form(max_files=4, max_fields=20) as form:
            if request.url.path == "/api/live/connect":
                return await run_in_threadpool(live_gateway.connect, form, save)
            if request.url.path == "/api/query/batch":
                return await run_in_threadpool(run_query_batch, form, save)
            if request.url.path == "/api/query":
                return await run_in_threadpool(run_query, form, save)
            return await run_in_threadpool(execute, form)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except ImportError:
        raise HTTPException(
            400, "Parquet requires pyarrow. Install requirements-optional.txt."
        ) from None
    except (OSError, TimeoutError):
        raise HTTPException(
            502,
            "Could not complete the request. Check connectivity and the index host.",
        ) from None
    except Exception:
        raise HTTPException(
            400, "Audit failed. Check file formats, column mappings and index settings."
        ) from None


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8765, access_log=False)
