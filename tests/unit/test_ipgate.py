"""Source-IP allowlist middleware (auth/ipgate.py).

Tested on a bare Starlette app rather than the FastMCP app, whose streamable
HTTP lifespan cannot be started twice per process (see test_auth.py).
"""

import json

import pytest
from auth import ipgate
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

# RFC 5737 documentation addresses; no real network is named here.
ALLOWED_IP = "192.0.2.10"
OTHER_IP = "203.0.113.7"


def _context(ip: str) -> dict:
    return {"x-amzn-request-context": json.dumps({"http": {"sourceIp": ip}})}


@pytest.fixture
def client(monkeypatch):
    async def ok(_request):
        return PlainTextResponse("ok")

    app = Starlette(
        routes=[
            Route("/mcp", ok, methods=["POST"]),
            Route("/health", ok, methods=["GET"]),
        ]
    )
    app.add_middleware(ipgate.IpAllowlistMiddleware)

    monkeypatch.setenv("ALLOWED_CLIENT_HOSTNAMES", "vpn.example.com")
    monkeypatch.setattr(ipgate, "_resolve", lambda hostname: {ALLOWED_IP})
    with TestClient(app) as c:
        yield c


def test_disabled_when_no_hostnames(client, monkeypatch):
    monkeypatch.setenv("ALLOWED_CLIENT_HOSTNAMES", "")
    assert client.post("/mcp").status_code == 200


def test_allowed_source_ip_passes(client):
    assert client.post("/mcp", headers=_context(ALLOWED_IP)).status_code == 200


def test_other_source_ip_is_rejected(client):
    resp = client.post("/mcp", headers=_context(OTHER_IP))
    assert resp.status_code == 403
    assert resp.json() == {"error": "forbidden_source"}


def test_x_forwarded_for_cannot_spoof(client):
    resp = client.post(
        "/mcp",
        headers={**_context(OTHER_IP), "X-Forwarded-For": ALLOWED_IP},
    )
    assert resp.status_code == 403


def test_missing_context_falls_back_to_peer_and_fails_closed(client):
    # TestClient's peer address is "testclient", which is not allowlisted
    assert client.post("/mcp").status_code == 403


def test_garbled_context_fails_closed(client):
    resp = client.post("/mcp", headers={"x-amzn-request-context": "not-json"})
    assert resp.status_code == 403


def test_unresolvable_hostnames_fail_closed(client, monkeypatch):
    monkeypatch.setattr(ipgate, "_resolve", lambda hostname: set())
    assert client.post("/mcp", headers=_context(ALLOWED_IP)).status_code == 403


def test_health_stays_public(client):
    assert client.get("/health").status_code == 200


def test_dns_cache_expires(monkeypatch):
    ipgate._dns_cache.clear()
    calls = []

    def fake_getaddrinfo(hostname, _port):
        calls.append(hostname)
        return [(None, None, None, None, (ALLOWED_IP, 0))]

    monkeypatch.setattr(ipgate.socket, "getaddrinfo", fake_getaddrinfo)
    assert ipgate._resolve("vpn.example.com") == {ALLOWED_IP}
    assert ipgate._resolve("vpn.example.com") == {ALLOWED_IP}
    assert len(calls) == 1, "second lookup must hit the cache"

    monkeypatch.setattr(ipgate.time, "time", lambda: 10**10)
    ipgate._resolve("vpn.example.com")
    assert len(calls) == 2, "expired cache entry must re-resolve"
    ipgate._dns_cache.clear()
