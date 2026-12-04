# Spec: Processing worker task reliability

| Field | Value |
|---|---|
| Work item | SPEC-20261202-mariofonteles-worker-task-reliability |
| Type | Fix (processing worker; upstream behavior) |
| Status | Draft (review not started); proposed 2026-12-02 when `cosmos_db_dedup` was taken out of the upstream contribution (DEC-20261202-mariofonteles-dedup-out-of-contribution). Update 2026-12-04: the duplicate-run part (renew the message before and while a task runs; skip a completed execution) is delivered with the Service Bus PR on the public fork (DEC-20261204-mariofonteles-feature-prs); the retry count remains |
| Branch | `fix/worker-task-reliability` from the upstream base `df1d90a`, so that it can be offered upstream on its own; merged into `main` |
| Owner | mariofonteles |

## 1. Problem

The processing worker (`contentflow-worker/app/worker/processing_worker.py`) can run one task twice, and can retry a failing task forever. Every pipeline is exposed; pipelines with side effects (a message sent, a Logic App called) feel it most.

1. **The visibility timeout is never extended.** `_process_batch` receives up to `QUEUE_MAX_MESSAGES` tasks (32 by default) with a 300-second visibility timeout (`QUEUE_VISIBILITY_TIMEOUT_SECONDS`) and runs them one after another. A task still running, or still waiting in the batch, when the timeout passes becomes visible and is received again, by this or another worker. `QueueClient.update_message_visibility` exists but is not used.
2. **A completed execution can run again.** `_execute_task` sets the execution to `running` and runs the pipeline without checking whether the execution already completed, so a task received again after it succeeded (point 1, or a lost delete) runs a second time.
3. **Failing tasks retry without limit.** `retry_count` is compared with `max_retries` but never incremented. A task whose run raises is not deleted, becomes visible after the timeout, and runs again indefinitely. The queue message's dequeue count is available and unused.

The retried-run error field (the execution record keeps the failed attempt's error) is a separate fix on `fix/retry-error-field`.

## 2. Acceptance criteria

| ID | Given | When | Then |
|---|---|---|---|
| AC-01 | A task whose run lasts longer than the visibility timeout | It runs | Its queue message stays invisible until the run ends (visibility extended while it runs); no other receive returns it |
| AC-02 | Several tasks received in one poll | The first ones take longer than the visibility timeout in total | No waiting task becomes visible again before it starts (for example its visibility is extended, or it is released for another worker instead of waiting) |
| AC-03 | A task whose execution record is already `completed` | It is received again | It is deleted without running the pipeline; the record is unchanged |
| AC-04 | A task whose run raises an exception | It has been received `MAX_TASK_RETRIES` times | It is marked `failed` with a "max retries" error and deleted; before that it is retried |
| AC-05 | Tasks that complete or fail normally | They run | Behavior is unchanged: deleted after the run, status as today |

## 3. Out of scope

- Business-key deduplication across messages: SPEC-20261202-mariofonteles-pipeline-idempotency.
- Retrying runs that end `failed` (today they are treated as done): a product decision for upstream, not a reliability defect.
- The source worker and its input executors.

## 4. Open questions

- Extend visibility from a background task during the run, or receive one task at a time (`QUEUE_MAX_MESSAGES=1` as default)? The first keeps throughput; the second is simpler.
- Count retries from the message's dequeue count (no write) or by re-sending the task with `retry_count + 1`?
