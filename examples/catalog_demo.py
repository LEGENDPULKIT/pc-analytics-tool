"""Local, single-process demo client. Start with python -m examples.catalog_demo."""

import os
import secrets
from collections import OrderedDict
from html import escape
from threading import Lock

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from examples.gateway_client import GatewayError, search

CASES = {"control": 5, "wide": 50, "limited": 5, "volume": 40}
HEAD = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Catalog demo</title><style>body{font:16px/1.6 system-ui;max-width:580px;margin:7vh auto;padding:24px;color:#163347;background:#f2f7fa}
strong,a{color:#086557}input,button,select{box-sizing:border-box;width:100%;padding:12px;border-radius:8px;border:1px solid #acc;margin:8px 0 16px;font:inherit}
button{background:#076856;color:white;cursor:pointer}button:disabled{opacity:.6}article{background:white;padding:12px 18px;border-radius:12px;margin:10px 0}</style>
<strong>CATALOG DEMO &nbsp; / &nbsp; EXTERNAL APPLICATION</strong><h1>Live search test</h1>"""


def create_app(namespace, token):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    lock = Lock()
    runs = OrderedDict()

    @app.middleware("http")
    async def local(request: Request, call_next):
        if request.headers.get("host") != "127.0.0.1:8768" or (
            request.method != "GET"
            and request.headers.get("origin") != "http://127.0.0.1:8768"
        ):
            return HTMLResponse("Local only", 403)
        r = await call_next(request)
        r.headers["Cache-Control"] = "no-store"
        r.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'; form-action 'self'"
        )
        return r

    @app.get("/submit.js")
    def script():
        from fastapi.responses import Response

        return Response(
            """const form=document.querySelector('form');
        const input=form.elements.namedItem('key');
        const button=form.querySelector('button');
        const hint=document.getElementById('format');
        function validate(){
            const value=input.value.trim();
            const valid=/^[!-~]+$/.test(value);
            button.disabled=!valid;
            hint.textContent=valid ? 'Format check passed. Pinecone will verify the key on submission.'
                : value ? 'Extra spaces or unsupported characters detected. Copy only the key value.'
                : 'Paste only the key value, without a label or surrounding quotes.';
            return valid;
        }
        input.addEventListener('input',validate);
        validate();
        form.addEventListener('submit', e=>{
        if(!validate()){e.preventDefault();return;}
        button.disabled=true; button.textContent='Searching…';
        });""",
            media_type="text/javascript",
        )

    @app.get("/", response_class=HTMLResponse)
    def page():
        with lock:
            if len(runs) >= 100:
                oldest = next((k for k, v in runs.items() if v != "running"), None)
                if oldest is None:
                    return HTMLResponse("Busy. Try later.", 429)
                del runs[oldest]
            batch = secrets.token_hex(16)
            runs[batch] = None
        return (
            HEAD
            + f"""<p>Search existing records in <b>{escape(namespace)}</b> using vector [1, 1, 3, 4] without a filter. Read-only searches may consume Pinecone read units.</p>
        <form autocomplete="off" action="/run" method="post"><input type="hidden" name="batch" value="{batch}">
        <label>Scenario<select name="scenario">
        <option value="all">All four searches</option>
        <option value="control">Normal · top 5</option>
        <option value="wide">Broad · top 50</option>
        <option value="limited">Restricted user · top 5</option>
        <option value="volume">Unusual volume · top 40</option></select></label>
        <label>Pinecone API key<input type="password" name="key" required autocomplete="off" aria-describedby="format"></label>
        <small id="format" role="status"></small>
        <button>Run selected searches</button></form><script src="/submit.js"></script>
        <small>The key is forwarded only for this run. Warnings depend on the configured history and policy.</small>"""
        )

    @app.post("/run")
    def run(key: str = Form(...), batch: str = Form(...), scenario: str = Form(...)):
        if scenario not in CASES and scenario != "all":
            return HTMLResponse("Unknown scenario", 400)
        redirect = RedirectResponse("/results/" + batch, 303)
        with lock:
            if batch not in runs:
                return HTMLResponse('Expired form. <a href="/">Start again</a>', 409)
            if runs[batch] is not None:
                return redirect
            runs[batch] = "running"
        rows = []
        key = key.strip()
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            with lock:
                runs[batch] = (
                    "<p>No searches sent. Enter only the API key without spaces or line breaks.</p>"
                )
            return redirect
        for actor, k in CASES.items():
            if scenario not in ("all", actor):
                continue
            try:
                result = search(
                    namespace,
                    actor=actor,
                    vector=[1, 1, 3, 4],
                    top_k=k,
                    token=token,
                    api_key=key,
                    request_id=batch + "." + actor,
                )
                hits = result["matches"]
                preview = ", ".join(escape(str(h["id"])) for h in hits[:3])
                rows.append(
                    f"<article><strong>{actor}</strong> · top {k} · {len(hits)} matches · {len(result['review']['checks'])} warnings<br>First matching IDs: {preview}</article>"
                )
            except Exception as error:
                if isinstance(error, GatewayError):
                    reason = {
                        401: "Check the demo registration and key format.",
                        409: "Duplicate submission prevented. Check Live monitor.",
                        502: "Pinecone search failed. Check the key, namespace and connectivity.",
                    }.get(error.status, "Check the local gateway configuration.")
                    reason = f"Gateway HTTP {error.status}. " + reason
                elif isinstance(error, OSError):
                    reason = "Gateway connection failed or timed out. Check Live monitor before retrying."
                else:
                    reason = (
                        "Client error ("
                        + escape(type(error).__name__)
                        + "). Check Live monitor before retrying."
                    )
                rows.append(f"<p>Stopped at {actor}. {reason}</p>")
                break
        with lock:
            runs[batch] = "".join(rows)
        return redirect

    @app.get("/results/{batch}", response_class=HTMLResponse)
    def results(batch: str):
        with lock:
            value = runs.get(batch)
        if value == "running":
            return HEAD + '<p>Already running. <a href="">Check progress</a></p>'
        return (
            HEAD
            + (value or "Results unavailable.")
            + '<p>Open Live monitor in the dashboard for the analysis.</p><a href="/">Start a new run</a>'
        )

    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        create_app(os.environ["DEMO_NAMESPACE"], os.environ["PINESCOPE_TOKEN"]),
        host="127.0.0.1",
        port=8768,
        access_log=False,
    )
