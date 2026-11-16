"""Unit tests for HttpRequestExecutor.

The tests use a local aiohttp test server on 127.0.0.1 (no external network), a fake
Azure credential, and a fake clock, so no real endpoint, identity, or wall-clock wait
is involved. All hosts, tokens, and values are synthetic.
"""

import asyncio
import email.utils
import json
import logging
import re
import socket
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs

import aiohttp
import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestServer
from azure.core.credentials import AccessToken

from contentflow.models import Content, ContentIdentifier
from contentflow.executors import http_request_executor as module
from contentflow.executors.http_request_executor import (
    HttpRequestError,
    HttpRequestExecutor,
)

TOKEN = "test-token-value"
SCOPE = "api://example-service/.default"
RESULT_KEYS = {"status", "http_status", "body", "error", "elapsed_ms"}


# ---------------------------------------------------------------------------
# Helpers (T001)
# ---------------------------------------------------------------------------

def _make_content(data: Optional[dict] = None, canonical_id: str = "test-item") -> Content:
    return Content(
        id=ContentIdentifier(canonical_id=canonical_id, unique_id=canonical_id),
        data=data if data is not None else {},
    )


def _settings(**overrides) -> dict:
    """Minimal valid settings with synthetic values, merged with overrides."""
    settings = {
        "url": "https://example.test/api/run",
        "token_scope": SCOPE,
    }
    settings.update(overrides)
    return settings


@dataclass
class Reply:
    """One scripted answer of the local endpoint."""

    status: int = 200
    json_body: Any = None
    text: Optional[str] = None
    headers: Dict[str, str] = field(default_factory=dict)


@dataclass
class Seen:
    """One request received by the local endpoint."""

    method: str
    path: str
    raw_query: str
    headers: Dict[str, str]  # header names lower-cased
    body: Any  # parsed JSON body, or None
    raw_body: bytes


class LocalEndpoint:
    """Scripted HTTP endpoint with a request log. The last scripted reply repeats."""

    def __init__(self) -> None:
        self.requests: List[Seen] = []
        self.events: List[str] = []
        self.server: Optional[TestServer] = None
        self._scripts: Dict[str, List[Reply]] = {}
        self._positions: Dict[str, int] = {}
        self._dynamic: Dict[str, Callable[[Seen], Any]] = {}

    def script(self, path: str, *replies: Reply) -> None:
        self._scripts[path] = list(replies)
        self._positions[path] = 0

    def on(self, path: str, fn: Callable[[Seen], Any]) -> None:
        """Answer with an async function (Seen) -> Reply."""
        self._dynamic[path] = fn

    def url(self, path: str = "/run") -> str:
        assert self.server is not None
        return f"http://127.0.0.1:{self.server.port}{path}"

    def paths(self) -> List[str]:
        return [r.path for r in self.requests]

    async def _handle(self, request: web.Request) -> web.StreamResponse:
        raw = await request.read()
        body = None
        if raw:
            try:
                body = json.loads(raw)
            except ValueError:
                body = None
        seen = Seen(
            method=request.method,
            path=request.path,
            raw_query=request.rel_url.raw_query_string,
            headers={k.lower(): v for k, v in request.headers.items()},
            body=body,
            raw_body=raw,
        )
        self.requests.append(seen)

        if request.path in self._dynamic:
            reply = await self._dynamic[request.path](seen)
        elif request.path in self._scripts:
            replies = self._scripts[request.path]
            position = self._positions[request.path]
            self._positions[request.path] = position + 1
            reply = replies[min(position, len(replies) - 1)]
        else:
            reply = Reply(200, json_body={"ok": True})

        if reply.json_body is not None:
            return web.json_response(reply.json_body, status=reply.status, headers=reply.headers)
        if reply.text is not None:
            return web.Response(text=reply.text, status=reply.status, headers=reply.headers)
        return web.Response(status=reply.status, headers=reply.headers)


@pytest_asyncio.fixture
async def local_endpoint():
    endpoint = LocalEndpoint()
    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", endpoint._handle)
    server = TestServer(app)
    await server.start_server(access_log=None)
    endpoint.server = server
    try:
        yield endpoint
    finally:
        await server.close()


class FakeTime:
    """Recording replacement for the executor's `_sleep`, `_monotonic`, and `_wall_clock`."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.wall = float(int(time.time()))
        self.sleeps: List[float] = []

    def monotonic(self) -> float:
        return self.now

    def wall_clock(self) -> float:
        return self.wall

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds
        self.wall += seconds
        await asyncio.sleep(0)

    def install(self, executor: HttpRequestExecutor) -> HttpRequestExecutor:
        executor._sleep = self.sleep
        executor._monotonic = self.monotonic
        executor._wall_clock = self.wall_clock
        return executor


@pytest.fixture
def fake_time() -> FakeTime:
    return FakeTime()


class FakeCredential:
    """Stands in for azure.identity.aio.DefaultAzureCredential."""

    def __init__(self, fake_time: FakeTime) -> None:
        self._fake_time = fake_time
        self.scopes: List[tuple] = []
        self.fail_with: Optional[BaseException] = None
        self.close = AsyncMock()
        self.factory: Optional[MagicMock] = None

    async def get_token(self, *scopes, **kwargs) -> AccessToken:
        self.scopes.append(scopes)
        if self.fail_with is not None:
            raise self.fail_with
        return AccessToken(TOKEN, int(self._fake_time.wall + 3600))


@pytest.fixture
def fake_credential(fake_time):
    credential = FakeCredential(fake_time)
    factory = MagicMock(return_value=credential)
    credential.factory = factory
    with patch("contentflow.executors.http_request_executor.DefaultAzureCredential", factory):
        yield credential


def _make_executor(fake_time: FakeTime, **overrides) -> HttpRequestExecutor:
    executor = HttpRequestExecutor(id="http_test", settings=_settings(**overrides))
    return fake_time.install(executor)


async def _run(executor: HttpRequestExecutor, items):
    """Run the batch the way the workflow does (`process_input`)."""
    return await executor.process_input(items, MagicMock())


def _record(content: Content, field_name: str = "http_response") -> dict:
    return content.data[field_name]


def _closed_loopback_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_helpers_collect_and_build_executor(fake_time):
    """T001 smoke check: the helpers build a valid executor."""
    executor = _make_executor(fake_time)
    assert executor.id == "http_test"


# ---------------------------------------------------------------------------
# AC-22 — invalid configuration rejected (T002)
# ---------------------------------------------------------------------------

_SECRET = "SECRETVALUE"

INVALID_CONFIGS = [
    ("missing_url", {"url": ""}, "url", []),
    ("http_non_loopback", {"url": f"http://secret-host.example.test/p?t={_SECRET}"}, "url", [_SECRET, "secret-host"]),
    ("relative_url", {"url": f"/relative/{_SECRET}"}, "url", [_SECRET]),
    ("unsupported_method", {"method": f"TRACE{_SECRET}"}, "method", [_SECRET]),
    ("unsupported_auth", {"auth_type": f"basic{_SECRET}"}, "auth_type", [_SECRET]),
    ("managed_identity_without_scope", {"token_scope": ""}, "token_scope", []),
    ("scope_without_default_suffix", {"token_scope": f"api://example-service/{_SECRET}"}, "token_scope", [_SECRET]),
    ("embedded_placeholder_in_url", {"url": f"https://example.test/${{{_SECRET}}}/x"}, "url", [_SECRET]),
    ("embedded_placeholder_in_header", {"headers": {"X-Key": f"prefix-${{{_SECRET}}}"}}, "headers", [_SECRET]),
    ("unresolved_whole_header_variable", {"headers": {"X-Key": "${HTTP_TEST_UNSET_VARIABLE_ZZ}"}}, "headers", ["HTTP_TEST_UNSET_VARIABLE_ZZ"]),
    ("embedded_placeholder_in_body_static", {"body_static": {"a": {"b": [f"x-${{{_SECRET}}}"]}}}, "body_static", [_SECRET]),
    ("embedded_placeholder_in_scope", {"token_scope": f"api://${{{_SECRET}}}/.default"}, "token_scope", [_SECRET]),
    ("embedded_placeholder_in_allowed_hosts", {"allowed_hosts": [f"${{{_SECRET}}}.example.test"]}, "allowed_hosts", [_SECRET]),
    ("body_key_in_mapping_and_static", {"body_mapping": {f"k{_SECRET}": "a"}, "body_static": {f"k{_SECRET}": 1}}, "body_mapping", [_SECRET]),
    ("static_authorization_with_managed_identity", {"headers": {"authorization": f"Bearer {_SECRET}"}}, "headers", [_SECRET]),
    ("allowed_host_with_scheme", {"allowed_hosts": [f"https://{_SECRET}.example.test"]}, "allowed_hosts", [_SECRET]),
    ("allowed_host_with_port", {"allowed_hosts": [f"{_SECRET}.example.test:443"]}, "allowed_hosts", [_SECRET]),
    ("allowed_host_with_path", {"allowed_hosts": [f"{_SECRET}.example.test/x"]}, "allowed_hosts", [_SECRET]),
    ("no_continue_without_fail_pipeline", {"continue_on_error": False, "fail_pipeline_on_error": False}, "continue_on_error", []),
    ("max_retries_too_high", {"max_retries": 11}, "max_retries", []),
    ("timeout_seconds_zero", {"timeout_seconds": 0}, "timeout_seconds", []),
    ("poll_interval_zero", {"poll_interval_seconds": 0}, "poll_interval_seconds", []),
    ("backoff_below_one_second", {"retry_backoff_seconds": 0.5}, "retry_backoff_seconds", []),
    ("max_concurrent_zero", {"max_concurrent": 0}, "max_concurrent", []),
]


@pytest.mark.parametrize(
    "overrides,setting,forbidden",
    [pytest.param(o, s, f, id=i) for i, o, s, f in INVALID_CONFIGS],
)
def test_ac22_invalid_configuration_rejected(overrides, setting, forbidden):
    with pytest.raises(ValueError) as excinfo:
        HttpRequestExecutor(id="http_test", settings=_settings(**overrides))
    message = str(excinfo.value)
    assert setting in message
    for fragment in forbidden:
        assert fragment not in message


@pytest.mark.parametrize(
    "overrides",
    [
        {"url": "http://127.0.0.1:8080/hook"},
        {"url": "http://localhost/hook"},
        {"url": "http://[::1]:8080/hook"},
        {"auth_type": "none", "token_scope": ""},
        {"method": "get"},
        {"allowed_hosts": ["status.example.test", "::1"]},
        {"allowed_hosts": "a.example.test, b.example.test"},
        {"headers": json.dumps({"X-Trace": "abc"})},
        {"continue_on_error": False, "fail_pipeline_on_error": True},
    ],
)
def test_ac22_valid_configurations_accepted(overrides):
    HttpRequestExecutor(id="http_test", settings=_settings(**overrides))


# ---------------------------------------------------------------------------
# AC-23 — resources released (T002)
# ---------------------------------------------------------------------------

async def test_ac23_resources_released_after_run(local_endpoint, fake_credential, fake_time):
    events = local_endpoint.events
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"))
    original_send = executor._send_once

    async def spy_send(*args, **kwargs):
        response = await original_send(*args, **kwargs)
        events.append(f"response_read:{response.status}")
        return response

    executor._send_once = spy_send
    original_close = aiohttp.ClientSession.close

    async def spy_close(session):
        events.append("session_closed")
        await original_close(session)

    fake_credential.close.side_effect = lambda: events.append("credential_closed")

    items = [_make_content({"n": i}, canonical_id=f"item-{i}") for i in range(3)]
    with patch.object(aiohttp.ClientSession, "close", spy_close):
        result = await _run(executor, items)

    assert [_record(c)["status"] for c in result] == ["succeeded"] * 3
    fake_credential.close.assert_awaited_once()
    assert events.count("session_closed") == 1
    last_response = max(i for i, e in enumerate(events) if e.startswith("response_read"))
    assert events.index("session_closed") > last_response
    assert events.index("credential_closed") > last_response
    assert module._RESOURCES.get() is None


async def test_ac23_failing_batch_waits_for_in_flight_item_then_raises(local_endpoint, fake_credential, fake_time):
    events = local_endpoint.events

    async def answer(seen: Seen) -> Reply:
        if seen.body and seen.body.get("mode") == "slow":
            await asyncio.sleep(0.3)
            return Reply(200, json_body={"done": "slow"})
        return Reply(400, json_body={"error": "bad request"})

    local_endpoint.on("/run", answer)
    executor = _make_executor(
        fake_time,
        url=local_endpoint.url("/run"),
        body_mapping={"mode": "mode"},
        continue_on_error=False,
        fail_pipeline_on_error=True,
    )
    original_send = executor._send_once

    async def spy_send(*args, **kwargs):
        response = await original_send(*args, **kwargs)
        events.append(f"response_read:{response.status}")
        return response

    executor._send_once = spy_send
    original_close = aiohttp.ClientSession.close

    async def spy_close(session):
        events.append("session_closed")
        await original_close(session)

    fake_credential.close.side_effect = lambda: events.append("credential_closed")

    failing = _make_content({"mode": "fail"}, canonical_id="failing")
    slow = _make_content({"mode": "slow"}, canonical_id="slow")
    with patch.object(aiohttp.ClientSession, "close", spy_close):
        with pytest.raises(HttpRequestError) as excinfo:
            await _run(executor, [failing, slow])

    # The slow item finished (and is recorded) before anything was closed.
    assert _record(slow)["status"] == "succeeded"
    assert _record(failing)["status"] == "failed"
    assert events[:2] == ["response_read:400", "response_read:200"]
    assert events.index("session_closed") > events.index("response_read:200")
    assert events.index("credential_closed") > events.index("response_read:200")
    fake_credential.close.assert_awaited_once()
    assert module._RESOURCES.get() is None
    assert str(excinfo.value) == "HTTP 400"


async def test_ac23_resources_closed_when_every_item_fails_fast(local_endpoint, fake_credential, fake_time):
    local_endpoint.script("/run", Reply(500, text="boom"))
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), max_retries=0)
    await _run(executor, [_make_content({"a": 1})])
    fake_credential.close.assert_awaited_once()
    assert module._RESOURCES.get() is None


# ---------------------------------------------------------------------------
# Scenario 1 — call per item and store the response (T004)
# ---------------------------------------------------------------------------

async def test_ac01_managed_identity_bearer_token_for_scope(local_endpoint, fake_credential, fake_time):
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"))
    content = _make_content({"a": 1})

    await _run(executor, content)

    assert len(local_endpoint.requests) == 1
    assert local_endpoint.requests[0].headers["authorization"] == f"Bearer {TOKEN}"
    assert fake_credential.scopes == [(SCOPE,)]
    fake_credential.close.assert_awaited_once()


async def test_ac01_token_cached_per_batch_and_refreshed_near_expiry(local_endpoint, fake_credential, fake_time):
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), max_concurrent=1)

    await _run(executor, [_make_content({"n": 1}, "a"), _make_content({"n": 2}, "b")])
    assert len(fake_credential.scopes) == 1  # cached for the second item

    # Within one batch: expire the cached token between two calls.
    async def advance(seen: Seen) -> Reply:
        fake_time.wall += 3400  # less than 300 s of validity left afterwards
        return Reply(200, json_body={"ok": True})

    local_endpoint.on("/run", advance)
    fake_credential.scopes.clear()
    await _run(executor, [_make_content({"n": 1}, "a"), _make_content({"n": 2}, "b")])
    assert len(fake_credential.scopes) == 2


async def test_ac02_auth_none_sends_static_headers_without_token(local_endpoint, fake_credential, fake_time, monkeypatch):
    monkeypatch.setenv("HTTP_TEST_HEADER_VALUE", "value-from-environment")
    executor = _make_executor(
        fake_time,
        url=local_endpoint.url("/run"),
        auth_type="none",
        token_scope="",
        headers={"X-Static": "plain", "X-From-Env": "${HTTP_TEST_HEADER_VALUE}"},
    )

    await _run(executor, _make_content({"a": 1}))

    seen = local_endpoint.requests[0]
    assert "authorization" not in seen.headers
    assert seen.headers["x-static"] == "plain"
    assert seen.headers["x-from-env"] == "value-from-environment"
    assert fake_credential.scopes == []
    fake_credential.factory.assert_not_called()


async def test_ac03_body_from_mapping_and_static_omits_missing(local_endpoint, fake_credential, fake_time, monkeypatch):
    monkeypatch.setenv("HTTP_TEST_STATIC_VALUE", "static-from-environment")
    executor = _make_executor(
        fake_time,
        url=local_endpoint.url("/run"),
        body_mapping={"title": "doc.title", "owner": "doc.owner"},
        body_static={"source": "pipeline", "key": "${HTTP_TEST_STATIC_VALUE}", "nested": {"flag": True}},
    )
    content = _make_content({"doc": {"title": "Quarterly report"}})

    await _run(executor, content)

    assert local_endpoint.requests[0].body == {
        "title": "Quarterly report",
        "source": "pipeline",
        "key": "static-from-environment",
        "nested": {"flag": True},
    }


async def test_edge_item_without_data_still_calls(local_endpoint, fake_credential, fake_time):
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), body_mapping={"title": "doc.title"})
    content = _make_content({})

    await _run(executor, content)

    assert len(local_endpoint.requests) == 1
    assert local_endpoint.requests[0].body == {}
    assert _record(content)["status"] == "succeeded"


async def test_ac04_missing_paths_sent_as_null_when_enabled(local_endpoint, fake_credential, fake_time):
    executor = _make_executor(
        fake_time,
        url=local_endpoint.url("/run"),
        body_mapping={"title": "doc.title", "owner": "doc.owner"},
        body_static={"source": "pipeline"},
        include_missing_as_null=True,
    )

    await _run(executor, _make_content({"doc": {"title": "Quarterly report"}}))

    assert local_endpoint.requests[0].body == {
        "title": "Quarterly report",
        "owner": None,
        "source": "pipeline",
    }


async def test_ac05_query_mapping_adds_query_parameters(local_endpoint, fake_credential, fake_time):
    executor = _make_executor(
        fake_time,
        url=local_endpoint.url("/run?existing=1"),
        method="GET",
        query_mapping={
            "q": "search.term",
            "n": "count",
            "flag": "enabled",
            "tags": "tags",
            "missing": "does.not.exist",
        },
    )
    content = _make_content(
        {"search": {"term": "hello world & more"}, "count": 3, "enabled": True, "tags": ["a", "b"]}
    )

    await _run(executor, content)

    seen = local_endpoint.requests[0]
    assert seen.method == "GET"
    assert parse_qs(seen.raw_query) == {
        "existing": ["1"],
        "q": ["hello world & more"],
        "n": ["3"],
        "flag": ["true"],
        "tags": ['["a","b"]'],
    }
    assert seen.raw_query.count("&") == 4  # five parameters; the '&' in the value is encoded
    assert " " not in seen.raw_query
    assert seen.body is None  # no body configured


async def test_ac06_json_2xx_response_stored(local_endpoint, fake_credential, fake_time):
    local_endpoint.script("/run", Reply(200, json_body={"verdict": "ok", "items": [1, 2]}))
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"))
    content = _make_content({"a": 1})

    result = await _run(executor, content)

    assert result is content
    record = _record(content)
    assert set(record) == RESULT_KEYS
    assert record["status"] == "succeeded"
    assert record["http_status"] == 200
    assert record["body"] == {"verdict": "ok", "items": [1, 2]}
    assert record["error"] is None
    assert isinstance(record["elapsed_ms"], int) and record["elapsed_ms"] >= 0


async def test_ac06_custom_output_field_and_only_that_field_written(local_endpoint, fake_credential, fake_time):
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), output_field="triage_result")
    content = _make_content({"a": 1})

    await _run(executor, content)

    assert set(content.data) == {"a", "triage_result"}
    assert set(content.data["triage_result"]) == RESULT_KEYS


async def test_ac07_text_and_empty_responses_stored(local_endpoint, fake_credential, fake_time):
    local_endpoint.script("/text", Reply(200, text="plain text answer"))
    local_endpoint.script("/empty", Reply(204))
    local_endpoint.script("/badjson", Reply(200, text="{not json", headers={"Content-Type": "application/json"}))

    text_item, empty_item, bad_item = _make_content({}, "t"), _make_content({}, "e"), _make_content({}, "b")
    await _run(_make_executor(fake_time, url=local_endpoint.url("/text")), text_item)
    await _run(_make_executor(fake_time, url=local_endpoint.url("/empty")), empty_item)
    await _run(_make_executor(fake_time, url=local_endpoint.url("/badjson")), bad_item)

    assert (_record(text_item)["status"], _record(text_item)["body"]) == ("succeeded", "plain text answer")
    assert (_record(empty_item)["status"], _record(empty_item)["body"]) == ("succeeded", None)
    assert _record(empty_item)["http_status"] == 204
    assert (_record(bad_item)["status"], _record(bad_item)["body"]) == ("succeeded", "{not json")


async def test_ac08_response_path_extracts_value(local_endpoint, fake_credential, fake_time):
    local_endpoint.script("/run", Reply(200, json_body={"a": {"b": {"verdict": "ok"}, "c": 1}, "z": 0}))
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), response_path="a.b")
    content = _make_content({})

    await _run(executor, content)

    record = _record(content)
    assert record["status"] == "succeeded"
    assert record["body"] == {"verdict": "ok"}


@pytest.mark.parametrize(
    "reply",
    [
        Reply(200, json_body={"a": {"c": 1}}),
        Reply(200, json_body={"a": 5}),
        Reply(200, text="not json at all"),
        Reply(204),
    ],
    ids=["missing_key", "path_through_scalar", "non_json_body", "empty_body"],
)
async def test_ac08_response_path_missing_gives_failed_result(local_endpoint, fake_credential, fake_time, reply):
    local_endpoint.script("/run", reply)
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), response_path="a.b")
    content = _make_content({})

    await _run(executor, content)

    record = _record(content)
    assert record["status"] == "failed"
    assert record["http_status"] == reply.status
    assert record["error"] == "response_path 'a.b' not found"
    assert record["body"] == (reply.json_body if reply.json_body is not None else reply.text)


async def test_ac20_condition_not_met_passes_item_unchanged(local_endpoint, fake_credential, fake_time):
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), condition="data.run == true")
    skipped = _make_content({"run": False}, "skipped")
    ctx = MagicMock()
    ctx.send_message = AsyncMock()
    ctx.yield_output = AsyncMock()

    await executor.handle_content(skipped, ctx)

    assert local_endpoint.requests == []
    assert "http_response" not in skipped.data
    ctx.send_message.assert_awaited_once_with(skipped)
    ctx.yield_output.assert_awaited_once_with(skipped)

    # The same executor calls the endpoint for an item that meets the condition.
    ctx2 = MagicMock()
    ctx2.send_message = AsyncMock()
    ctx2.yield_output = AsyncMock()
    matching = _make_content({"run": True}, "matching")
    await executor.handle_content(matching, ctx2)
    assert len(local_endpoint.requests) == 1
    assert _record(matching)["status"] == "succeeded"


# ---------------------------------------------------------------------------
# Scenario 3 — transient failures, time budget, error propagation (T006)
# ---------------------------------------------------------------------------

async def test_ac14_redirect_not_followed(local_endpoint, fake_credential, fake_time):
    local_endpoint.script("/run", Reply(302, headers={"Location": "/elsewhere"}))
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"))
    content = _make_content({})

    await _run(executor, content)

    assert local_endpoint.paths() == ["/run"]  # the redirect target is never requested
    record = _record(content)
    assert record["status"] == "failed"
    assert record["http_status"] == 302
    assert record["error"] == "redirect not followed (HTTP 302)"
    assert fake_time.sleeps == []


async def test_ac15_429_and_5xx_retried_then_succeeded(local_endpoint, fake_credential, fake_time):
    local_endpoint.script(
        "/run",
        Reply(429, text="slow down", headers={"Retry-After": "3"}),
        Reply(503, text="unavailable"),
        Reply(200, json_body={"done": True}),
    )
    executor = _make_executor(
        fake_time, url=local_endpoint.url("/run"), max_retries=3, retry_backoff_seconds=1, retry_backoff_factor=2
    )
    content = _make_content({})

    await _run(executor, content)

    assert len(local_endpoint.requests) == 3
    assert fake_time.sleeps == [3, 2]
    record = _record(content)
    assert (record["status"], record["http_status"], record["body"]) == ("succeeded", 200, {"done": True})


async def test_ac15_retry_after_http_date_honored_for_retry(local_endpoint, fake_credential, fake_time):
    when = email.utils.formatdate(fake_time.wall + 7, usegmt=True)
    local_endpoint.script("/run", Reply(503, headers={"Retry-After": when}), Reply(200, json_body={"ok": 1}))
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"))

    await _run(executor, _make_content({}))

    assert fake_time.sleeps == [7]
    assert len(local_endpoint.requests) == 2


async def test_ac15_retry_after_capped_at_sixty_seconds(local_endpoint, fake_credential, fake_time):
    local_endpoint.script("/run", Reply(429, headers={"Retry-After": "120"}), Reply(200, json_body={"ok": 1}))
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"))

    await _run(executor, _make_content({}))

    assert fake_time.sleeps == [60]


@pytest.mark.parametrize("retry_after", ["abc", "0", "-5", "PAST_DATE", "1.5", ""])
async def test_edge_invalid_retry_after_falls_back(local_endpoint, fake_credential, fake_time, retry_after):
    if retry_after == "PAST_DATE":
        retry_after = email.utils.formatdate(fake_time.wall - 120, usegmt=True)
    local_endpoint.script("/run", Reply(429, headers={"Retry-After": retry_after}), Reply(200, json_body={"ok": 1}))
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), retry_backoff_seconds=1)
    content = _make_content({})

    await _run(executor, content)

    assert fake_time.sleeps == [1]  # the backoff applies, never less than one second
    assert all(wait >= 1 for wait in fake_time.sleeps)
    assert _record(content)["status"] == "succeeded"


async def test_edge_5xx_retries_exhausted_keeps_last_status(local_endpoint, fake_credential, fake_time):
    local_endpoint.script("/run", Reply(503, json_body={"error": "unavailable"}))
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), max_retries=2)
    content = _make_content({})

    await _run(executor, content)

    assert len(local_endpoint.requests) == 3  # 1 + max_retries
    assert fake_time.sleeps == [1, 2]
    record = _record(content)
    assert record["status"] == "failed"
    assert record["http_status"] == 503
    assert record["body"] == {"error": "unavailable"}
    assert record["error"] == "HTTP 503"


async def test_edge_max_retries_zero_sends_one_request(local_endpoint, fake_credential, fake_time):
    local_endpoint.script("/run", Reply(503, text="no"))
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), max_retries=0)

    await _run(executor, _make_content({}))

    assert len(local_endpoint.requests) == 1
    assert fake_time.sleeps == []


def _ok_response() -> "module._Response":
    return module._Response(status=200, retry_after=None, location=None, body={"ok": True})


@pytest.mark.parametrize(
    "error",
    [aiohttp.ClientConnectionError(), aiohttp.ClientPayloadError(), asyncio.TimeoutError()],
    ids=["connection_error", "payload_error", "request_timeout"],
)
async def test_ac16_network_error_retried_then_succeeded(fake_credential, fake_time, error):
    executor = _make_executor(fake_time)
    send = AsyncMock(side_effect=[error, _ok_response()])
    with patch.object(executor, "_send_once", send):
        content = _make_content({})
        await _run(executor, content)

    assert send.await_count == 2
    assert fake_time.sleeps == [1]
    assert _record(content)["status"] == "succeeded"


async def test_ac16_network_error_exhausted_gives_failed_result(fake_credential, fake_time):
    port = _closed_loopback_port()
    executor = _make_executor(fake_time, url=f"http://127.0.0.1:{port}/secret/path?token=abc", max_retries=1)
    content = _make_content({})

    await _run(executor, content)

    record = _record(content)
    assert record["status"] == "failed"
    assert record["http_status"] is None
    assert re.fullmatch(r"network error \(Client\w+\) after 2 attempts", record["error"])
    assert "127.0.0.1" not in record["error"] and "secret" not in record["error"]
    assert fake_time.sleeps == [1]


async def test_ac16_other_client_error_not_retried(fake_credential, fake_time):
    executor = _make_executor(fake_time)
    send = AsyncMock(side_effect=aiohttp.InvalidURL("https://example.test/secret"))
    with patch.object(executor, "_send_once", send):
        content = _make_content({})
        await _run(executor, content)

    assert send.await_count == 1
    assert fake_time.sleeps == []
    record = _record(content)
    assert record["status"] == "failed"
    assert record["error"] == "request failed (InvalidURL)"


async def test_edge_token_failure_gives_failed_result(local_endpoint, fake_credential, fake_time):
    fake_credential.fail_with = RuntimeError("tenant-secret-detail")
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"))
    content = _make_content({})

    await _run(executor, content)

    record = _record(content)
    assert record["status"] == "failed"
    assert record["http_status"] is None
    assert record["error"] == "token acquisition failed (RuntimeError)"
    assert local_endpoint.requests == []
    assert len(fake_credential.scopes) == 1  # not retried
    fake_credential.close.assert_awaited_once()


@pytest.mark.parametrize("status", [400, 401, 403, 404])
async def test_ac17_client_error_not_retried(local_endpoint, fake_credential, fake_time, status):
    local_endpoint.script("/run", Reply(status, json_body={"error": f"code {status}"}))
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"))
    content = _make_content({})

    await _run(executor, content)

    assert len(local_endpoint.requests) == 1
    assert fake_time.sleeps == []
    record = _record(content)
    assert record["status"] == "failed"
    assert record["http_status"] == status
    assert record["body"] == {"error": f"code {status}"}
    assert record["error"] == f"HTTP {status}"


async def test_ac18_continue_on_error_writes_failed_result_and_batch_continues(local_endpoint, fake_credential, fake_time):
    async def answer(seen: Seen) -> Reply:
        if seen.body and seen.body.get("mode") == "bad":
            return Reply(400, json_body={"error": "rejected"})
        return Reply(200, json_body={"mode": seen.body.get("mode")})

    local_endpoint.on("/run", answer)
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), body_mapping={"mode": "mode"})
    items = [
        _make_content({"mode": "first"}, "one"),
        _make_content({"mode": "bad"}, "two"),
        _make_content({"mode": "third"}, "three"),
    ]

    result = await _run(executor, items)  # must not raise

    assert [c.id.canonical_id for c in result] == ["one", "two", "three"]
    assert [_record(c)["status"] for c in result] == ["succeeded", "failed", "succeeded"]
    assert _record(result[1])["http_status"] == 400
    assert _record(result[0])["body"] == {"mode": "first"}
    assert _record(result[2])["body"] == {"mode": "third"}


async def test_edge_unexpected_error_reports_type_only(fake_credential, fake_time):
    executor = _make_executor(fake_time)
    send = AsyncMock(side_effect=RuntimeError("https://example.test/secret-path?sig=abc"))
    with patch.object(executor, "_send_once", send):
        content = _make_content({})
        await _run(executor, content)

    record = _record(content)
    assert record["status"] == "failed"
    assert record["error"] == "unexpected error (RuntimeError)"
    assert "secret" not in json.dumps(record)


async def test_ac19_without_continue_on_error_raises(local_endpoint, fake_credential, fake_time):
    local_endpoint.script("/run", Reply(400, json_body={"error": "rejected"}))
    executor = _make_executor(
        fake_time, url=local_endpoint.url("/run"), continue_on_error=False, fail_pipeline_on_error=True
    )
    content = _make_content({})

    with pytest.raises(HttpRequestError) as excinfo:
        await _run(executor, content)

    error = excinfo.value
    assert str(error) == "HTTP 400"
    assert "127.0.0.1" not in str(error)
    assert error.__cause__ is None and error.__suppress_context__ is True
    assert error.__context__ is None
    record = _record(content)  # the failed result is written before the error is raised
    assert (record["status"], record["http_status"], record["error"]) == ("failed", 400, "HTTP 400")
    fake_credential.close.assert_awaited_once()


async def test_ac28_item_time_budget_gives_failed_result(local_endpoint, fake_credential, fake_time):
    local_endpoint.script("/run", Reply(503, json_body={"error": "unavailable"}))
    executor = _make_executor(
        fake_time,
        url=local_endpoint.url("/run"),
        timeout_secs=8,  # item budget: 8 - 5 = 3 seconds
        max_retries=10,
        retry_backoff_seconds=1,
        retry_backoff_factor=2,
        async_polling=False,
    )
    content = _make_content({})
    start = fake_time.now

    await _run(executor, content)

    record = _record(content)
    assert record["status"] == "failed"
    assert record["error"].startswith("time budget exceeded")
    assert record["http_status"] == 503  # the last status is kept
    assert record["body"] == {"error": "unavailable"}
    assert sum(fake_time.sleeps) <= 3
    assert fake_time.now - start <= 3
    assert len(local_endpoint.requests) < 11  # retrying stopped before max_retries ran out


async def test_ac28_budget_caps_every_wait_to_time_left(local_endpoint, fake_credential, fake_time):
    local_endpoint.script("/run", Reply(429, headers={"Retry-After": "60"}))
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), timeout_secs=10, async_polling=False)
    content = _make_content({})

    await _run(executor, content)

    assert fake_time.sleeps == [5]  # one wait, capped to the 5 seconds of budget
    assert _record(content)["error"].startswith("time budget exceeded")
    assert len(local_endpoint.requests) == 1


def test_ac28_worst_case_warning_logged(caplog):
    with caplog.at_level(logging.WARNING, logger="contentflow.executors.http_request_executor"):
        HttpRequestExecutor(id="http_test", settings=_settings(timeout_secs=60))
    messages = [r.getMessage() for r in caplog.records if r.name == "contentflow.executors.http_request_executor"]
    assert any("time budget" in m and "worst" in m for m in messages)

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="contentflow.executors.http_request_executor"):
        HttpRequestExecutor(
            id="http_test",
            settings=_settings(max_retries=0, timeout_seconds=1, async_polling=False, timeout_secs=600),
        )
    assert not [r for r in caplog.records if r.name == "contentflow.executors.http_request_executor"]


# ---------------------------------------------------------------------------
# Concurrency and resource lifetime details (FR-001, FR-014, D-06)
# ---------------------------------------------------------------------------

async def test_ac06_items_processed_concurrently_up_to_max_concurrent(local_endpoint, fake_credential, fake_time):
    state = {"in_flight": 0, "peak": 0}

    async def answer(seen: Seen) -> Reply:
        state["in_flight"] += 1
        state["peak"] = max(state["peak"], state["in_flight"])
        await asyncio.sleep(0.05)
        state["in_flight"] -= 1
        return Reply(200, json_body={"ok": True})

    local_endpoint.on("/run", answer)
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"), max_concurrent=2)
    items = [_make_content({"n": i}, f"item-{i}") for i in range(6)]

    result = await _run(executor, items)

    assert [_record(c)["status"] for c in result] == ["succeeded"] * 6
    assert state["peak"] == 2


async def test_edge_direct_process_content_item_opens_and_closes_own_resources(local_endpoint, fake_credential, fake_time):
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"))
    content = _make_content({"a": 1})

    result = await executor.process_content_item(content)

    assert result is content
    assert _record(content)["status"] == "succeeded"
    fake_credential.close.assert_awaited_once()
    assert module._RESOURCES.get() is None


async def test_ac23_concurrent_batches_use_separate_resources(local_endpoint, fake_credential, fake_time):
    executor = _make_executor(fake_time, url=local_endpoint.url("/run"))
    first = [_make_content({"n": 1}, "a")]
    second = [_make_content({"n": 2}, "b")]

    await asyncio.gather(_run(executor, first), _run(executor, second))

    assert fake_credential.factory.call_count == 2
    assert fake_credential.close.await_count == 2
    assert _record(first[0])["status"] == _record(second[0])["status"] == "succeeded"
    assert module._RESOURCES.get() is None


async def test_edge_empty_batch_returns_empty_list_without_opening_resources(fake_credential, fake_time):
    executor = _make_executor(fake_time)

    assert await _run(executor, []) == []
    fake_credential.factory.assert_not_called()
