"""Unit tests for CosmosDBDedupExecutor (claim and complete with a lease)."""

import asyncio
import copy
import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from azure.cosmos import exceptions as cosmos_exceptions

from contentflow.executors import cosmos_db_dedup_executor as dedup_module
from contentflow.executors.cosmos_db_dedup_executor import (
    CosmosDBDedupExecutor,
    DedupStoreError,
    MissingKeyError,
)
from contentflow.executors.executor_config import ExecutorInstanceConfig
from contentflow.executors.executor_registry import ExecutorRegistry
from contentflow.models import Content, ContentIdentifier


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
LEASE = 120


def _make_content(data: dict, canonical_id: str = "test-item") -> Content:
    return Content(
        id=ContentIdentifier(canonical_id=canonical_id, unique_id=canonical_id),
        data=data,
    )


def _base_settings(**overrides) -> dict:
    """Return minimal valid settings for a claim step, merged with overrides."""
    settings = {
        "cosmos_endpoint": "https://fake-account.documents.azure.com:443/",
        "cosmos_database": "testdb",
        "cosmos_container": "dedup",
        "operation": "claim",
        "key_fields": ["incident.id"],
        "key_prefix": "incident-notification",
        "lease_seconds": LEASE,
    }
    settings.update(overrides)
    return settings


def _incident(incident_id="INC-1", **extra) -> Content:
    return _make_content({"incident": {"id": incident_id}, **extra})


def _key_string(*values, prefix="incident-notification") -> str:
    return "|".join(([prefix] if prefix else []) + [str(v) for v in values])


def _key_hash(*values, prefix="incident-notification") -> str:
    return hashlib.sha256(_key_string(*values, prefix=prefix).encode("utf-8")).hexdigest()


class FakeStore:
    """In-memory stand-in for the connector (and the container behind it).

    It raises the real SDK exception classes, keeps an etag per item, and records every
    call so tests can assert exactly which store operations a step performed.
    """

    def __init__(self):
        self.items: dict = {}
        self.calls: list = []
        self.closed = False
        self.hidden_reads = 0
        self._errors: dict = {}
        self._hooks: dict = {}
        self._etag = 0

    # --- test controls -------------------------------------------------
    def queue_error(self, op: str, *errors):
        """Raise the given errors (in order) on the next calls of ``op``; None means proceed."""
        self._errors.setdefault(op, []).extend(errors)

    def before(self, op: str, fn):
        """Run ``fn(store)`` once, just before the next call of ``op`` (simulates another run)."""
        self._hooks.setdefault(op, []).append(fn)

    def seed(self, item_id: str, **fields) -> dict:
        body = {"id": item_id, "key_hash": item_id, **fields}
        self._etag += 1
        body["_etag"] = f'"etag-{self._etag}"'
        body["_rid"] = "rid"
        body["_ts"] = 1
        self.items[item_id] = body
        return body

    def ops(self, op: str) -> list:
        return [c for c in self.calls if c[0] == op]

    def _maybe_fail(self, op: str):
        hooks = self._hooks.get(op)
        if hooks:
            hooks.pop(0)(self)
        queue = self._errors.get(op)
        if queue:
            err = queue.pop(0)
            if err is not None:
                raise err

    # --- connector API -------------------------------------------------
    async def point_read(self, item_id, partition_key):
        self.calls.append(("point_read", item_id, partition_key))
        self._maybe_fail("point_read")
        if self.hidden_reads > 0:
            self.hidden_reads -= 1
            return None
        item = self.items.get(item_id)
        return None if item is None else copy.deepcopy(item)

    async def create_item(self, body):
        self.calls.append(("create_item", copy.deepcopy(body)))
        self._maybe_fail("create_item")
        if body["id"] in self.items:
            raise cosmos_exceptions.CosmosResourceExistsError(status_code=409, message="exists")
        stored = self.seed(body["id"], **{k: v for k, v in body.items() if k != "id"})
        return copy.deepcopy(stored)

    async def replace_item(self, item_id, body, etag=None):
        self.calls.append(("replace_item", item_id, copy.deepcopy(body), etag))
        self._maybe_fail("replace_item")
        current = self.items.get(item_id)
        if current is None:
            raise cosmos_exceptions.CosmosResourceNotFoundError(status_code=404, message="nf")
        if etag is not None and etag != current["_etag"]:
            raise cosmos_exceptions.CosmosAccessConditionFailedError(status_code=412, message="pc")
        stored = self.seed(item_id, **{k: v for k, v in body.items() if k != "id"})
        return copy.deepcopy(stored)

    async def upsert_item(self, body):
        self.calls.append(("upsert_item", copy.deepcopy(body)))
        raise AssertionError("the dedup executor must never upsert")

    async def close(self):
        self.calls.append(("close",))
        self.closed = True


def _executor(store: FakeStore, now: datetime = NOW, **overrides) -> CosmosDBDedupExecutor:
    """Create an executor wired to ``store`` with a fixed clock."""
    executor = CosmosDBDedupExecutor(id="dedup_test", settings=_base_settings(**overrides))
    executor._create_connector = lambda: store
    executor._utcnow = lambda: now
    return executor


async def _run(executor: CosmosDBDedupExecutor, content):
    """Run items through the step's batch entry point (the context is not used)."""
    return await executor.process_input(content, None)


def _result(content: Content, field: str = "dedup") -> dict:
    return content.data[field]


# ---------------------------------------------------------------------------
# Settings validation (AC-17)
# ---------------------------------------------------------------------------

def test_ac17_valid_settings_create_executor():
    claim = CosmosDBDedupExecutor(id="t", settings=_base_settings())
    assert claim.operation == "claim"
    # complete does not need key_fields: it uses the key hash recorded by the claim step
    complete = CosmosDBDedupExecutor(
        id="t", settings=_base_settings(operation="complete", key_fields=None)
    )
    assert complete.operation == "complete"


@pytest.mark.parametrize(
    "overrides, setting",
    [
        ({"operation": "bogus"}, "operation"),
        ({"on_duplicate": "bogus"}, "on_duplicate"),
        ({"credential_type": "bogus"}, "credential_type"),
        ({"credential_type": "key"}, "cosmos_key"),
        ({"key_fields": None}, "key_fields"),
        ({"key_fields": []}, "key_fields"),
        ({"lease_seconds": 0}, "lease_seconds"),
        ({"lease_seconds": -5}, "lease_seconds"),
        ({"ttl_seconds": 60}, "ttl_seconds"),          # not greater than lease_seconds (120)
        ({"ttl_seconds": 120}, "ttl_seconds"),         # equal to lease_seconds
        ({"ttl_seconds": -1}, "ttl_seconds"),
        ({"partition_key_path": "/pk"}, "partition_key_field"),
        ({"partition_key_path": "/pk", "partition_key_field": "other.field"}, "partition_key_field"),
        ({"partition_key_path": "pk"}, "partition_key_path"),
        ({"partition_key_path": "/a/b", "partition_key_field": "incident.id"}, "partition_key_path"),
        ({"partition_key_path": "/status", "partition_key_field": "incident.id"}, "partition_key_path"),
        ({"fail_pipeline_on_error": False, "continue_on_error": False}, "fail_pipeline_on_error"),
        ({"cosmos_endpoint": None}, "cosmos_endpoint"),
        ({"cosmos_database": None}, "cosmos_database"),
        ({"cosmos_container": None}, "cosmos_container"),
    ],
)
def test_ac17_invalid_settings_rejected(overrides, setting):
    with pytest.raises(ValueError, match=setting):
        CosmosDBDedupExecutor(id="t", settings=_base_settings(**overrides))


def test_ac17_both_error_flags_false_names_both_settings():
    with pytest.raises(ValueError) as excinfo:
        CosmosDBDedupExecutor(
            id="t", settings=_base_settings(fail_pipeline_on_error=False, continue_on_error=False)
        )
    assert "fail_pipeline_on_error" in str(excinfo.value)
    assert "continue_on_error" in str(excinfo.value)


def test_ac17_error_flag_defaults_are_safe():
    executor = CosmosDBDedupExecutor(id="t", settings=_base_settings())
    assert executor.fail_pipeline_on_error is True
    assert executor.continue_on_error is False
    # fail_pipeline_on_error false is accepted together with continue_on_error true
    tolerant = CosmosDBDedupExecutor(
        id="t", settings=_base_settings(fail_pipeline_on_error=False, continue_on_error=True)
    )
    assert tolerant.continue_on_error is True and tolerant.fail_pipeline_on_error is False


# ---------------------------------------------------------------------------
# Catalog and registry (AC-18)
# ---------------------------------------------------------------------------

EXPECTED_SETTINGS = {
    "enabled", "condition", "fail_pipeline_on_error", "debug_mode",
    "cosmos_endpoint", "credential_type", "cosmos_key", "cosmos_database", "cosmos_container",
    "operation", "key_fields", "key_prefix", "output_field", "lease_seconds", "ttl_seconds",
    "store_key_values", "partition_key_path", "partition_key_field", "on_duplicate",
    "continue_on_error", "max_concurrent", "timeout_secs",
}


def test_ac18_catalog_entry_and_registry(monkeypatch):
    registry = ExecutorRegistry.load_default_catalog()
    assert "cosmos_db_dedup" in registry.list_executor_ids()

    config = registry.get_executor_config("cosmos_db_dedup")
    assert config.module_path == "contentflow.executors.cosmos_db_dedup_executor"
    assert config.class_name == "CosmosDBDedupExecutor"
    assert config.category == "control_flow"

    # The schema covers every setting of the plan, and every setting the executor reads.
    assert set(config.settings_schema) == EXPECTED_SETTINGS
    source = Path(dedup_module.__file__).read_text(encoding="utf-8")
    read_by_code = set(re.findall(r'get_setting\(\s*"(\w+)"', source))
    assert read_by_code <= set(config.settings_schema)

    schema = config.settings_schema
    assert schema["operation"].default == "claim" and schema["operation"].options == ["claim", "complete"]
    assert schema["credential_type"].default == "default_azure_credential"
    assert schema["on_duplicate"].options == ["mark", "drop"]
    assert schema["lease_seconds"].default == 120
    assert schema["ttl_seconds"].default == 0
    assert schema["output_field"].default == "dedup"
    assert schema["partition_key_path"].default == "/id"
    assert schema["store_key_values"].default is False
    assert schema["fail_pipeline_on_error"].default is True
    assert schema["continue_on_error"].default is False
    assert schema["cosmos_key"].ui_component == "password"
    for key in ("cosmos_endpoint", "cosmos_database", "cosmos_container"):
        assert schema[key].required is True
    # Operators need the lease rule and the worker batch size in the description.
    assert "lease_seconds" in config.description and "QUEUE_MAX_MESSAGES=1" in config.description

    # The executor is created by type, with ${ENV_VAR} connection values resolved.
    monkeypatch.setenv("TEST_DEDUP_ENDPOINT", "https://resolved.documents.azure.com:443/")
    monkeypatch.setenv("TEST_DEDUP_DATABASE", "resolved-db")
    executor = registry.create_executor_instance(
        "cosmos_db_dedup",
        ExecutorInstanceConfig(
            id="dedup_claim",
            type="cosmos_db_dedup",
            settings={
                "cosmos_endpoint": "${TEST_DEDUP_ENDPOINT}",
                "cosmos_database": "${TEST_DEDUP_DATABASE}",
                "cosmos_container": "dedup",
                "key_fields": ["incident.id"],
            },
        ),
    )
    assert isinstance(executor, CosmosDBDedupExecutor)
    assert executor._cosmos_endpoint == "https://resolved.documents.azure.com:443/"
    assert executor._cosmos_database == "resolved-db"
    assert executor.credential_type == "default_azure_credential"


def test_ac18_executor_exported_from_package():
    from contentflow.executors import CosmosDBDedupExecutor as exported

    assert exported is CosmosDBDedupExecutor


# ---------------------------------------------------------------------------
# Batch entry point settles every item before releasing the connection (AC-27)
# ---------------------------------------------------------------------------

async def test_ac27_all_items_finish_before_connector_close():
    events: list = []
    release = asyncio.Event()

    connector = MagicMock()

    async def close():
        events.append("close")

    connector.close = close

    executor = CosmosDBDedupExecutor(id="t", settings=_base_settings())
    executor._create_connector = lambda: connector

    async def fake_claim(conn, content, state):
        if content.id.canonical_id == "item-1":
            raise cosmos_exceptions.CosmosHttpResponseError(status_code=500, message="boom")
        await release.wait()
        events.append("item-2-done")
        return {"status": "claimed", "reason": "new", "key_hash": "h2"}

    executor._claim = fake_claim

    task = asyncio.ensure_future(
        _run(executor, [_make_content({}, "item-1"), _make_content({}, "item-2")])
    )
    await asyncio.sleep(0.05)
    # item 1 failed immediately, yet the step is still waiting for item 2 and holds the connection
    assert not task.done()
    assert events == []

    release.set()
    with pytest.raises(DedupStoreError) as excinfo:
        await task

    assert events == ["item-2-done", "close"]
    assert "CosmosHttpResponseError" in str(excinfo.value) and "500" in str(excinfo.value)


# ---------------------------------------------------------------------------
# Credentials (AC-31)
# ---------------------------------------------------------------------------

def test_ac31_default_credential_is_managed_identity():
    executor = CosmosDBDedupExecutor(id="t", settings=_base_settings())
    with patch.object(dedup_module, "CosmosNoSQLConnector") as connector_cls:
        executor._create_connector()

    settings = connector_cls.call_args.kwargs["settings"]
    assert settings["credential_type"] == "default_azure_credential"
    assert "key" not in settings
    assert settings["endpoint"] == "https://fake-account.documents.azure.com:443/"
    assert settings["database"] == "testdb" and settings["container"] == "dedup"


def test_ac31_key_credential_only_when_configured():
    executor = CosmosDBDedupExecutor(
        id="t", settings=_base_settings(credential_type="key", cosmos_key="fake-key==")
    )
    with patch.object(dedup_module, "CosmosNoSQLConnector") as connector_cls:
        executor._create_connector()

    settings = connector_cls.call_args.kwargs["settings"]
    assert settings["credential_type"] == "key" and settings["key"] == "fake-key=="


# ---------------------------------------------------------------------------
# Scenario 1 - claim before a side effect and skip duplicates
# ---------------------------------------------------------------------------

def _seed_in_progress(store: FakeStore, key_hash: str, lease_offset_seconds: int, attempt: int = 1) -> dict:
    return store.seed(
        key_hash,
        status="in_progress",
        claimed_at=(NOW - timedelta(seconds=10)).isoformat(),
        lease_expires_at=(NOW + timedelta(seconds=lease_offset_seconds)).isoformat(),
        completed_at=None,
        attempt=attempt,
    )


def _seed_completed(store: FakeStore, key_hash: str) -> dict:
    return store.seed(
        key_hash,
        status="completed",
        claimed_at=(NOW - timedelta(hours=1)).isoformat(),
        lease_expires_at=(NOW - timedelta(minutes=58)).isoformat(),
        completed_at=(NOW - timedelta(minutes=59)).isoformat(),
        attempt=1,
    )


def _store_ops(store: FakeStore) -> list:
    """Store calls other than closing the connection."""
    return [c for c in store.calls if c[0] != "close"]


async def test_ac01_first_claim_creates_in_progress_record():
    store = FakeStore()
    executor = _executor(store)
    content = _incident("INC-1")

    out = await _run(executor, content)

    key_hash = _key_hash("INC-1")
    assert out is content
    assert _result(out) == {"status": "claimed", "reason": "new", "key_hash": key_hash}

    # SC-003: the first-claim path costs exactly one record write and nothing else.
    ops = _store_ops(store)
    assert [op[0] for op in ops] == ["create_item"]
    body = ops[0][1]
    assert body["id"] == key_hash and body["key_hash"] == key_hash
    assert body["status"] == "in_progress"
    assert body["attempt"] == 1
    assert body["claimed_at"] == NOW.isoformat()
    assert body["lease_expires_at"] == (NOW + timedelta(seconds=LEASE)).isoformat()
    assert body["completed_at"] is None
    assert "ttl" not in body
    assert store.closed is True


async def test_ac02_active_lease_marks_duplicate_in_progress():
    store = FakeStore()
    key_hash = _key_hash("INC-1")
    seeded = _seed_in_progress(store, key_hash, lease_offset_seconds=60)
    executor = _executor(store)

    out = await _run(executor, _incident("INC-1"))

    assert _result(out) == {"status": "duplicate", "reason": "in_progress", "key_hash": key_hash}
    assert store.items[key_hash] == seeded  # record not changed
    assert [op[0] for op in _store_ops(store)] == ["create_item", "point_read"]


async def test_ac03_completed_record_marks_duplicate():
    store = FakeStore()
    key_hash = _key_hash("INC-1")
    seeded = _seed_completed(store, key_hash)
    executor = _executor(store)

    out = await _run(executor, _incident("INC-1"))

    assert _result(out) == {"status": "duplicate", "reason": "completed", "key_hash": key_hash}
    assert store.items[key_hash] == seeded
    assert [op[0] for op in _store_ops(store)] == ["create_item", "point_read"]


async def test_ac03_same_key_twice_in_one_batch_second_is_duplicate():
    store = FakeStore()
    executor = _executor(store, max_concurrent=1)

    first, second = await _run(executor, [_incident("INC-1"), _incident("INC-1")])

    assert _result(first)["status"] == "claimed"
    assert _result(second) == {"status": "duplicate", "reason": "in_progress", "key_hash": _key_hash("INC-1")}


async def test_ac09_key_hash_is_deterministic_and_escaped():
    expected = _key_hash("INC-1")

    # Same field values and prefix, claimed in separate runs (fresh stores): same hash and record id.
    hashes = []
    for _ in range(2):
        store = FakeStore()
        out = await _run(_executor(store), _incident("INC-1"))
        hashes.append(_result(out)["key_hash"])
        assert list(store.items) == [expected]
    assert hashes == [expected, expected]
    assert expected == hashlib.sha256(b"incident-notification|INC-1").hexdigest()

    # A different prefix or field value gives a different hash.
    other_prefix = await _run(_executor(FakeStore(), key_prefix="other"), _incident("INC-1"))
    other_value = await _run(_executor(FakeStore()), _incident("INC-2"))
    assert _result(other_prefix)["key_hash"] == _key_hash("INC-1", prefix="other")
    assert _result(other_value)["key_hash"] == _key_hash("INC-2")
    assert len({expected, _result(other_prefix)["key_hash"], _result(other_value)["key_hash"]}) == 3

    # No prefix: the key string starts with the first value.
    no_prefix = await _run(_executor(FakeStore(), key_prefix=""), _incident("INC-1"))
    assert _result(no_prefix)["key_hash"] == hashlib.sha256(b"INC-1").hexdigest()


def test_ac09_separator_and_non_string_values_are_escaped_and_normalized():
    executor = CosmosDBDedupExecutor(id="t", settings=_base_settings(key_fields=["a", "b"], key_prefix=""))

    def digest(a, b):
        return executor._build_key(_make_content({"a": a, "b": b}))[0]

    def sha(text):
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    # Different key tuples never produce the same key string.
    assert digest("a|b", "c") == sha("a\\|b|c")
    assert digest("a", "b|c") == sha("a|b\\|c")
    assert digest("a|b", "c") != digest("a", "b|c")
    assert digest("a\\", "|b") == sha("a\\\\|\\|b")
    assert digest("a\\", "|b") != digest("a", "\\|b")

    # Non-string values are serialized as canonical JSON.
    assert digest(123, True) == sha("123|true")
    assert digest({"z": 1, "a": [1, 2]}, "x") == sha('{"a":[1,2],"z":1}|x')
    assert digest(123, "x") == digest("123", "x")


async def test_ac10_raw_key_values_stored_only_when_enabled():
    sentinel = "INC-RAW-SENTINEL-7731"

    default_store = FakeStore()
    await _run(_executor(default_store), _incident(sentinel))
    default_body = _store_ops(default_store)[0][1]
    assert "key_values" not in default_body
    assert sentinel not in json.dumps(default_body)

    enabled_store = FakeStore()
    await _run(_executor(enabled_store, store_key_values=True), _incident(sentinel))
    enabled_body = _store_ops(enabled_store)[0][1]
    assert enabled_body["key_values"] == {"incident.id": sentinel}


async def test_ac11_duplicates_marked_and_condition_filters():
    store = FakeStore()
    _seed_completed(store, _key_hash("INC-1"))
    executor = _executor(store, max_concurrent=1)
    duplicate, claimed = _incident("INC-1"), _incident("INC-2")

    out = await _run(executor, [duplicate, claimed])

    # Default on_duplicate is "mark": both items stay in the output, in order.
    assert out == [duplicate, claimed]
    assert _result(duplicate)["status"] == "duplicate"
    assert _result(claimed)["status"] == "claimed"

    condition = "data.dedup.status == 'claimed'"
    assert executor.evaluate_condition(duplicate, condition) is False
    assert executor.evaluate_condition(claimed, condition) is True


async def test_ac13_store_error_raises_sanitized_by_default():
    store = FakeStore()
    store.queue_error(
        "create_item",
        cosmos_exceptions.CosmosHttpResponseError(status_code=503, message="SENTINEL-service-message"),
    )
    executor = _executor(store)
    content = _incident("INC-SENTINEL-KEY")

    with pytest.raises(DedupStoreError) as excinfo:
        await _run(executor, content)

    error = excinfo.value
    assert str(error) == "CosmosHttpResponseError status=503"
    assert error.__cause__ is None and error.__suppress_context__ is True
    assert "SENTINEL" not in str(error) + repr(error)
    assert "dedup" not in content.data          # no claimed result produced
    assert store.closed is True and store.items == {}


async def test_ac13_unexpected_store_failure_is_sanitized_too():
    store = FakeStore()
    store.queue_error("create_item", RuntimeError("SENTINEL-unexpected-detail"))

    with pytest.raises(DedupStoreError) as excinfo:
        await _run(_executor(store), _incident("INC-1"))

    assert str(excinfo.value) == "RuntimeError status=None"


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"incident": {}},
        {"incident": {"id": None}},
        {"incident": {"id": ""}},
        {"incident": {"id": "   "}},
    ],
)
async def test_ac15_missing_key_value(data):
    # Default: raised, and nothing is written.
    store = FakeStore()
    with pytest.raises(MissingKeyError) as excinfo:
        await _run(_executor(store), _make_content(dict(data)))
    assert "incident.id" in str(excinfo.value)
    assert _store_ops(store) == []

    # continue_on_error: the item passes with an error result and nothing is written.
    store = FakeStore()
    content = _make_content(dict(data))
    out = await _run(_executor(store, continue_on_error=True), content)
    assert _result(out) == {"status": "error", "reason": "missing_key", "key_hash": ""}
    assert _store_ops(store) == []
    assert _executor(FakeStore()).evaluate_condition(out, "data.dedup.status == 'claimed'") is False


async def test_ac26_conflict_then_two_not_found_reads_is_duplicate():
    store = FakeStore()
    # The create reports a conflict although no record is visible (deleted by time to live, or not yet visible).
    store.queue_error(
        "create_item",
        cosmos_exceptions.CosmosResourceExistsError(status_code=409, message="exists"),
    )
    executor = _executor(store)

    out = await _run(executor, _incident("INC-1"))

    assert _result(out) == {
        "status": "duplicate",
        "reason": "conflict_unreadable",
        "key_hash": _key_hash("INC-1"),
    }
    ops = [op[0] for op in _store_ops(store)]
    assert ops == ["create_item", "point_read", "point_read"]
    assert store.items == {}  # no record written


async def test_ac26_second_read_finds_the_record():
    store = FakeStore()
    key_hash = _key_hash("INC-1")
    _seed_completed(store, key_hash)
    store.hidden_reads = 1   # the first read does not see the record yet
    executor = _executor(store)

    out = await _run(executor, _incident("INC-1"))

    assert _result(out) == {"status": "duplicate", "reason": "completed", "key_hash": key_hash}
    assert [op[0] for op in _store_ops(store)] == ["create_item", "point_read", "point_read"]


@pytest.mark.parametrize(
    "fields",
    [
        {"lease_expires_at": "2026-01-15T12:01:00+00:00"},                          # missing status
        {"status": "unknown", "lease_expires_at": "2026-01-15T12:01:00+00:00"},    # unknown status
        {"status": "in_progress"},                                                  # missing lease
        {"status": "in_progress", "lease_expires_at": "not-a-date"},               # unparsable lease
        {"status": "in_progress", "lease_expires_at": 12345},                      # lease of the wrong type
    ],
)
async def test_ac29_invalid_record_fields_are_store_errors(fields):
    key_hash = _key_hash("INC-1")

    # Default: handled as a store error, so it is raised sanitized; nothing is written.
    store = FakeStore()
    seeded = store.seed(key_hash, **fields)
    with pytest.raises(DedupStoreError) as excinfo:
        await _run(_executor(store), _incident("INC-1"))
    assert str(excinfo.value) == "DedupRecordError status=None"
    assert store.items[key_hash] == seeded
    assert [op[0] for op in _store_ops(store)] == ["create_item", "point_read"]

    # continue_on_error: the item passes with reason store_error.
    store = FakeStore()
    seeded = store.seed(key_hash, **fields)
    out = await _run(_executor(store, continue_on_error=True), _incident("INC-1"))
    assert _result(out) == {"status": "error", "reason": "store_error", "key_hash": key_hash}
    assert store.items[key_hash] == seeded


# ---------------------------------------------------------------------------
# Scenario 2 - complete after a confirmed side effect
# ---------------------------------------------------------------------------

SYSTEM_PROPERTIES = ("_rid", "_self", "_etag", "_attachments", "_ts")


def _claimed_item(incident_id: str = "INC-1", **extra) -> Content:
    """An item as the claim step leaves it: result status ``claimed``."""
    data = {
        "incident": {"id": incident_id},
        "dedup": {"status": "claimed", "reason": "new", "key_hash": _key_hash(incident_id)},
    }
    data.update(extra)
    return _make_content(data)


def _complete_executor(store: FakeStore, now: datetime = NOW, **overrides) -> CosmosDBDedupExecutor:
    # complete identifies the record by the key hash recorded by the claim step: no key_fields needed
    return _executor(store, now=now, operation="complete", key_fields=None, **overrides)


def _warnings(caplog) -> list:
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


async def test_ac06_complete_marks_record_completed():
    store = FakeStore()
    item = _incident("INC-1")
    await _run(_executor(store), item)
    assert _result(item)["status"] == "claimed"
    store.calls.clear()

    later = NOW + timedelta(seconds=30)
    out = await _run(_complete_executor(store, now=later), item)

    key_hash = _key_hash("INC-1")
    assert _result(out) == {"status": "completed", "reason": "completed", "key_hash": key_hash}

    record = store.items[key_hash]
    assert record["status"] == "completed"
    assert record["completed_at"] == later.isoformat()
    assert record["claimed_at"] == NOW.isoformat() and record["attempt"] == 1
    assert record["key_hash"] == key_hash and record["id"] == key_hash

    # SC-003: completion costs one read and one write; the written body has no system properties.
    ops = _store_ops(store)
    assert [op[0] for op in ops] == ["point_read", "replace_item"]
    assert ops[0][1:] == (key_hash, key_hash)
    assert ops[1][1] == key_hash
    assert not any(prop in ops[1][2] for prop in SYSTEM_PROPERTIES)

    # The completion marker is permanent: a claim long after the lease expired is still a duplicate.
    much_later = NOW + timedelta(days=1)
    again = await _run(_executor(store, now=much_later), _incident("INC-1"))
    assert _result(again) == {"status": "duplicate", "reason": "completed", "key_hash": key_hash}


async def test_ac07_complete_skips_items_not_claimed():
    store = FakeStore()
    key_hash = _key_hash("INC-1")
    store.seed(
        key_hash,
        status="in_progress",
        claimed_at=NOW.isoformat(),
        lease_expires_at=(NOW + timedelta(seconds=LEASE)).isoformat(),
        completed_at=None,
        attempt=1,
    )
    skipped = [
        _make_content({"dedup": {"status": "duplicate", "reason": "in_progress", "key_hash": key_hash}}),
        _make_content({"dedup": {"status": "error", "reason": "store_error", "key_hash": key_hash}}),
        _make_content({"dedup": {"status": "completed", "reason": "completed", "key_hash": key_hash}}),
        _make_content({"other": 1}),                       # no result
        _make_content({"dedup": "not-a-result"}),          # not a result
    ]
    snapshots = [item.model_dump() for item in skipped]
    claimed = _claimed_item("INC-1")

    out = await _run(_complete_executor(store), skipped + [claimed])

    # Items that are not claimed pass through unchanged and cause no store call.
    assert out[:-1] == skipped and out[-1] is claimed
    assert [item.model_dump() for item in skipped] == snapshots
    assert [op[0] for op in _store_ops(store)] == ["point_read", "replace_item"]   # only the claimed item
    assert _result(claimed)["reason"] == "completed"

    # A batch with nothing to complete touches no record at all.
    store.calls.clear()
    await _run(_complete_executor(store), [_make_content({"x": 1})])
    assert _store_ops(store) == []


async def test_ac08_complete_creates_missing_record_with_warning(caplog):
    store = FakeStore()
    key_hash = _key_hash("INC-SENTINEL-1")
    item = _claimed_item("INC-SENTINEL-1")

    with caplog.at_level(logging.WARNING, logger="contentflow.executors.cosmos_db_dedup_executor"):
        out = await _run(_complete_executor(store), item)

    assert _result(out) == {"status": "completed", "reason": "missing_item_created", "key_hash": key_hash}
    ops = _store_ops(store)
    assert [op[0] for op in ops] == ["point_read", "create_item"]   # create, never upsert or replace
    assert ops[1][1] == {
        "id": key_hash,
        "key_hash": key_hash,
        "status": "completed",
        "claimed_at": None,
        "lease_expires_at": None,
        "completed_at": NOW.isoformat(),
        "attempt": 1,
    }
    assert any("missing_item_created" in message for message in _warnings(caplog))
    assert "INC-SENTINEL-1" not in caplog.text


async def test_ac08_record_deleted_between_read_and_replace_is_created():
    store = FakeStore()
    key_hash = _key_hash("INC-1")
    store.seed(
        key_hash,
        status="in_progress",
        claimed_at=NOW.isoformat(),
        lease_expires_at=(NOW + timedelta(seconds=LEASE)).isoformat(),
        completed_at=None,
        attempt=1,
    )
    store.before("replace_item", lambda s: s.items.pop(key_hash))   # the record vanishes (for example, time to live)

    out = await _run(_complete_executor(store), _claimed_item("INC-1"))

    assert _result(out)["reason"] == "missing_item_created"
    assert [op[0] for op in _store_ops(store)] == ["point_read", "replace_item", "create_item"]
    assert store.items[key_hash]["status"] == "completed"


async def test_ac23_complete_skipped_when_side_effect_not_confirmed():
    store = FakeStore()
    key_hash = _key_hash("INC-1")
    seeded = store.seed(
        key_hash,
        status="in_progress",
        claimed_at=NOW.isoformat(),
        lease_expires_at=(NOW + timedelta(seconds=LEASE)).isoformat(),
        completed_at=None,
        attempt=1,
    )
    executor = _complete_executor(store, condition="data.notify_result.status == 'sent'")

    # The side-effect step reported a failure: complete does not run, the item is forwarded unchanged.
    failed = _claimed_item("INC-1", notify_result={"status": "failed"})
    snapshot = failed.model_dump()
    ctx = AsyncMock()
    await executor.handle_content(failed, ctx)

    ctx.send_message.assert_awaited_once_with(failed)
    assert failed.model_dump() == snapshot
    assert store.calls == []                      # no connection, no read, no write
    assert store.items[key_hash] == seeded        # the record stays in_progress until its lease expires

    # Control: the same step completes the record once the side effect is confirmed.
    sent = _claimed_item("INC-1", notify_result={"status": "sent"})
    ctx = AsyncMock()
    await executor.handle_content(sent, ctx)

    assert _result(sent)["status"] == "completed"
    assert store.items[key_hash]["status"] == "completed"
    assert [op[0] for op in _store_ops(store)] == ["point_read", "replace_item"]


async def test_ac25_complete_create_conflict_only_warns(caplog):
    store = FakeStore()
    key_hash = _key_hash("INC-1")

    def another_run_claims(s: FakeStore):
        s.seed(
            key_hash,
            status="in_progress",
            claimed_at=NOW.isoformat(),
            lease_expires_at=(NOW + timedelta(seconds=LEASE)).isoformat(),
            completed_at=None,
            attempt=2,
        )

    # The record is missing at read time; another run creates a fresh claim before our create.
    store.before("create_item", another_run_claims)
    item = _claimed_item("INC-1")

    with caplog.at_level(logging.WARNING, logger="contentflow.executors.cosmos_db_dedup_executor"):
        out = await _run(_complete_executor(store), item)

    assert _result(out) == {"status": "completed", "reason": "completion_conflict", "key_hash": key_hash}
    assert [op[0] for op in _store_ops(store)] == ["point_read", "create_item", "point_read"]
    assert store.items[key_hash]["status"] == "in_progress" and store.items[key_hash]["attempt"] == 2
    assert any("completion_conflict" in message for message in _warnings(caplog))
