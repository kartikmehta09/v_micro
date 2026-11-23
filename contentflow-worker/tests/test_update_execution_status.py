"""Tests for ContentProcessingWorker._update_execution_status.

A task that fails is delivered again by the worker queue. The retry must not keep the failure of the
earlier attempt: when the execution becomes ``running`` again, and when it completes, the record has no
``error`` and no stale completion time.

Run from ``contentflow-worker`` with the library and the worker on the path:

    PYTHONPATH=<repo>/contentflow-lib:<repo>/contentflow-worker python -m pytest tests -q

The worker module imports Azure SDK packages that are not needed here; a missing one is replaced by
an empty stand-in for the duration of the module's tests.
"""

import sys
import types

import pytest


@pytest.fixture(scope="module")
def worker_class():
    with pytest.MonkeyPatch.context() as patch:
        try:
            import azure.storage.queue  # noqa: F401
        except ImportError:
            stand_in = types.ModuleType("azure.storage.queue")
            stand_in.QueueClient = object
            stand_in.QueueMessage = object
            patch.setitem(sys.modules, "azure.storage.queue", stand_in)

        from app.worker.processing_worker import ContentProcessingWorker

        yield ContentProcessingWorker


class _Container:
    """In-memory stand-in for the executions container (read_item / upsert_item)."""

    def __init__(self, document: dict):
        self.document = dict(document)

    def read_item(self, item, partition_key):
        assert item == partition_key == self.document["id"]
        return dict(self.document)

    def upsert_item(self, body):
        self.document = dict(body)


@pytest.fixture
def update(worker_class):
    """Call _update_execution_status on a minimal worker whose Cosmos client returns one execution record."""
    container = _Container({"id": "exec-1", "status": "queued", "error": None})
    database = types.SimpleNamespace(get_container_client=lambda name: container)
    worker = types.SimpleNamespace(
        name="test-worker",
        cosmos_client=types.SimpleNamespace(get_database_client=lambda name: database),
        settings=types.SimpleNamespace(COSMOS_DB_NAME="db", COSMOS_DB_CONTAINER_VAULT_EXECUTIONS="executions"),
    )

    def call(status, error=None):
        worker_class._update_execution_status(worker, "exec-1", status, error=error)
        return container.document

    return call


def test_a_retry_that_completes_clears_the_error_of_the_failed_attempt(update):
    failed = update("failed", error="unhashable type: 'list'")
    assert failed["status"] == "failed" and failed["error"] == "unhashable type: 'list'"

    running = update("running")
    assert running["status"] == "running"
    assert running["error"] is None
    assert running["completed_at"] is None
    assert running["status_message"] == "Execution is running"

    completed = update("completed")
    assert completed["status"] == "completed"
    assert completed["error"] is None
    assert completed["completed_at"]
    assert completed["status_message"] == "Execution completed"


def test_a_failed_run_keeps_its_error(update):
    update("running")
    failed = update("failed", error="Pipeline not found")
    assert failed["status"] == "failed"
    assert failed["error"] == "Pipeline not found"
    assert failed["status_message"] == "Execution failed. View error details."
