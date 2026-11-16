"""
Cosmos DB Dedup Executor.

Makes an external side effect (for example, sending a notification) happen once
per business key, even when the same item is processed more than once: the
source delivers it again, a run is retried, or a run is dispatched again while it
is still running.

The executor records a *claim with a lease* before the side effect and a
*completion marker* after the side effect is confirmed, as one document per key
in an Azure Cosmos DB for NoSQL container.  Downstream steps run the side effect
only for items this step marked as ``claimed``.
"""

import asyncio
import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple, Union

from agent_framework import WorkflowContext

from .parallel_executor import ParallelExecutor
from ..connectors.cosmos_nosql_connector import CosmosNoSQLConnector
from ..models import Content, ExecutorLogEntry

# Guard the import so the rest of the framework stays usable without the SDK
# (the connector raises a clear error when it is created without the SDK).
try:
    from azure.cosmos import exceptions as cosmos_exceptions
except ImportError:
    cosmos_exceptions = None  # type: ignore[assignment]

logger = logging.getLogger("contentflow.executors.cosmos_db_dedup_executor")

# Record states
STATUS_IN_PROGRESS = "in_progress"
STATUS_COMPLETED = "completed"

# Result states written to ``content.data[output_field]``
RESULT_CLAIMED = "claimed"
RESULT_DUPLICATE = "duplicate"
RESULT_COMPLETED = "completed"
RESULT_ERROR = "error"

_OPERATIONS = ("claim", "complete")
_ON_DUPLICATE = ("mark", "drop")
_CREDENTIAL_TYPES = ("default_azure_credential", "key")

# Properties of a dedup record; a partition key property must not collide with them.
_RECORD_FIELDS = frozenset(
    {"key_hash", "status", "claimed_at", "lease_expires_at", "completed_at", "attempt", "ttl", "key_values"}
)
# Properties added by the service; never written back.
_SYSTEM_PROPERTIES = ("_rid", "_self", "_etag", "_attachments", "_ts")


class MissingKeyError(ValueError):
    """A configured key or partition value is missing or empty.

    The message names the field path only, never a value.
    """

    def __init__(self, field_path: str):
        super().__init__(f"Key field '{field_path}' is missing or empty")
        self.field_path = field_path


class DedupRecordError(Exception):
    """A stored dedup record has a missing or invalid field (the message never carries values)."""


class DedupStoreError(RuntimeError):
    """A store failure, reduced to the error type and status code.

    Raised in place of the original error (which is not chained) so that no record
    body, key value, or service error message reaches logs or run results.
    """


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return bool(value)


class CosmosDBDedupExecutor(ParallelExecutor):
    """
    Claim a business key before a side effect, and mark it completed afterwards.

    Typical pipeline pattern (generic example)::

        - id: dedup_claim
          type: cosmos_db_dedup
          settings:
            operation: claim
            key_fields: ["incident.id"]
            key_prefix: "incident-notification"
            cosmos_endpoint: "${COSMOS_ENDPOINT}"
            cosmos_database: "${COSMOS_DATABASE}"
            cosmos_container: "${COSMOS_DEDUP_CONTAINER}"
        - id: notify
          type: <side-effect step>              # writes data.notify_result.status
          settings:
            condition: "data.dedup.status == 'claimed'"
        - id: dedup_complete
          type: cosmos_db_dedup
          settings:
            operation: complete
            condition: "data.notify_result.status == 'sent'"
            cosmos_endpoint: "${COSMOS_ENDPOINT}"
            cosmos_database: "${COSMOS_DATABASE}"
            cosmos_container: "${COSMOS_DEDUP_CONTAINER}"

    ``claim`` writes ``{"status", "reason", "key_hash"}`` to ``content.data[output_field]``:

    - ``claimed`` (``new``, ``lease_expired_takeover``): this run owns the key; do the side effect.
    - ``duplicate`` (``in_progress``, ``completed``, ``concurrent_takeover``,
      ``conflict_unreadable``): another run owns or finished the key; skip the side effect.
    - ``error`` (``store_error``, ``missing_key``): only with ``continue_on_error``.

    ``complete`` acts only on items whose result is ``claimed`` and turns the claim into a
    permanent completion marker.  Give it a ``condition`` on the side-effect step's success
    field so it runs only after a confirmed side effect; otherwise the record stays
    ``in_progress`` until its lease expires and a later delivery can take over.

    Lease rule: ``lease_seconds`` must be longer than the time between claim and complete (the
    protected call including its timeout and polling), and ``lease_seconds`` plus the longest
    delay between the worker receiving the message and the claim must stay below the worker's
    queue visibility timeout (300 s by default).  Run workers for such pipelines with
    ``QUEUE_MAX_MESSAGES=1``.  A side effect that outlives its lease can repeat.

    Settings: see the ``cosmos_db_dedup`` entry of ``executor_catalog.yaml``.  Store writes are
    atomic creates and conditional replaces; write retries are off on purpose (a claim has no
    token, so a retried write could not recognise its own earlier write).

    Raw key values are never logged or raised, and are stored only with ``store_key_values``.

    Key matching is type-insensitive, by design: each key value is rendered to its canonical
    string form before hashing (strings as they are; other types as canonical JSON), so ``123``
    and ``"123"``, or ``true`` and ``"true"``, produce the same key.  Different key *tuples*
    never collide (values are escaped before they are joined).

    With a ``partition_key_path`` other than ``/id``, results also carry ``partition_key`` (the
    value ``complete`` uses); an ``error`` result carries it only when it is known.
    """

    def __init__(
        self,
        id: str,
        settings: Optional[Dict[str, Any]] = None,
        **kwargs,
    ):
        super().__init__(id=id, settings=settings, **kwargs)

        # ---- Operation ----
        self.operation: str = self.get_setting("operation", default="claim")
        if self.operation not in _OPERATIONS:
            raise ValueError(
                f"Invalid operation '{self.operation}'. Must be one of {list(_OPERATIONS)}."
            )

        self.on_duplicate: str = self.get_setting("on_duplicate", default="mark")
        if self.on_duplicate not in _ON_DUPLICATE:
            raise ValueError(
                f"Invalid on_duplicate '{self.on_duplicate}'. Must be one of {list(_ON_DUPLICATE)}."
            )

        # ---- Connection settings ----
        self._cosmos_endpoint = self.get_setting("cosmos_endpoint", required=True)
        self._cosmos_database = self.get_setting("cosmos_database", required=True)
        self._cosmos_container = self.get_setting("cosmos_container", required=True)

        self.credential_type: str = self.get_setting("credential_type", default="default_azure_credential")
        if self.credential_type not in _CREDENTIAL_TYPES:
            raise ValueError(
                f"Invalid credential_type '{self.credential_type}'. "
                f"Must be one of {list(_CREDENTIAL_TYPES)}."
            )
        self._cosmos_key: Optional[str] = self.get_setting("cosmos_key", default=None)
        if self.credential_type == "key" and not self._cosmos_key:
            raise ValueError("cosmos_key is required when credential_type is 'key'.")

        # ---- Key settings ----
        key_fields = self.get_setting("key_fields", default=None)
        if self.operation == "claim" and (
            not isinstance(key_fields, list)
            or not key_fields
            or not all(isinstance(f, str) and f.strip() for f in key_fields)
        ):
            raise ValueError(
                "key_fields is required for operation 'claim' and must be a non-empty list "
                "of field paths in the content data (for example [\"incident.id\"])."
            )
        self.key_fields: List[str] = [f.strip() for f in key_fields] if isinstance(key_fields, list) else []
        self.key_prefix: str = self.get_setting("key_prefix", default="") or ""
        self.output_field: str = self.get_setting("output_field", default="dedup")
        self.store_key_values: bool = _as_bool(self.get_setting("store_key_values", default=False))

        # ---- Lease and time to live ----
        self.lease_seconds = self.get_setting("lease_seconds", default=120)
        if not _is_int(self.lease_seconds) or self.lease_seconds <= 0:
            raise ValueError("lease_seconds must be a positive integer.")
        self.ttl_seconds = self.get_setting("ttl_seconds", default=0)
        if not _is_int(self.ttl_seconds) or (self.ttl_seconds != 0 and self.ttl_seconds <= self.lease_seconds):
            raise ValueError(
                "ttl_seconds must be 0 (no time to live) or an integer greater than lease_seconds."
            )

        # ---- Partition key ----
        self.partition_key_path: str = self.get_setting("partition_key_path", default="/id")
        if not isinstance(self.partition_key_path, str) or not re.fullmatch(r"/[^/]+", self.partition_key_path):
            raise ValueError(
                f"Invalid partition_key_path '{self.partition_key_path}'. "
                "Must be a single-segment path such as '/id'."
            )
        self._pk_property: str = self.partition_key_path[1:]
        self.partition_key_field: Optional[str] = self.get_setting("partition_key_field", default=None)
        if self.partition_key_path != "/id":
            if self._pk_property in _RECORD_FIELDS:
                raise ValueError(
                    f"partition_key_path '{self.partition_key_path}' collides with a field of the dedup record."
                )
            if self.operation == "claim":
                if not self.partition_key_field:
                    raise ValueError(
                        "partition_key_field is required when partition_key_path is not '/id'."
                    )
                if self.partition_key_field not in self.key_fields:
                    raise ValueError("partition_key_field must be one of key_fields.")

        # ---- Error handling (safe defaults: a store error fails the run) ----
        self.continue_on_error = _as_bool(self.get_setting("continue_on_error", default=False))
        self.fail_pipeline_on_error = _as_bool(self.get_setting("fail_pipeline_on_error", default=True))
        if not self.continue_on_error and not self.fail_pipeline_on_error:
            raise ValueError(
                "fail_pipeline_on_error: false requires continue_on_error: true. "
                "With both false, store errors would be swallowed and items would pass unclaimed."
            )

        if self.debug_mode:
            logger.debug(
                f"CosmosDBDedupExecutor '{self.id}' initialised: operation={self.operation}, "
                f"output_field={self.output_field}, lease_seconds={self.lease_seconds}"
            )

    # ------------------------------------------------------------------
    # Seams (overridden in tests)
    # ------------------------------------------------------------------

    def _utcnow(self) -> datetime:
        """Current time in UTC."""
        return datetime.now(timezone.utc)

    def _create_connector(self) -> CosmosNoSQLConnector:
        """Create a connector local to one batch call (never stored on the instance)."""
        connector_settings: Dict[str, Any] = {
            "endpoint": self._cosmos_endpoint,
            "database": self._cosmos_database,
            "container": self._cosmos_container,
            "credential_type": self.credential_type,
        }
        if self.credential_type == "key":
            connector_settings["key"] = self._cosmos_key

        return CosmosNoSQLConnector(
            name=f"cosmos_nosql_{self.id}",
            settings=connector_settings,
        )

    # ------------------------------------------------------------------
    # Batch entry point
    # ------------------------------------------------------------------

    async def process_input(
        self,
        input: Union[Content, List[Content]],
        ctx: WorkflowContext[Union[Content, List[Content]], Union[Content, List[Content]]],
    ) -> Union[Content, List[Content]]:
        """
        Run the operation for every item of the batch.

        Every item finishes before the store connection is released; then the first error
        (if any) is raised.  With ``on_duplicate: drop`` the ``claim`` step removes duplicates
        from its output (an empty list when all are dropped).
        """
        single = isinstance(input, Content)
        items: List[Content] = [input] if single else list(input)
        if not items:
            return []

        connector = self._create_connector()
        semaphore = asyncio.Semaphore(max(1, int(self.max_concurrent)))

        async def run_one(content: Content) -> Content:
            async with semaphore:
                return await self._process_one(connector, content)

        try:
            results = await asyncio.gather(*(run_one(c) for c in items), return_exceptions=True)
        finally:
            await self._close_connector(connector)

        for result in results:
            if isinstance(result, BaseException):
                raise result

        output: List[Content] = list(results)
        if self.operation == "claim" and self.on_duplicate == "drop":
            output = [c for c in output if self._result_status(c) != RESULT_DUPLICATE]

        if single:
            return output[0] if output else []
        return output

    async def process_content_item(self, content: Content) -> Content:
        """Process one item through the batch entry point (required by ``ParallelExecutor``)."""
        return await self.process_input(content, None)  # type: ignore[arg-type]

    async def _close_connector(self, connector: CosmosNoSQLConnector) -> None:
        try:
            await connector.close()
        except Exception as exc:  # never mask the batch outcome
            logger.warning(
                f"[{self.id}] releasing the store connection failed: {type(exc).__name__}"
            )

    def _result_status(self, content: Content) -> Optional[str]:
        result = content.data.get(self.output_field)
        return result.get("status") if isinstance(result, dict) else None

    # ------------------------------------------------------------------
    # One item
    # ------------------------------------------------------------------

    async def _process_one(self, connector: CosmosNoSQLConnector, content: Content) -> Content:
        """Run the operation for one item, mapping failures to results or sanitized errors."""
        start = datetime.now()
        state: Dict[str, Any] = {"key_hash": ""}

        failure: Optional[Exception] = None
        try:
            result = await asyncio.wait_for(
                self._execute(connector, content, state), timeout=self.timeout_secs
            )
        except Exception as exc:
            failure = exc

        if failure is not None:
            # Handled outside the except block: an error raised there would keep the original
            # error (and its message) reachable through __context__.
            return self._handle_failure(content, start, state, failure)

        if result is None:
            return content  # not applicable to this item: passes through unchanged

        content.data[self.output_field] = result
        self._append_log(content, start, "completed", details={"dedup_status": result["status"], "reason": result["reason"]})
        logger.info(
            f"[{self.id}] {self.operation}: status={result['status']} reason={result['reason']} "
            f"key_hash={result['key_hash'][:16]}"
        )
        if self.debug_mode:
            logger.debug(f"[{self.id}] {self.operation} took {(datetime.now() - start).total_seconds():.3f}s")
        return content

    def _handle_failure(
        self,
        content: Content,
        start: datetime,
        state: Dict[str, Any],
        exc: Exception,
    ) -> Content:
        """
        Raise a sanitized error, or (with ``continue_on_error``) mark the item ``error``.

        Must be called outside the ``except`` block that caught ``exc``, so the raised
        ``DedupStoreError`` has neither ``__cause__`` nor ``__context__``.
        """
        if isinstance(exc, MissingKeyError):
            reason, detail = "missing_key", str(exc)
        else:
            status_code = getattr(exc, "status_code", None)
            status_code = status_code if _is_int(status_code) else None
            reason, detail = "store_error", f"{type(exc).__name__} status={status_code}"

        self._append_log(content, start, "failed", errors=[detail])

        if not self.continue_on_error:
            logger.error(f"[{self.id}] {self.operation} failed: reason={reason} {detail}")
            if isinstance(exc, MissingKeyError):
                raise exc
            raise DedupStoreError(detail)

        error_result: Dict[str, Any] = {
            "status": RESULT_ERROR,
            "reason": reason,
            "key_hash": state["key_hash"],
        }
        if self.partition_key_path != "/id" and state.get("partition_key") is not None:
            error_result["partition_key"] = state["partition_key"]   # known: the key (claim) or the claim result (complete)
        content.data[self.output_field] = error_result
        logger.warning(
            f"[{self.id}] {self.operation}: status={RESULT_ERROR} reason={reason} {detail} "
            f"key_hash={state['key_hash'][:16]}"
        )
        return content

    def _append_log(
        self,
        content: Content,
        start: datetime,
        status: str,
        errors: Optional[List[str]] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        content.executor_logs.append(
            ExecutorLogEntry(
                executor_id=self.id,
                start_time=start,
                end_time=datetime.now(),
                status=status,
                details=details or {},
                errors=errors or [],
            )
        )

    async def _execute(
        self,
        connector: CosmosNoSQLConnector,
        content: Content,
        state: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Return the result for the item, or ``None`` when the operation does not apply to it."""
        if self.operation == "claim":
            return await self._claim(connector, content, state)
        return await self._complete(connector, content, state)

    # ------------------------------------------------------------------
    # Key
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_value(value: Any) -> str:
        """
        Render a key value to its canonical string form: strings as they are, other types as
        canonical JSON.

        Matching is type-insensitive by design: ``123`` and ``"123"`` (or ``true`` and ``"true"``)
        render to the same string and therefore produce the same key.
        """
        if isinstance(value, str):
            return value
        return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)

    @staticmethod
    def _escape(value: str) -> str:
        """Escape the escape character, then the separator, so key tuples never collide."""
        return value.replace("\\", "\\\\").replace("|", "\\|")

    def _build_key(self, content: Content) -> Tuple[str, Dict[str, Any]]:
        """
        Build the key string from ``key_fields`` (and ``key_prefix``) and hash it.

        Returns:
            ``(key_hash, key_values)``: the SHA-256 hex digest of the key string, and the raw
            values by field path (stored only with ``store_key_values``).

        Raises:
            MissingKeyError: a key field is missing or empty (the message names the path only).
        """
        parts: List[str] = []
        if self.key_prefix:
            parts.append(self._escape(self.key_prefix))

        key_values: Dict[str, Any] = {}
        for field_path in self.key_fields:
            value = self.try_extract_nested_field_from_content(content, field_path)
            if value is None or (isinstance(value, str) and not value.strip()):
                raise MissingKeyError(field_path)
            key_values[field_path] = value
            parts.append(self._escape(self._normalize_value(value)))

        key_string = "|".join(parts)
        return hashlib.sha256(key_string.encode("utf-8")).hexdigest(), key_values

    # ------------------------------------------------------------------
    # Record helpers
    # ------------------------------------------------------------------

    def _result(
        self,
        status: str,
        reason: str,
        key_hash: str,
        partition_key: Any = None,
    ) -> Dict[str, Any]:
        """
        The decision written to ``content.data[output_field]``.

        With a partition key path other than ``/id`` it also carries the partition value, which
        ``complete`` uses to address the record.
        """
        result: Dict[str, Any] = {"status": status, "reason": reason, "key_hash": key_hash}
        if self.partition_key_path != "/id":
            result["partition_key"] = partition_key
        return result

    def _partition_value(self, key_hash: str, key_values: Dict[str, Any]) -> Any:
        """The partition key value of a record: its id, or the value of ``partition_key_field``."""
        if self.partition_key_path == "/id":
            return key_hash
        return key_values[self.partition_key_field]

    def _new_record(
        self,
        key_hash: str,
        key_values: Dict[str, Any],
        partition_key: Any,
        now: datetime,
    ) -> Dict[str, Any]:
        """The record created by a first claim: ``in_progress``, attempt 1, with a lease."""
        body: Dict[str, Any] = {
            "id": key_hash,
            "key_hash": key_hash,
            "status": STATUS_IN_PROGRESS,
            "claimed_at": now.isoformat(),
            "lease_expires_at": (now + timedelta(seconds=self.lease_seconds)).isoformat(),
            "completed_at": None,
            "attempt": 1,
        }
        if self.partition_key_path != "/id":
            body[self._pk_property] = partition_key
        if self.ttl_seconds > 0:
            body["ttl"] = self.ttl_seconds
        if self.store_key_values:
            body["key_values"] = dict(key_values)
        return body

    def _takeover_record(
        self,
        record: Dict[str, Any],
        key_values: Dict[str, Any],
        partition_key: Any,
        now: datetime,
    ) -> Dict[str, Any]:
        """The record that replaces an expired claim: attempt + 1, new claim time and lease."""
        body = {k: v for k, v in record.items() if k not in _SYSTEM_PROPERTIES}
        previous_attempt = record.get("attempt")
        body["status"] = STATUS_IN_PROGRESS
        body["claimed_at"] = now.isoformat()
        body["lease_expires_at"] = (now + timedelta(seconds=self.lease_seconds)).isoformat()
        body["completed_at"] = None
        body["attempt"] = previous_attempt + 1 if _is_int(previous_attempt) else 2
        if self.partition_key_path != "/id":
            body[self._pk_property] = partition_key
        self._apply_ttl(body)
        # Raw key values only when enabled, whatever the replaced record held.
        if self.store_key_values:
            body["key_values"] = dict(key_values)
        else:
            body.pop("key_values", None)
        return body

    @staticmethod
    def _version_tag(record: Dict[str, Any]) -> str:
        """The version tag a takeover is conditioned on; without it a takeover would be unconditional."""
        etag = record.get("_etag")
        if not isinstance(etag, str) or not etag:
            raise DedupRecordError("record has no version tag")
        return etag

    @staticmethod
    def _parse_time(value: Any) -> datetime:
        """Parse an ISO 8601 timestamp (naive values are taken as UTC)."""
        if not isinstance(value, str):
            raise DedupRecordError("record has a missing or invalid lease_expires_at")
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            raise DedupRecordError("record has a missing or invalid lease_expires_at") from None
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)

    def _validate_record(self, record: Dict[str, Any]) -> Tuple[str, Optional[datetime]]:
        """
        Check the fields the state machine relies on.

        Returns:
            ``(status, lease_expires_at)``; the lease is ``None`` for a completed record.

        Raises:
            DedupRecordError: ``status`` is missing or unknown, or an ``in_progress`` record has
            a missing or unparsable ``lease_expires_at``.
        """
        status = record.get("status")
        if status not in (STATUS_IN_PROGRESS, STATUS_COMPLETED):
            raise DedupRecordError("record has a missing or invalid status")
        if status == STATUS_COMPLETED:
            return status, None
        return status, self._parse_time(record.get("lease_expires_at"))

    async def _read_after_conflict(
        self,
        connector: CosmosNoSQLConnector,
        key_hash: str,
        partition_key: Any,
    ) -> Optional[Dict[str, Any]]:
        """Read the record that caused a conflict; read twice before giving up (not found)."""
        for _ in range(2):
            record = await connector.point_read(key_hash, partition_key)
            if record is not None:
                return record
        return None

    # ------------------------------------------------------------------
    # Operations
    # ------------------------------------------------------------------

    async def _claim(
        self,
        connector: CosmosNoSQLConnector,
        content: Content,
        state: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Claim the item's key.

        A claim is obtained only through an atomic write: a create of a new record, or a replace
        conditioned on the version that was read.  A conflict on the create means a record exists,
        and the record decides:

        - completed, or ``in_progress`` with an active lease -> duplicate;
        - ``in_progress`` with an expired lease -> take it over (attempt + 1, new lease); if the
          conditional replace fails its precondition another run won -> duplicate;
        - the record is gone before the replace (not found) -> start over once, from the create.
        """
        key_hash, key_values = self._build_key(content)
        state["key_hash"] = key_hash
        partition_key = self._partition_value(key_hash, key_values)
        state["partition_key"] = partition_key
        now = self._utcnow()

        def result(status: str, reason: str) -> Dict[str, Any]:
            return self._result(status, reason, key_hash, partition_key)

        for pass_number in (1, 2):
            try:
                await connector.create_item(self._new_record(key_hash, key_values, partition_key, now))
                return result(RESULT_CLAIMED, "new")
            except cosmos_exceptions.CosmosResourceExistsError:
                pass  # a record exists: it decides

            record = await self._read_after_conflict(connector, key_hash, partition_key)
            if record is None:
                return result(RESULT_DUPLICATE, "conflict_unreadable")

            status, lease_expires_at = self._validate_record(record)
            if status == STATUS_COMPLETED:
                return result(RESULT_DUPLICATE, "completed")
            if lease_expires_at > now:
                return result(RESULT_DUPLICATE, "in_progress")

            # Expired lease: take over with a replace conditioned on the version that was read.
            try:
                await connector.replace_item(
                    key_hash,
                    self._takeover_record(record, key_values, partition_key, now),
                    etag=self._version_tag(record),
                )
                return result(RESULT_CLAIMED, "lease_expired_takeover")
            except cosmos_exceptions.CosmosAccessConditionFailedError:
                return result(RESULT_DUPLICATE, "concurrent_takeover")
            except cosmos_exceptions.CosmosResourceNotFoundError:
                if pass_number == 1:
                    continue  # the record was deleted before the replace: start over from the create
                return result(RESULT_DUPLICATE, "conflict_unreadable")

        raise AssertionError("unreachable: the second pass always returns")  # pragma: no cover

    async def _complete(
        self,
        connector: CosmosNoSQLConnector,
        content: Content,
        state: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """
        Turn the claim of an item into a permanent completion marker.

        Acts only on items whose result status is ``claimed`` (anything else passes through
        unchanged, with no store call).  The record is read and replaced with status
        ``completed``; a missing record is created as completed (never upserted), and a record
        that another run created in the meantime is never overwritten.
        """
        current = content.data.get(self.output_field)
        if not isinstance(current, dict) or current.get("status") != RESULT_CLAIMED:
            return None

        key_hash = current.get("key_hash")
        if not isinstance(key_hash, str) or not key_hash:
            raise MissingKeyError(f"{self.output_field}.key_hash")
        state["key_hash"] = key_hash
        if self.partition_key_path == "/id":
            partition_key: Any = key_hash
        else:
            # The claim step carried the partition value in its result.
            partition_key = current.get("partition_key")
            if partition_key is None:
                raise MissingKeyError(f"{self.output_field}.partition_key")
        state["partition_key"] = partition_key
        now = self._utcnow()

        def result(reason: str) -> Dict[str, Any]:
            return self._result(RESULT_COMPLETED, reason, key_hash, partition_key)

        record = await connector.point_read(key_hash, partition_key)
        if record is not None:
            body = {k: v for k, v in record.items() if k not in _SYSTEM_PROPERTIES}
            body["status"] = STATUS_COMPLETED
            body["completed_at"] = now.isoformat()
            if self.partition_key_path != "/id":
                body[self._pk_property] = partition_key
            self._apply_ttl(body)
            try:
                await connector.replace_item(key_hash, body)
                return result("completed")
            except cosmos_exceptions.CosmosResourceNotFoundError:
                pass  # the record vanished between the read and the replace: treat as missing

        # The record is missing: create it as completed (never upsert, so a record created by
        # another run in the meantime is not overwritten).
        body = {
            "id": key_hash,
            "key_hash": key_hash,
            "status": STATUS_COMPLETED,
            "claimed_at": None,
            "lease_expires_at": None,
            "completed_at": now.isoformat(),
            "attempt": 1,
        }
        if self.partition_key_path != "/id":
            body[self._pk_property] = partition_key
        self._apply_ttl(body)
        try:
            await connector.create_item(body)
        except cosmos_exceptions.CosmosResourceExistsError:
            # The read only feeds the warning: if it fails, the item still completes (the other
            # run's record is left as is either way).
            existing_status = "unknown"
            try:
                existing = await connector.point_read(key_hash, partition_key)
                if isinstance(existing, dict) and existing.get("status") in (STATUS_IN_PROGRESS, STATUS_COMPLETED):
                    existing_status = existing["status"]
            except Exception:
                pass
            logger.warning(
                f"[{self.id}] complete: reason=completion_conflict key_hash={key_hash[:16]} — a record "
                f"was created by another run in the meantime (status={existing_status}); left unchanged"
            )
            return result("completion_conflict")

        logger.warning(
            f"[{self.id}] complete: reason=missing_item_created key_hash={key_hash[:16]} — the claim "
            f"record was missing; a completed record was created"
        )
        return result("missing_item_created")

    def _apply_ttl(self, body: Dict[str, Any]) -> None:
        """Set ``ttl`` when configured; otherwise make sure a copied ``ttl`` is not written back."""
        if self.ttl_seconds > 0:
            body["ttl"] = self.ttl_seconds
        else:
            body.pop("ttl", None)
