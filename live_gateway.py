"""Single-process, loopback-only search gateway. Only sanitized telemetry is retained."""

import asyncio
from collections import defaultdict, deque
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

import api_query_runner as runner
import audit
from pc_analytics.loader import connection, index_host, read

CAPACITY = 500
router = APIRouter()


def label(value, name):
    if (
        not isinstance(value, str)
        or not value.strip()
        or not value.isprintable()
        or len(value) > 256
    ):
        raise ValueError(f"Invalid {name}.")
    return value.strip()


def validate(payload):
    allowed = {
        "namespace",
        "actor",
        "top_k",
        "vector",
        "record_id",
        "filter",
        "vector_field",
        "classification_field",
    }
    if not isinstance(payload, dict) or payload.keys() - allowed:
        raise ValueError("Use only the documented search parameters.")
    ns = label(payload.get("namespace"), "namespace")
    if ns in (".", ".."):
        raise ValueError("Invalid namespace.")
    top = payload.get("top_k", 5)
    if type(top) is not int or not 1 <= top <= 100:
        raise ValueError("top_k must be an integer from 1 to 100.")
    item = {"top_k": top, "filter": payload.get("filter")}
    if ("record_id" in payload) == ("vector" in payload):
        raise ValueError("Provide exactly one vector or record_id.")
    if "record_id" in payload:
        item["vector_record_id"] = label(payload["record_id"], "record_id")
    else:
        item["vector"] = payload["vector"]
    return (
        ns,
        item,
        label(payload.get("vector_field", "embedding"), "vector field"),
        label(
            payload.get("classification_field", "classification"),
            "classification field",
        ),
    )


class Gateway:
    def __init__(self):
        self.lock = Lock()
        self.lanes = [Lock() for _ in range(32)]
        self.apps = {}
        self.host = None
        self.history = []
        self.policy = {}
        self.entries = deque(maxlen=CAPACITY)
        self.revision = 0
        self.count = 0
        self.cutoff = None
        self.requests = {}

    def register(self, name, host, history=None, policy=None):
        name = label(name, "application name")
        host = index_host(host)
        with self.lock:
            if self.host and (
                host != self.host or history is not None or policy is not None
            ):
                raise ValueError(
                    "Reset the monitor before changing index, policy or history."
                )
            if name in self.apps.values():
                raise ValueError(
                    "Revoke the existing token or choose another app name."
                )
            if len(self.apps) >= 32:
                raise ValueError("Revoke an unused client before adding another.")
            if not self.host:
                self.host = host
                self.history = history or []
                self.policy = policy or {}
                self.cutoff = datetime.now(timezone.utc).date().isoformat()
            token = secrets.token_urlsafe(32)
            self.apps[token] = name
            self.revision += 1
            return token

    def disconnect(self, name):
        with self.lock:
            if name is None:
                self.apps.clear()
                self.requests.clear()
                self.history = []
                self.policy = {}
                self.host = None
                self.entries.clear()
                self.count = 0
            else:
                self.apps = {k: v for k, v in self.apps.items() if v != name}
            self.revision += 1

    def state(self):
        with self.lock:
            return dict(
                host=self.host,
                apps=list(self.apps.values()),
                history=len(self.history),
                policy=bool(self.policy),
                count=self.count,
                capacity=CAPACITY,
                revision=self.revision,
                entries=[e[0] for e in reversed(self.entries)],
            )

    def timeline(self):
        return self.history + [e for _, e in self.entries if e is not None]

    def query(self, token, key, payload, request_id=None):
        with self.lock:
            app = self.apps.get(token)
            host = self.host
            policy = self.policy
        if not app:
            raise HTTPException(401, "Invalid or revoked application token.")
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise HTTPException(401, "Supply your Pinecone Api-Key header.")
        ns, item, field, classification = validate(payload)
        delegated = "actor" in payload
        actor = label(payload.get("actor", app), "actor")
        identity = ("user:" if delegated else "service:") + actor
        if request_id is not None:
            if not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", request_id):
                raise HTTPException(400, "Invalid Idempotency-Key.")
            # Reserve before dispatch, including while the upstream call is pending.
            # Never cache the response or credentials. A retry gets a conflict.
            with self.lock:
                now_s = monotonic()
                expired = [
                    k for k, deadline in self.requests.items() if deadline <= now_s
                ]
                for k in expired:
                    del self.requests[k]
                reservation = (app, request_id)
                if reservation in self.requests:
                    raise HTTPException(
                        409, "Search already submitted. Check Live monitor."
                    )
                if len(self.requests) >= 10000:
                    raise HTTPException(429, "Too many recent search IDs. Retry later.")
                self.requests[reservation] = now_s + 600
        # Preserve order for a single identity while unrelated searches run concurrently.
        with self.lanes[hash(identity) % len(self.lanes)]:
            with self.lock:
                if token not in self.apps:
                    raise HTTPException(401, "Token revoked.")
                seen = {e["c"] for e in self.timeline() if e["actor"] == identity}
                failures = defaultdict(int)
                for old, _ in reversed(self.entries):
                    if old["identity"] == identity and old["app"] == app:
                        if old["status"] == "success":
                            break
                        failures[actor] += 1
            now = datetime.now(timezone.utc)
            with connection(host, key):
                review, _, hits = runner.execute_search(
                    item,
                    actor,
                    ns,
                    now.isoformat(),
                    0,
                    policy,
                    {identity: seen},
                    failures,
                    app,
                    field,
                    classification,
                    delegated=delegated,
                )
            success = review["status"] == "success"
            # Never retain vectors, filter values, errors from upstream, matches or IDs.
            review.pop("error", None)
            review.pop("evidence_ids", None)
            with self.lock:
                if token not in self.apps:
                    raise HTTPException(401, "Token revoked during search.")
                self.count += 1
                entry = dict(
                    review,
                    app=app,
                    identity=identity,
                    query_number=self.count,
                    policy_configured=actor in policy.get("actors", {}),
                    risk=None,
                )
                event = None
                if success:
                    event = dict(
                        c=ns,
                        actor=identity,
                        via=app,
                        via_type="service",
                        group="user" if delegated else "service",
                        op="query",
                        n=len(hits),
                        day=now.date().isoformat(),
                        hour=now.hour,
                        timestamp=now.isoformat(),
                        row=len(self.history) + self.count,
                    )
                self.entries.append((entry, event))
                if event:
                    _, score = audit.run([], self.timeline(), now.date(), self.cutoff)
                    person = next(
                        a for a in score["actor_risk"] if a["actor"] == identity
                    )
                    risk = next(
                        (d for d in person["days"] if d["day"] == event["day"]), None
                    )
                    entry["risk"] = risk
                    if risk and risk["flagged"]:
                        entry["checks"].append(
                            dict(
                                check="past_activity_deviation",
                                severity="high",
                                message=risk.get(
                                    "explanation",
                                    "This account-day crossed the alert threshold.",
                                ),
                            )
                        )
                entry["review"] = bool(entry["checks"])
                self.revision += 1
            return dict(matches=hits, review=entry)

    def graph(self):
        with self.lock:
            timeline = self.timeline()
            cutoff = self.cutoff
        findings, score = audit.run(
            [], timeline, datetime.now(timezone.utc).date(), cutoff
        )
        score.update(source={"mode": "external"}, utc_offset=0)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "scorecard.json").write_text(json.dumps(score), encoding="utf8")
            (folder / "findings.jsonl").write_text(
                "".join(json.dumps(f) + "\n" for f in findings), encoding="utf8"
            )
            audit.report(folder)
            files = {
                n: (folder / n).read_text(encoding="utf8")
                for n in ("scorecard.json", "findings.jsonl", "report.txt")
            }
        return dict(mode="external", events=timeline, files=files)


gateway = Gateway()


def connect(form, save):
    with TemporaryDirectory() as tmp:
        log = save(form, "log", Path(tmp))
        config = save(form, "map", Path(tmp))
        history = read(log, "events", {}) if log else None
        if history is not None:
            history = [e for e in history if e.get("status") != "failed"]
            today = datetime.now(timezone.utc).date().isoformat()
            if len(history) > 10000 or any(e["day"] >= today for e in history):
                raise ValueError(
                    "Use at most 10,000 historical events from earlier UTC days."
                )
        policy = json.loads(config.read_text(encoding="utf-8-sig")) if config else None
        if config and (
            not isinstance(policy, dict)
            or not isinstance(policy.get("actors"), dict)
            or any(
                not isinstance(a, dict)
                or not isinstance(a.get("allowed_namespaces", []), list)
                for a in policy["actors"].values()
            )
        ):
            raise ValueError(
                "Supply a policy JSON object with actors and namespace lists."
            )
        return {
            "token": gateway.register(
                form.get("app"), form.get("host", ""), history, policy
            )
        }


@router.post("/api/v1/search")
async def external_search(request: Request):
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(401, "An application token is required.")
    try:
        payload = await request.json()
        result = await run_in_threadpool(
            gateway.query,
            auth[7:],
            request.headers.get("api-key", ""),
            payload,
            request.headers.get("idempotency-key"),
        )
        if result["review"]["status"] == "failed":
            return JSONResponse(
                {
                    **result,
                    "detail": "Pinecone request failed. Check your key, namespace and query.",
                },
                502,
            )
        return result
    except (ValueError, TypeError, OverflowError) as exc:
        raise HTTPException(400, str(exc)[:200]) from None


@router.get("/api/live")
def snapshot():
    return gateway.state()


@router.get("/api/live/graph")
def graph():
    return gateway.graph()


@router.post("/api/live/disconnect")
async def disconnect(request: Request):
    body = await request.json()
    if body == {"reset": True}:
        gateway.disconnect(None)
    elif isinstance(body, dict) and isinstance(body.get("app"), str):
        gateway.disconnect(body["app"])
    else:
        raise HTTPException(400, "Specify an application or reset.")
    return {"ok": True}


@router.get("/api/live/stream")
async def stream():
    async def revisions():
        last = None
        while True:
            if gateway.revision != last:
                last = gateway.revision
                yield f"data: {last}\n\n"
            await asyncio.sleep(0.3)

    return StreamingResponse(
        revisions(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )
