"""Minimal server-side integration. Run with PINESCOPE_TOKEN and PINECONE_API_KEY set."""

import argparse
import json
import os
from uuid import uuid4
from urllib.request import Request, HTTPRedirectHandler, ProxyHandler, build_opener
from urllib.error import HTTPError


class GatewayError(RuntimeError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"Gateway HTTP {status}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def search(
    namespace,
    *,
    vector=None,
    record_id=None,
    actor=None,
    top_k=5,
    query_filter=None,
    token=None,
    api_key=None,
    port=8765,
    request_id=None,
):
    """Return the matches and review. Use only authenticated end-user labels."""
    payload = {"namespace": namespace, "top_k": top_k}
    for k, v in {
        "vector": vector,
        "record_id": record_id,
        "actor": actor,
        "filter": query_filter,
    }.items():
        if v is not None:
            payload[k] = v
    request = Request(
        f"http://127.0.0.1:{int(port)}/api/v1/search",
        data=json.dumps(payload, allow_nan=False).encode(),
        headers={
            "Idempotency-Key": str(uuid4()) if request_id is None else request_id,
            "Authorization": "Bearer " + (token or os.environ["PINESCOPE_TOKEN"]),
            "Api-Key": api_key or os.environ["PINECONE_API_KEY"],
            "Content-Type": "application/json",
        },
    )
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(
            request, timeout=120
        ) as response:
            return json.load(response)
    except HTTPError as exc:
        raise GatewayError(exc.code) from None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--namespace", required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--record-id")
    source.add_argument("--vector", type=json.loads)
    parser.add_argument("--actor")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--filter", dest="query_filter", type=json.loads)
    print(json.dumps(search(**vars(parser.parse_args())), indent=2))
