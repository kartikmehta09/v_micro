"""
HTTP Request Executor.

Calls one configured HTTP endpoint for every content item (typically an Azure
Logic App Request trigger or an Azure REST API), authenticating with a Microsoft
Entra token of the ContentFlow identity, and stores the outcome in
``content.data[output_field]``.
"""

import asyncio
import contextvars
import ipaddress
import json
import logging
import math
import re
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timezone
from email.utils import parsedate_to_datetime
from typing import Any, AsyncIterator, Dict, List, Optional, Set, Union

import aiohttp
from agent_framework import WorkflowContext
from azure.identity.aio import DefaultAzureCredential
from yarl import URL

from .parallel_executor import ParallelExecutor
from ..models import Content
from ..utils.make_safe_json import make_safe_json

logger = logging.getLogger("contentflow.executors.http_request_executor")

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
ALLOWED_METHODS = ("POST", "GET", "PUT", "PATCH", "DELETE")
AUTH_TYPES = ("none", "managed_identity")

DEFAULT_ITEM_TIMEOUT_SECS = 600
ITEM_BUDGET_MARGIN_SECS = 5  # the item budget is kept this far below the item timeout
MIN_WAIT_SECS = 1  # no retry or poll wait is shorter than this, unless a deadline cuts it
MAX_RETRY_WAIT_SECS = 60
TOKEN_REFRESH_MARGIN_SECS = 300

_HOST_NAME = re.compile(r"[a-z0-9]([a-z0-9._-]*[a-z0-9])?")
_DELTA_SECONDS = re.compile(r"[0-9]+")

# Client-side errors that are retried; every other aiohttp.ClientError is final.
_RETRYABLE_ERRORS = (aiohttp.ClientConnectionError, aiohttp.ClientPayloadError, asyncio.TimeoutError)


class HttpRequestError(Exception):
    """Raised for an item whose call finally failed when ``continue_on_error`` is false.

    The message equals the ``error`` of the failed result; it never contains an address,
    a header value, a token, or a body.
    """


class _CallFailed(Exception):
    """Internal: the call ended without a usable answer (never leaves the executor)."""

    def __init__(self, error: str, http_status: Optional[int] = None, body: Any = None):
        super().__init__(error)
        self.error = error
        self.http_status = http_status
        self.body = body


class _DeadlineReached(Exception):
    """Internal: no time is left before the deadline the caller passed."""

    def __init__(self, http_status: Optional[int] = None, body: Any = None):
        super().__init__("deadline reached")
        self.http_status = http_status
        self.body = body


class _TokenError(Exception):
    """Internal: token acquisition failed; only the error type is kept."""

    def __init__(self, type_name: str):
        super().__init__(type_name)
        self.type_name = type_name


@dataclass
class _Response:
    """What `_send_once` returns for one HTTP answer."""

    status: int
    retry_after: Optional[str]
    location: Optional[str]
    body: Any


@dataclass
class _Outcome:
    """The final outcome of one item, before it becomes the result record."""

    status: str  # "succeeded" | "failed"
    http_status: Optional[int]
    body: Any
    error: Optional[str]


@dataclass
class _BatchResources:
    """HTTP connections and identity credential held for the duration of one batch."""

    owner: Any
    session: aiohttp.ClientSession
    credential: Optional[Any]
    token: Optional[str] = None
    token_expires_on: float = 0.0
    token_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


# One batch at a time per asyncio task: concurrent batches never share a session.
_RESOURCES: "contextvars.ContextVar[Optional[_BatchResources]]" = contextvars.ContextVar(
    "http_request_executor_resources", default=None
)


class HttpRequestExecutor(ParallelExecutor):
    """
    Call an HTTP endpoint for every content item and store the response.

    For each item the executor builds a JSON body and query parameters from the
    item's data, sends one request (with a bearer token for the ContentFlow identity
    unless authentication is ``none``), retries transient failures, and writes
    ``{status, http_status, body, error, elapsed_ms}`` to ``content.data[output_field]``.

    Configuration (settings dict; values written as a whole ``${ENV_VAR}`` are resolved
    from the environment, embedded placeholders are rejected):
        - url (str): Endpoint address. Required. ``https``, or ``http`` for loopback hosts.
        - method (str): POST (default), GET, PUT, PATCH, or DELETE.
        - headers (dict): Static headers; secret values must be given as ``${ENV_VAR}``.
        - auth_type (str): ``managed_identity`` (default) or ``none``.
        - token_scope (str): Entra scope, ending in ``/.default``; required for
          ``managed_identity``.
        - body_mapping (dict): Body key -> dotted path in ``content.data``.
        - body_static (dict): Static body values merged into the body.
        - include_missing_as_null (bool): Send missing mapped fields as null (default false).
        - query_mapping (dict): Query parameter -> dotted path in ``content.data``.
        - timeout_seconds (int): Timeout of one request (default 30).
        - max_retries (int): Retries for connection errors, timeouts, 429, and 5xx
          (default 3, at most 10); ``retry_backoff_seconds`` (default 1) and
          ``retry_backoff_factor`` (default 2) shape the waits; ``Retry-After`` is honored.
        - output_field (str): Result field in ``content.data`` (default ``http_response``).
        - response_path (str): Dotted path of the value to store from a JSON response.
        - continue_on_error (bool): Write a failed result and continue (default true);
          false raises and requires ``fail_pipeline_on_error: true``.
        - max_concurrent (int): Items processed concurrently (default 5).
        - timeout_secs (int): Per-item limit of the pipeline (default 600); the step
          stops itself five seconds earlier with a failed result.

    Redirects are never followed. Logs never contain tokens, header values, bodies,
    or the address path and query.

    Example workflow YAML:
        ```yaml
        - id: call_workflow
          type: http_request
          settings:
            url: "${WORKFLOW_URL}"
            token_scope: "https://management.azure.com/.default"
            body_mapping:
              subject: "document.title"
            output_field: "workflow_result"
        ```
    """

    def __init__(
        self,
        id: str,
        settings: Optional[Dict[str, Any]] = None,
        **kwargs,
    ):
        settings = dict(settings or {})
        if settings.get("timeout_secs") in (None, ""):
            settings["timeout_secs"] = DEFAULT_ITEM_TIMEOUT_SECS
        super().__init__(id=id, settings=settings, **kwargs)

        # Time sources are replaceable so tests run without real waiting.
        self._sleep = asyncio.sleep
        self._monotonic = time.monotonic
        self._wall_clock = time.time

        # ---- Concurrency, time limits, error behavior ----
        self.max_concurrent = self._number_setting("max_concurrent", 5, 1)
        self.timeout_secs = self._number_setting("timeout_secs", DEFAULT_ITEM_TIMEOUT_SECS, 1)
        self.continue_on_error = self._bool_setting("continue_on_error", True)
        if not self.continue_on_error and not self.fail_pipeline_on_error:
            raise self._invalid(
                "continue_on_error",
                "false requires fail_pipeline_on_error to be true, "
                "otherwise the error would be swallowed by the pipeline",
            )
        self._item_budget = max(1, self.timeout_secs - ITEM_BUDGET_MARGIN_SECS)

        # ---- Address and method ----
        self._url, self._url_host = self._parse_url()
        self.method = self._string_setting("method", "POST").upper()
        if self.method not in ALLOWED_METHODS:
            raise self._invalid("method", f"must be one of {', '.join(ALLOWED_METHODS)}")

        # ---- Authentication and headers ----
        self.auth_type = self._string_setting("auth_type", "managed_identity").lower()
        if self.auth_type not in AUTH_TYPES:
            raise self._invalid("auth_type", f"must be one of {', '.join(AUTH_TYPES)}")
        self.token_scope = self._string_setting("token_scope", "")
        if self.auth_type == "managed_identity" and not self.token_scope.endswith("/.default"):
            raise self._invalid("token_scope", "is required for managed_identity and must end with '/.default'")
        self._static_headers = self._parse_headers()
        if self.auth_type == "managed_identity" and any(k.lower() == "authorization" for k in self._static_headers):
            raise self._invalid("headers", "must not contain an Authorization header with managed_identity")

        # ---- Request body and query ----
        self._body_mapping = self._parse_mapping("body_mapping")
        self._query_mapping = self._parse_mapping("query_mapping")
        self._body_static = self._parse_body_static()
        if set(self._body_mapping) & set(self._body_static):
            raise self._invalid("body_mapping", "has a key that is also in body_static")
        self.include_missing_as_null = self._bool_setting("include_missing_as_null", False)

        # ---- Timeouts, retries ----
        self.timeout_seconds = self._number_setting("timeout_seconds", 30, 1)
        self.async_polling = self._bool_setting("async_polling", True)
        self.poll_interval_seconds = self._number_setting("poll_interval_seconds", 5, 1)
        self.polling_timeout_seconds = self._number_setting("polling_timeout_seconds", 300, 1)
        self.max_retries = self._number_setting("max_retries", 3, 0, 10)
        self.retry_backoff_seconds = self._number_setting("retry_backoff_seconds", 1, 1, integer=False)
        self.retry_backoff_factor = self._number_setting("retry_backoff_factor", 2, 1, integer=False)

        # ---- Hosts that may be called ----
        self._allowed_hosts: Set[str] = {self._url_host} | self._parse_allowed_hosts()

        # ---- Output ----
        self.output_field = self._string_setting("output_field", "http_response")
        if not self.output_field:
            raise self._invalid("output_field", "must not be empty")
        self.response_path = self._string_setting("response_path", "")

        self._warn_if_worst_case_exceeds_budget()

    # ------------------------------------------------------------------
    # Settings parsing and validation
    # ------------------------------------------------------------------

    def _invalid(self, setting: str, problem: str) -> ValueError:
        """A configuration error that names the setting, never its value."""
        return ValueError(f"Invalid setting '{setting}' for executor '{self.id}': {problem}")

    def _opt(self, name: str, default: Any) -> Any:
        value = self.get_setting(name, default=default)
        return default if value is None else value

    def _string_setting(self, name: str, default: str) -> str:
        value = self._opt(name, default)
        if not isinstance(value, str):
            raise self._invalid(name, "must be a string")
        self._reject_placeholder(name, value)
        return value.strip()

    def _bool_setting(self, name: str, default: bool) -> bool:
        value = self._opt(name, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            return value.strip().lower() == "true"
        raise self._invalid(name, "must be true or false")

    def _number_setting(
        self,
        name: str,
        default: Union[int, float],
        minimum: Union[int, float],
        maximum: Optional[Union[int, float]] = None,
        integer: bool = True,
    ) -> Union[int, float]:
        value = self._opt(name, default)
        if isinstance(value, str):
            try:
                value = float(value.strip())
            except ValueError:
                raise self._invalid(name, "must be a number") from None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise self._invalid(name, "must be a number")
        if integer:
            if int(value) != value:
                raise self._invalid(name, "must be a whole number")
            value = int(value)
        if value < minimum or (maximum is not None and value > maximum):
            limits = f"at least {minimum}" if maximum is None else f"between {minimum} and {maximum}"
            raise self._invalid(name, f"must be {limits}")
        return value

    def _dict_setting(self, name: str) -> Dict[str, Any]:
        value = self._opt(name, {})
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                raise self._invalid(name, "must be an object (or a JSON object string)") from None
        if not isinstance(value, dict):
            raise self._invalid(name, "must be an object")
        for key in value:
            if not isinstance(key, str) or not key.strip():
                raise self._invalid(name, "keys must be non-empty strings")
            self._reject_placeholder(name, key)
        return value

    def _reject_placeholder(self, setting: str, value: Any) -> None:
        """Only whole ``${ENV_VAR}`` values are resolved; any ``${`` left over is an error."""
        if isinstance(value, str):
            if "${" in value:
                raise self._invalid(
                    setting,
                    "contains a '${' placeholder that is not a whole, resolvable ${ENV_VAR} value",
                )
        elif isinstance(value, dict):
            for key, item in value.items():
                self._reject_placeholder(setting, key)
                self._reject_placeholder(setting, item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self._reject_placeholder(setting, item)

    def _resolve_deep(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._resolve_setting_value(value)
        if isinstance(value, dict):
            return {key: self._resolve_deep(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._resolve_deep(item) for item in value]
        return value

    def _parse_url(self) -> "tuple[URL, str]":
        raw = self.get_setting("url", default=None)
        if not isinstance(raw, str) or not raw.strip():
            raise self._invalid("url", "is required")
        self._reject_placeholder("url", raw)
        try:
            url = URL(raw.strip())
        except (ValueError, TypeError):
            raise self._invalid("url", "is not a valid address") from None
        if not url.is_absolute() or url.scheme not in ("http", "https") or not url.host:
            raise self._invalid("url", "must be an absolute http(s) address")
        host = url.host.lower()
        if url.scheme == "http" and host not in LOOPBACK_HOSTS:
            raise self._invalid("url", "must use https (http is allowed only for loopback hosts)")
        return url, host

    def _parse_headers(self) -> Dict[str, str]:
        raw = self._dict_setting("headers")
        headers: Dict[str, str] = {}
        for name, value in raw.items():
            value = self._resolve_setting_value(value)
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise self._invalid("headers", "values must be strings")
            value = str(value)
            self._reject_placeholder("headers", value)
            headers[name.strip()] = value
        return headers

    def _parse_mapping(self, setting: str) -> Dict[str, str]:
        raw = self._dict_setting(setting)
        mapping: Dict[str, str] = {}
        for key, path in raw.items():
            if not isinstance(path, str) or not path.strip():
                raise self._invalid(setting, "values must be non-empty field paths")
            self._reject_placeholder(setting, path)
            mapping[key] = path.strip()
        return mapping

    def _parse_body_static(self) -> Dict[str, Any]:
        resolved = self._resolve_deep(self._dict_setting("body_static"))
        self._reject_placeholder("body_static", resolved)
        return resolved

    def _parse_allowed_hosts(self) -> Set[str]:
        raw = self._opt("allowed_hosts", [])
        if isinstance(raw, str):
            raw = [part for part in raw.split(",") if part.strip()]
        if not isinstance(raw, (list, tuple)):
            raise self._invalid("allowed_hosts", "must be a list of host names")
        hosts: Set[str] = set()
        for entry in raw:
            entry = self._resolve_setting_value(entry)
            if not isinstance(entry, str) or not entry.strip():
                raise self._invalid("allowed_hosts", "entries must be non-empty strings")
            self._reject_placeholder("allowed_hosts", entry)
            host = entry.strip().lower()
            if not _HOST_NAME.fullmatch(host) and not self._is_ipv6(host):
                raise self._invalid(
                    "allowed_hosts", "entries must be bare host names (no scheme, port, or path)"
                )
            hosts.add(host)
        return hosts

    @staticmethod
    def _is_ipv6(value: str) -> bool:
        try:
            ipaddress.IPv6Address(value)
            return True
        except ValueError:
            return False

    def _warn_if_worst_case_exceeds_budget(self) -> None:
        worst = (1 + self.max_retries) * self.timeout_seconds + self.max_retries * MAX_RETRY_WAIT_SECS
        if self.async_polling:
            worst += self.polling_timeout_seconds + self.timeout_seconds
        if worst > self._item_budget:
            logger.warning(
                f"{self.id}: worst-case duration of one item ({worst} s) exceeds its time budget "
                f"({self._item_budget} s); an item that runs out of time ends as failed"
            )

    # ------------------------------------------------------------------
    # Batch processing and resource lifetime
    # ------------------------------------------------------------------

    def _current_resources(self) -> Optional[_BatchResources]:
        resources = _RESOURCES.get()
        return resources if resources is not None and resources.owner is self else None

    @asynccontextmanager
    async def _open_resources(self) -> AsyncIterator[_BatchResources]:
        """Open the HTTP session and identity credential; always close them on exit."""
        session = aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar())
        credential = DefaultAzureCredential() if self.auth_type == "managed_identity" else None
        resources = _BatchResources(owner=self, session=session, credential=credential)
        token = _RESOURCES.set(resources)
        try:
            yield resources
        finally:
            try:
                await self._close_quietly(session.close())
            finally:
                try:
                    if credential is not None:
                        await self._close_quietly(credential.close())
                finally:
                    _RESOURCES.reset(token)

    async def _close_quietly(self, closing) -> None:
        try:
            await closing
        except Exception as exc:  # closing must never hide the batch result or error
            logger.warning(f"{self.id}: closing a resource failed ({type(exc).__name__})")

    async def process_input(
        self,
        input: Union[Content, List[Content]],
        ctx: WorkflowContext[Union[Content, List[Content]], Union[Content, List[Content]]],
    ) -> Union[Content, List[Content]]:
        """Process the batch; every item finishes before resources are released."""
        items = input if isinstance(input, list) else [input]
        if not items:
            return input

        semaphore = asyncio.Semaphore(self.max_concurrent)

        async def run_item(item: Content) -> Content:
            async with semaphore:
                return await self._process_content_item_internal(item)

        async with self._open_resources():
            results = await asyncio.gather(*(run_item(item) for item in items), return_exceptions=True)

        for result in results:  # the first error is raised only after the resources are closed
            if isinstance(result, BaseException):
                raise result
        return list(results) if isinstance(input, list) else results[0]

    async def process_content_item(self, content: Content) -> Content:
        """Call the endpoint for one item and write the result record."""
        if self._current_resources() is None:  # called outside `process_input`
            async with self._open_resources():
                return await self._process_one(content)
        return await self._process_one(content)

    async def _process_one(self, content: Content) -> Content:
        start = self._monotonic()
        try:
            url = self._build_url(content)
            body = self._build_body(content)
            outcome = await self._call(url, body, start, start + self._item_budget)
        except Exception as exc:  # report the error type only: messages may hold secrets
            outcome = _Outcome("failed", None, None, f"unexpected error ({type(exc).__name__})")

        content.data[self.output_field] = {
            "status": outcome.status,
            "http_status": outcome.http_status,
            "body": outcome.body,
            "error": outcome.error,
            "elapsed_ms": max(0, int((self._monotonic() - start) * 1000)),
        }
        if outcome.status == "failed" and not self.continue_on_error:
            raise HttpRequestError(outcome.error) from None
        return content

    # ------------------------------------------------------------------
    # Request building
    # ------------------------------------------------------------------

    def _build_url(self, content: Content) -> URL:
        params: Dict[str, str] = {}
        for name, path in self._query_mapping.items():
            value = self.try_extract_nested_field_from_content(content, path)
            if value is not None:
                params[name] = self._query_value(value)
        return self._url.extend_query(params) if params else self._url

    @staticmethod
    def _query_value(value: Any) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (dict, list, tuple)):
            return json.dumps(make_safe_json(value), separators=(",", ":"), ensure_ascii=False)
        return str(value)

    def _build_body(self, content: Content) -> Optional[Dict[str, Any]]:
        if not self._body_mapping and not self._body_static:
            return None
        body: Dict[str, Any] = {}
        for key, path in self._body_mapping.items():
            value = self.try_extract_nested_field_from_content(content, path)
            if value is not None:
                body[key] = value
            elif self.include_missing_as_null:
                body[key] = None
        body.update(self._body_static)
        return make_safe_json(body)

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    async def _get_token(self, timeout: float) -> str:
        """Bearer token for the configured scope, cached for the batch and refreshed near expiry."""
        resources = self._current_resources()
        async with resources.token_lock:
            if resources.token is None or resources.token_expires_on - self._wall_clock() < TOKEN_REFRESH_MARGIN_SECS:
                try:
                    access = await asyncio.wait_for(
                        resources.credential.get_token(self.token_scope), timeout=timeout
                    )
                except Exception as exc:
                    raise _TokenError(type(exc).__name__) from None
                resources.token = access.token
                resources.token_expires_on = access.expires_on
            return resources.token

    async def _headers(self, authenticated: bool, timeout: float) -> Dict[str, str]:
        """Static headers plus, when ``authenticated``, the bearer token.

        With ``authenticated=False`` no token is requested and no ``Authorization`` header
        (static or otherwise) is sent.
        """
        headers = dict(self._static_headers)
        if authenticated:
            if self.auth_type == "managed_identity":
                headers["Authorization"] = f"Bearer {await self._get_token(timeout)}"
        else:
            headers = {k: v for k, v in headers.items() if k.lower() != "authorization"}
        return headers

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------

    async def _send_once(
        self,
        method: str,
        url: URL,
        body: Optional[Dict[str, Any]],
        authenticated: bool,
        timeout: float,
    ) -> _Response:
        """Send one request (no redirects) and read the whole answer."""
        resources = self._current_resources()
        headers = await self._headers(authenticated, timeout)
        kwargs: Dict[str, Any] = {} if body is None else {"json": body}
        async with resources.session.request(
            method,
            url,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=timeout),
            allow_redirects=False,
            **kwargs,
        ) as response:
            parsed = await self._read_body(response)
            return _Response(
                status=response.status,
                retry_after=response.headers.get("Retry-After"),
                location=response.headers.get("Location"),
                body=parsed,
            )

    @staticmethod
    async def _read_body(response: aiohttp.ClientResponse) -> Any:
        raw = await response.read()
        if not raw:
            return None
        text = await response.text(errors="replace")
        if "json" in response.headers.get("Content-Type", "").lower():
            try:
                return json.loads(text)
            except ValueError:
                return text
        return text

    def _parse_retry_after(self, value: Optional[str]) -> Optional[float]:
        """Seconds to wait from a ``Retry-After`` value, or None when it is not valid (>= 1 s)."""
        if not value or not value.strip():
            return None
        value = value.strip()
        if _DELTA_SECONDS.fullmatch(value):
            seconds = float(int(value))
        else:
            try:
                when = parsedate_to_datetime(value)
            except (TypeError, ValueError, IndexError, OverflowError):
                return None
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            seconds = when.timestamp() - self._wall_clock()
        return seconds if seconds >= MIN_WAIT_SECS else None

    def _retry_wait(self, retry_number: int, response: Optional[_Response]) -> float:
        """Wait before retry number ``retry_number`` (1-based): Retry-After, else the backoff."""
        wait = self._parse_retry_after(response.retry_after) if response is not None else None
        if wait is None:
            wait = self.retry_backoff_seconds * (self.retry_backoff_factor ** (retry_number - 1))
        return min(max(wait, MIN_WAIT_SECS), MAX_RETRY_WAIT_SECS)

    async def _send_with_retries(
        self,
        method: str,
        url: URL,
        body: Optional[Dict[str, Any]],
        authenticated: bool,
        deadline: float,
    ) -> _Response:
        """Send with retries; every request and wait is capped to the time left until ``deadline``.

        Returns the last HTTP answer (also a final 429 or 5xx). Raises `_CallFailed` for a token or
        network failure and `_DeadlineReached` when no time is left to send or retry.
        """
        host = url.host
        last_status: Optional[int] = None
        last_body: Any = None
        attempt = 0
        while True:
            attempt += 1
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                raise _DeadlineReached(last_status, last_body)

            request_started = self._monotonic()
            response: Optional[_Response] = None
            error_type = ""
            try:
                response = await self._send_once(
                    method, url, body, authenticated, min(self.timeout_seconds, remaining)
                )
            except _TokenError as exc:
                raise _CallFailed(f"token acquisition failed ({exc.type_name})", last_status, last_body) from None
            except _RETRYABLE_ERRORS as exc:
                error_type = type(exc).__name__
            except aiohttp.ClientError as exc:
                raise _CallFailed(f"request failed ({type(exc).__name__})", last_status, last_body) from None

            elapsed_ms = max(0, int((self._monotonic() - request_started) * 1000))
            if response is not None:
                last_status, last_body = response.status, response.body
                logger.info(
                    f"{self.id}: {method} {host} -> {response.status} in {elapsed_ms} ms (attempt {attempt})"
                )
                if response.status != 429 and not 500 <= response.status <= 599:
                    return response
                reason = str(response.status)
            else:
                reason = error_type

            if attempt > self.max_retries:  # 1 + max_retries attempts have been made
                if response is not None:
                    return response
                raise _CallFailed(f"network error ({error_type}) after {attempt} attempts", last_status, last_body)

            wait = min(self._retry_wait(attempt, response), deadline - self._monotonic())
            logger.warning(
                f"{self.id}: {method} {host} attempt {attempt} failed ({reason}); "
                f"retry {attempt}/{self.max_retries} in {max(wait, 0):.1f} s"
            )
            if wait > 0:
                await self._sleep(wait)

    # ------------------------------------------------------------------
    # Outcome
    # ------------------------------------------------------------------

    async def _call(
        self,
        url: URL,
        body: Optional[Dict[str, Any]],
        start: float,
        budget_deadline: float,
    ) -> _Outcome:
        """Send the item's request and turn the answer into the item outcome.

        The initial request uses the item budget as its deadline; the answer of a 202 that
        carries a status address is where asynchronous polling takes over.
        """
        try:
            response = await self._send_with_retries(self.method, url, body, True, budget_deadline)
        except _CallFailed as failure:
            return _Outcome("failed", failure.http_status, failure.body, failure.error)
        except _DeadlineReached as reached:
            return self._budget_outcome(start, reached)
        return self._outcome_from_response(response)

    def _budget_outcome(self, start: float, reached: _DeadlineReached) -> _Outcome:
        elapsed = max(0, round(self._monotonic() - start))
        return _Outcome("failed", reached.http_status, reached.body, f"time budget exceeded after {elapsed} s")

    def _outcome_from_response(self, response: _Response) -> _Outcome:
        status = response.status
        if 200 <= status < 300:
            body = response.body
            if self.response_path:
                found, extracted = self._extract_path(body, self.response_path)
                if not found:
                    return _Outcome("failed", status, body, f"response_path '{self.response_path}' not found")
                body = extracted
            return _Outcome("succeeded", status, body, None)
        if 300 <= status < 400:
            return _Outcome("failed", status, response.body, f"redirect not followed (HTTP {status})")
        return _Outcome("failed", status, response.body, f"HTTP {status}")

    @staticmethod
    def _extract_path(body: Any, path: str) -> "tuple[bool, Any]":
        current = body
        for part in path.split("."):
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return False, None
        return True, current
