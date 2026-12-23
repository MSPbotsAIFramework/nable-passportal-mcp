"""Offline tests: outcome wording of changes, secret handling and descriptions (httpx.MockTransport, no network, no credentials)."""
import json
import logging

import httpx
import pytest
from mcp.server.fastmcp import FastMCP

from nable_passportal_mcp.api_client import GeneratedClient, PassportalClient
from nable_passportal_mcp.tools import generated as G
from nable_passportal_mcp.tools.generated_ops import OPS

BY = {o["name"]: o for o in OPS}
SECRET = "Zx9-PLAIN-SECRET-value-42"
PLAIN = ("passportal_get_password_data", "passportal_generate_password")
CHANGES = [o["name"] for o in OPS if o["cls"] in ("write", "high_risk")]
UNKNOWN_TEXT = "may already have been carried out"
HANDLER = {"fn": None}
SEEN = []

_real_init = httpx.AsyncClient.__init__


def _init(self, *a, **kw):
    kw["transport"] = httpx.MockTransport(lambda req: (SEEN.append(req), HANDLER["fn"](req))[1])
    _real_init(self, *a, **kw)


@pytest.fixture(autouse=True)
def _mock(monkeypatch):
    SEEN.clear()
    monkeypatch.setattr(httpx.AsyncClient, "__init__", _init)

    async def _fast(*a, **k):
        return None

    import asyncio
    monkeypatch.setattr(asyncio, "sleep", _fast)


def _handler(fn):
    HANDLER["fn"] = fn


_APP = FastMCP("t")
G.register(_APP, lambda: GeneratedClient(PassportalClient("tok", "https://x.passportalmsp.com")), check_grant=lambda n: True)


def _args(name):
    op = BY[name]
    a = {p["py"]: ("v1" if p["type"] == "string" else 7) for p in op["params"] if p["req"]}
    if op["body"]:
        a["body"] = {"k": "v"}
    return a


async def _run(name, args=None):
    res = await _APP.call_tool(name, _args(name) if args is None else args)
    content = getattr(res, "content", None) or (res[0] if isinstance(res, tuple) else res)
    return "\n".join(getattr(c, "text", str(c)) for c in content)


def _err(text):
    return json.loads(text)["error"]


UNKNOWN_CASES = {
    "500": lambda req: httpx.Response(500, json={"message": "boom"}),
    "503": lambda req: httpx.Response(503, text="unavailable"),
    "302": lambda req: httpx.Response(302, headers={"location": "https://elsewhere.example/x"}),
    "empty200": lambda req: httpx.Response(200, content=b""),
    "html200": lambda req: httpx.Response(200, text="<html>login</html>", headers={"content-type": "text/html"}),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", CHANGES)
@pytest.mark.parametrize("case", sorted(UNKNOWN_CASES))
async def test_unknown_outcome_is_not_retryable(name, case):
    _handler(UNKNOWN_CASES[case])
    err = _err(await _run(name))
    assert UNKNOWN_TEXT in err["message"]
    assert err["retryable"] is False
    assert len(SEEN) == 1  # sent once, redirect not followed


@pytest.mark.asyncio
@pytest.mark.parametrize("name", CHANGES)
@pytest.mark.parametrize("exc", [httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError])
async def test_timeout_and_disconnect_are_unknown(name, exc):
    def boom(req):
        raise exc("x", request=req)

    _handler(boom)
    err = _err(await _run(name))
    assert UNKNOWN_TEXT in err["message"] and err["retryable"] is False
    assert len(SEEN) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("name", CHANGES)
async def test_429_is_not_carried_out_and_retryable(name):
    _handler(lambda req: httpx.Response(429, json={"message": "slow down"}))
    err = _err(await _run(name))
    assert err["retryable"] is True
    assert "Not carried out" in err["message"] and UNKNOWN_TEXT not in err["message"]
    assert len(SEEN) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("name", CHANGES)
async def test_400_shows_the_vendor_reason(name):
    _handler(lambda req: httpx.Response(400, json={"message": "title is required"}))
    err = _err(await _run(name))
    assert "title is required" in err["message"]
    assert err["code"] == "invalid_argument" and err["retryable"] is False
    assert UNKNOWN_TEXT not in err["message"]


@pytest.mark.asyncio
async def test_204_on_a_change_is_a_confirmation():
    _handler(lambda req: httpx.Response(204))
    out = json.loads(await _run("passportal_flag_password"))
    assert "error" not in out


def _pw_record():
    return {"id": 5, "name": "router", "username": "admin", "password": SECRET, "totp": "TOTPSEED", "notes": "NOTE-TEXT",
            "passwordValue": SECRET, "fields": [{"name": "Password", "value": SECRET}, {"name": "URL", "value": "https://r"}]}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["passportal_list_client_passwords", "passportal_create_password", "passportal_update_password",
                                  "passportal_flag_password", "passportal_disable_password"])
async def test_ordinary_tools_strip_secrets(name):
    _handler(lambda req: httpx.Response(200, json={"data": [_pw_record()], **_pw_record()}))
    out = await _run(name)
    for s in (SECRET, "TOTPSEED", "NOTE-TEXT"):
        assert s not in out, (name, out)
    assert "router" in out or "admin" in out


@pytest.mark.asyncio
@pytest.mark.parametrize("name", PLAIN)
async def test_plain_tools_return_the_secret(name):
    _handler(lambda req: httpx.Response(200, json={"password": SECRET, "id": 5}))
    out = await _run(name)
    assert SECRET in out


@pytest.mark.asyncio
@pytest.mark.parametrize("name", PLAIN)
async def test_plain_secret_is_not_logged_or_in_errors(name, caplog):
    caplog.set_level(logging.DEBUG)
    _handler(lambda req: httpx.Response(200, json={"password": SECRET}))
    assert SECRET in await _run(name)
    for status in (500, 429):
        _handler(lambda req, s=status: httpx.Response(s, json={"password": SECRET, "message": SECRET}) if s == 500
                 else httpx.Response(s, text="slow"))
        out = await _run(name)
        assert SECRET not in out
    def boom(req):
        raise httpx.ReadTimeout(SECRET, request=req)
    _handler(boom)
    assert SECRET not in await _run(name)
    _handler(lambda req: httpx.Response(200, text=SECRET, headers={"content-type": "text/html"}))
    assert SECRET not in await _run(name)
    assert SECRET not in caplog.text


@pytest.mark.asyncio
async def test_descriptions():
    tools = {t.name: t for t in await _APP.list_tools()}
    for name in PLAIN:
        assert tools[name].description.startswith("Returns a password / secret in plain text"), name
    for op in OPS:
        if op["cls"] in ("restricted_read", "write", "high_risk"):
            assert "[not yet tested with a live account]" in tools[op["name"]].description, op["name"]
    for name in set(BY) - set(PLAIN):
        assert not tools[name].description.startswith("Returns a password"), name
