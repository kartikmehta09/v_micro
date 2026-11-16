# Specification — SPEC-20261116-mariofonteles-cosmos-dedup-step: once-per-key side effects (Cosmos DB dedup step)

**Work item:** SPEC-20261116-mariofonteles-cosmos-dedup-step · **Type:** Spec-defined work
**Inputs:** repository owner request of 2026-11-16 (generic executor that makes an external side effect happen once per business key using a claim with a lease and a completion marker in an Azure Cosmos DB for NoSQL container) · **Backlog links:** none
**Context packs:** none
**Authority:** Once `Ready`, this spec is the only authoritative definition of the work item.
**Status:** Ready — approved by the repository owner's delegate (conductor) on 2026-11-16 under the autonomous-execution instruction (DEC-20261116-mariofonteles-scenario-b-autonomous) · **Supersedes:** none · **Owner:** mariofonteles · **Created:** 2026-11-16 · **Last updated:** 2026-11-16 (revision 2: pre-implementation analysis findings F02–F18 applied; pre-review clarifications P2, P4–P6 recorded in section 9)
**Constitution:** 1.0.0 (ratified, provisional)

---

## 1. Summary

Pipeline builders need an external side effect in a pipeline (for example, sending a notification once per incident) to happen once per business key, even when ContentFlow processes the same item more than once: the source delivers it again, the worker retries a run, or a run is dispatched again while it is still running. A generic dedup step records a **claim with a lease** before the side effect and a **completion marker** after the side effect is confirmed, in a document database container. Downstream steps run the side effect only for items the step marked as claimed, and the completion runs only when the side-effect step reports success. The outcome is proven when, for one key, a first run claims, a concurrent or later run is marked duplicate, a run that died after claiming is taken over once its lease expires, and a completed key is never claimed again.

## 2. Background and verified facts

Verified in the repository and the installed SDK on 2026-11-16; they explain why the step is needed and how it must behave:

- Library executors cannot see the worker's execution ID, so a run cannot be deduplicated by its execution; the business key in the content is the only stable identity.
- The processing worker receives its storage queue messages with a visibility timeout of 300 s (`contentflow-worker/app/queue_client.py` `receive_messages(visibility_timeout=300)`; `contentflow-worker/app/worker/processing_worker.py` passes `QUEUE_VISIBILITY_TIMEOUT_SECONDS`, default 300) and never extends it. It receives up to `QUEUE_MAX_MESSAGES` (default 32) messages at once and processes them one after another, so a message's visibility clock runs while earlier messages of the batch are processed. Consequences:
  - A run that lasts more than 300 s is dispatched again while it is still running (a concurrent duplicate).
  - A message that is not deleted becomes visible again about 300 s after it was received, and the run is retried. `processing_worker.py` leaves a failed task's message in the queue when the task raises outside the pipeline (`_execute_task` returns `False`, for example a status update or output save error after the pipeline already ran) or when the worker stops during the run.
  - **Refinement of the request:** when an executor raises and the pipeline reports `failed` (`PipelineExecutor.execute` catches the error and returns a failed result), `_execute_task` returns `True` and the message is deleted, so that run is recorded as failed and is **not** retried by the worker. The retry count in the message is never incremented, so redeliveries are not bounded by `MAX_TASK_RETRIES`.
- Creating a document whose ID already exists fails with a conflict (HTTP 409); replacing a document on the condition that it is unchanged since it was read (version tag match) fails with a precondition failure (HTTP 412) when it changed, and with not found (HTTP 404) when it no longer exists. These two atomic operations are the only ways a run obtains a claim. There is no claim token: a write retried after an unknown outcome cannot tell its own earlier write from another run's, so write retries must stay off.

## 3. User scenarios

### Scenario 1 — Claim before a side effect and skip duplicates (Priority: P1)

A pipeline builder places a dedup step with operation `claim` before the side-effect step, configured with the content fields that form the business key. The first run for a key is marked `claimed` and performs the side effect; any other run for the same key while the claim is active, or after it completed, is marked `duplicate`, and the side-effect step (guarded by a condition such as `data.dedup.status == 'claimed'`) does not run for it.

- **Why this priority:** it is the minimal slice that prevents duplicate side effects.
- **Independent test:** unit tests with a mocked document store simulating first, concurrent, and later runs.

### Scenario 2 — Mark completion after the side effect (Priority: P1)

The builder places a second dedup step with operation `complete` after the side-effect step. The side-effect step reports its outcome in a field (for example an HTTP step's result status), and the `complete` step has a `condition` on that field, so it runs only after a confirmed side effect. It turns the claim into a permanent completion marker, so any later redelivery is a duplicate regardless of lease timing. When the side effect failed, the record stays `in_progress` until the lease expires, so a later delivery can take over.

- **Why this priority:** without it, a redelivery after the lease expires repeats the side effect.
- **Independent test:** unit tests of the complete operation on claimed, not claimed, and missing records.

### Scenario 3 — Recover a run that died after claiming (Priority: P1)

A run claims a key and stops (worker crash, or a failure outside the pipeline) before completing. When the work is redelivered after the lease expired, the new run takes over the claim and performs the side effect; two runs racing for the takeover cannot both win.

- **Why this priority:** without it, an abandoned claim would block the side effect forever.
- **Independent test:** unit tests of lease expiry, takeover, and the conditional-replace conflict.

### Scenario 4 — Choose how duplicates, errors, and records behave (Priority: P2)

The builder chooses whether duplicates stay in the output marked (default) or are dropped, whether store errors fail the run (default) or let items pass as not claimed, whether raw key values are kept in the record (default no), how long records live, and which partition key the container uses.

- **Why this priority:** adapts the step to different pipelines and containers; the defaults are safe.
- **Independent test:** unit tests of each setting.

## 4. Acceptance scenarios

| ID | Scenario | Given | When | Then | Origin |
|---|---|---|---|---|---|
| AC-01 | First claim | No record exists for the item's key | The `claim` step processes the item | A record is created with status `in_progress`, attempt 1, a claim time, and a lease expiry of claim time + `lease_seconds`; the item's result is `{"status": "claimed", "reason": "new", "key_hash": <hash>}` | request |
| AC-02 | Duplicate while the claim is active | A record with status `in_progress` and an unexpired lease exists for the key | The `claim` step processes another item with the same key | The item's result is `duplicate` with reason `in_progress`, and the record is not changed | request |
| AC-03 | Duplicate after completion | A record with status `completed` exists for the key | The `claim` step processes an item with the same key | The item's result is `duplicate` with reason `completed`, and the record is not changed | request |
| AC-04 | Takeover of an expired claim | A record with status `in_progress` whose lease has expired exists for the key | The `claim` step processes an item with the same key | The record is replaced on the condition that it is unchanged since it was read, with attempt incremented by 1 and a new claim time and lease; the item's result is `claimed` with reason `lease_expired_takeover` | request |
| AC-05 | Concurrent takeover loses | The lease of an `in_progress` record has expired and another run changes the record between this run's read and its replace | The conditional replace fails with a precondition failure | The item's result is `duplicate` with reason `concurrent_takeover` | request |
| AC-06 | Complete a claimed item | An item whose result is `claimed` and whose record exists | The `complete` step processes it | The record's status becomes `completed` with a completion time, and the item's result becomes `completed` with reason `completed` | request |
| AC-07 | Complete skips items not claimed | Items whose result is `duplicate` or `error`, or that have no result | The `complete` step processes them | No record is read or written, and each item passes through unchanged | request |
| AC-08 | Complete with a missing record | An item whose result is `claimed` but whose record no longer exists | The `complete` step processes it | A record with status `completed` is created (create, never upsert), a warning is logged, and the item's result is `completed` with reason `missing_item_created` | request |
| AC-09 | Deterministic key hash | Two items with the same key field values and the same `key_prefix` | Both are claimed in separate runs | Both use the same key hash, equal to the SHA-256 hex digest of the key string, and the record ID is that hash; a different `key_prefix` or field value gives a different hash | request |
| AC-10 | Raw key values not stored by default | `store_key_values` is not set | A claim creates a record | The record contains no raw key field values; with `store_key_values: true` it contains them | request |
| AC-11 | Duplicates marked by default | `on_duplicate` is not set and the item is a duplicate | The `claim` step returns its output | The item is kept with its `duplicate` result, and the condition `data.dedup.status == 'claimed'` is false for it and true for a claimed item | request |
| AC-12 | Duplicates dropped | `on_duplicate: drop` and a batch with one claimed and one duplicate item | The `claim` step returns its output | Only the claimed item is in the output | request |
| AC-13 | Store error fails the run by default | The document store fails (any error other than the conflict, precondition, and not-found cases handled by the state machine) and neither `continue_on_error` nor `fail_pipeline_on_error` is set | The step processes an item | An error carrying only the error type and status code is raised out of the step (original error not chained) so the pipeline run fails, and no `claimed` result is produced | request |
| AC-14 | Store error tolerated when configured | The document store fails and `continue_on_error: true` | The step processes an item | The item passes with result status `error` and reason `store_error`, and the condition `data.dedup.status == 'claimed'` is false for it | request |
| AC-15 | Missing key value | A configured key field (or the partition key field) is missing or empty in the item | The `claim` step processes it | It follows the rule of AC-13 and AC-14 (raised by default; with `continue_on_error`, result `error` with reason `missing_key`), and no record is written | derived |
| AC-16 | Record time to live | `ttl_seconds` is set | A record is created, taken over, or completed | The record carries `ttl` equal to `ttl_seconds`; when `ttl_seconds` is 0 (default), the written record has no `ttl`, even if the record read before a takeover or completion had one | request |
| AC-17 | Configuration validated | An invalid `operation`, `on_duplicate`, or `credential_type`; a `claim` without `key_fields`; a non-positive `lease_seconds`; `ttl_seconds` neither 0 nor greater than `lease_seconds`; a `partition_key_path` other than `/id` without `partition_key_field` or with a `partition_key_field` that is not one of `key_fields`; `credential_type: key` without `cosmos_key`; or `fail_pipeline_on_error: false` together with `continue_on_error: false` | The executor is created | Creation fails with a message naming the setting | derived |
| AC-18 | Executor discoverable | ContentFlow loads the default executor catalog | The catalog is read and the executor is instantiated by its type | `cosmos_db_dedup` is listed with a settings schema covering every setting, and the connection settings accept `${ENV_VAR}` values | request |
| AC-19 | Existing behavior preserved | The existing Cosmos DB lookup executor and the connector's read and query operations | The library tests run | The existing lookup tests pass unchanged | request |
| AC-20 | Custom partition key | `partition_key_path` is `/<property>` (not `/id`) and `partition_key_field` names one of the `key_fields` | A claim runs, then a complete | The record carries that property with the content field's value, the claim result carries it as `partition_key`, and every record operation of both steps uses it as the partition key | request |
| AC-21 | Raw values never logged or raised | Sentinel values in the key fields, the partition field, and the messages of store errors, with `debug_mode: true` | Items run through the step's batch entry point for every claim and complete outcome, including errors | Neither log records nor raised errors contain any sentinel; logs show only the key hash, status, reason, error type, and status code, and never the record body or the account key | derived |
| AC-22 | Solution-agnostic repository | The completed change | The worktree is searched case-insensitively for the name list kept outside the repository | No customer-, tenant-, or engagement-specific names appear in code, catalog, tests, or documentation | request |
| AC-23 | Complete only after a confirmed side effect | A claimed item whose side-effect result field reports failure, and a `complete` step whose `condition` requires success in that field | The `complete` step handles the item | No record is read or written, the item passes unchanged, and the record stays `in_progress` until its lease expires | request (analysis F02) |
| AC-24 | Takeover target disappeared | The lease of an `in_progress` record has expired and the record is deleted before the conditional replace (not found) | The `claim` step processes the item | The create is retried once; if it succeeds, the result is `claimed` with reason `new` | request (analysis F06) |
| AC-25 | Completion never overwrites a fresh claim | An item whose result is `claimed`, whose record is missing at read time, and another run creates a new record before this step's create (conflict) | The `complete` step processes it | The new record is read but not changed, a warning is logged, and the item's result is `completed` with reason `completion_conflict` | request (analysis F06) |
| AC-26 | Conflict but record unreadable | The create fails with a conflict and two consecutive reads return not found | The `claim` step processes the item | The item's result is `duplicate` with reason `conflict_unreadable`, and no record is written | request (analysis F07) |
| AC-27 | All items settle before release | A batch where one item's store call fails while another item's call is still running, with default error settings | The step processes the batch | The step waits for every item to finish, then releases its store connection, then raises the first error | request (analysis F08) |
| AC-28 | Missing partition value on complete | `partition_key_path` is not `/id` and a claimed item's result has no `partition_key` | The `complete` step processes it | It follows the rule of AC-13 and AC-14 (raised by default; with `continue_on_error`, result `error` with reason `missing_key`), and no record is written | request (analysis F09) |
| AC-29 | Unreadable record fields | The record read after a conflict has a missing or invalid `status` or `lease_expires_at` | The `claim` step processes the item | It is handled as a store error (AC-13, AC-14 with reason `store_error`), and no record is written | request (analysis F14) |
| AC-30 | All items dropped | `on_duplicate: drop` and every item of the batch is a duplicate | The `claim` step returns its output | The step returns an empty list; the pipeline result then shows the pipeline input (existing fallback when the last output is empty) | request (analysis F13) |
| AC-31 | Managed identity by default | No `credential_type` is set | The executor connects | The connector is created with `credential_type: default_azure_credential` and no key | request (analysis F10) |

### Lease rule and known limitations

- **Lease rule:** `lease_seconds` must be (a) longer than the time between claim and complete (the protected call including its timeout and any polling), and (b) such that `lease_seconds` + the maximum delay between the worker receiving the message and the claim stays below the worker's visibility timeout (300 s by default). Then a redelivery of a run that died after claiming finds the lease expired and takes over, and a concurrent re-dispatch of a still-running run finds the claim completed. Default 120 s.
- **Worker batch size:** pipelines using this step should run with `QUEUE_MAX_MESSAGES=1`, so the receive-to-claim delay is not inflated by earlier messages of the same batch (section 2).
- **Known limitation — delivery during a dead holder's lease:** a delivery that arrives while the lease of a holder that already died is still active ends as `duplicate` (`in_progress`) and does not perform the side effect; only a delivery after the lease expires takes over.
- **Known limitation — side effect longer than the lease:** a redelivery after the lease expired takes over and repeats the side effect.

### Edge cases

- **Clock skew between workers:** lease expiry is evaluated with the processing worker's clock against a time written by another worker; skew shortens or lengthens the effective lease by the skew. Keep `lease_seconds` large compared with the expected skew (seconds) → AC-02, AC-04.
- **Long protected calls:** see the lease rule → AC-02, AC-04.
- **Side effect failed or not confirmed:** `complete` does not run (its condition is false); the record stays `in_progress` and a delivery after the lease expires takes over → AC-23, AC-04.
- **Failure between a confirmed side effect and complete:** the record stays `in_progress`; a redelivery after the lease expired takes over and repeats the side effect (at-least-once beyond the lease) → AC-04.
- **Container without time to live enabled:** the record's `ttl` is ignored by the store and records persist until removed; cleanup is out of scope → AC-16.
- **Record expired by time to live:** the key can be claimed again; `ttl_seconds` must be greater than `lease_seconds` and should exceed the longest redelivery window → AC-01, AC-17.
- **Record unreadable after a conflict** (deleted by time to live, or a read that does not yet see the write): read twice, then `duplicate` (`conflict_unreadable`); no side effect in this delivery → AC-26.
- **Takeover target deleted before the replace:** the create is retried once → AC-24.
- **Completion finds a fresh claim by another run:** the record is left as is and a warning is logged → AC-25. The read that feeds the warning is best effort: if it fails, the warning shows status `unknown` and the item still completes with reason `completion_conflict` → AC-25.
- **Same key twice in one batch:** one create wins; the other item is `duplicate` (`in_progress`) → AC-02.
- **Key values containing the separator, or non-string values:** values are escaped and normalized so different key tuples never produce the same key string → AC-09.
- **Key matching is type-insensitive (by design):** each key value is rendered to its canonical string form before hashing (strings as they are; other types as canonical JSON), so `123` and `"123"`, or `true` and `"true"`, produce the same key. Use `key_prefix` and field choice, not value types, to keep different business keys apart → AC-09.
- **Executor condition not met:** the item passes untouched, without a result → AC-07, AC-23.
- **Store failure during complete:** raised by default (the side effect already happened; the record stays `in_progress` until its lease expires) → AC-13, AC-14.

## 5. Functional requirements

| ID | Requirement (MUST statement) | Covered by | Source |
|---|---|---|---|
| FR-001 | The library MUST provide one executor, `cosmos_db_dedup`, with an `operation` setting (`claim` or `complete`), registered in the executor catalog with a complete settings schema, and MUST validate its settings at creation | AC-17, AC-18 | request |
| FR-002 | The executor MUST build the key string from the `key_fields` values (dotted paths in the content data), escaped and joined with a vertical bar, preceded by `key_prefix` when set, and use the SHA-256 hex digest of the key string as the record ID and `key_hash` | AC-09, AC-15 | request |
| FR-003 | A record MUST hold `key_hash`, `status`, `claimed_at`, `lease_expires_at`, `completed_at`, `attempt`, and `ttl` only when `ttl_seconds` > 0 (`ttl_seconds` is 0 or greater than `lease_seconds`); raw key values MUST be stored only when `store_key_values` is true | AC-01, AC-10, AC-16, AC-17 | request |
| FR-004 | `claim` MUST obtain a claim only through an atomic create of a new record or a replace conditioned on the version read; on a conflict it MUST read the record (twice when not found, then mark the item duplicate/`conflict_unreadable`) and mark the item duplicate when it is completed or its lease is active, take it over (attempt + 1, new lease) when the lease expired, mark it duplicate when the takeover fails its precondition, retry the create once when the takeover target no longer exists, and treat a record with missing or invalid `status` or `lease_expires_at` as a store error | AC-01, AC-02, AC-03, AC-04, AC-05, AC-24, AC-26, AC-29 | request |
| FR-005 | `complete` MUST act only on items whose result status is `claimed`, set the record to `completed` with a completion time, create a completed record with a warning when it is missing, never overwrite a record created by another run in the meantime (warning only), and pass every other item through unchanged | AC-06, AC-07, AC-08, AC-25 | request |
| FR-006 | The executor MUST write `{"status", "reason", "key_hash"}` (plus `partition_key` when `partition_key_path` is not `/id`) to `content.data[output_field]` (default `dedup`) and, with `on_duplicate: drop`, remove duplicates from its output (an empty list when all are dropped); `mark` (default) keeps them | AC-01, AC-11, AC-12, AC-20, AC-30 | request |
| FR-007 | Store errors and missing key or partition values MUST be raised so the run fails, unless `continue_on_error` is true, in which case the item passes with result status `error`; `fail_pipeline_on_error` MUST default to true, and `fail_pipeline_on_error: false` with `continue_on_error: false` MUST be rejected | AC-13, AC-14, AC-15, AC-17, AC-28, AC-29 | request (analysis F04) |
| FR-008 | The partition key MUST be the record ID when `partition_key_path` is `/id` (default), otherwise the value of `partition_key_field`, which MUST be one of `key_fields`, stored under the path's property and carried in the claim result for `complete` | AC-17, AC-20, AC-28 | request (analysis F09) |
| FR-009 | The reusable Cosmos DB NoSQL connector MUST offer create, conditional replace, and upsert operations without changing its existing operations and without enabling write retries; the executor MUST use managed identity by default, key authentication only when configured with a key, and reject unknown credential types | AC-01, AC-04, AC-17, AC-19, AC-31 | request (analysis F10, F17) |
| FR-010 | Logs and raised errors MUST never contain raw key or partition key values, record bodies, store error messages, or secrets; store errors are re-raised as the error type and status code only, without chaining the original error | AC-13, AC-21 | request (constitution IV; analysis F05) |
| FR-011 | The library documentation and the catalog entry MUST list the executor, the lease rule (including `QUEUE_MAX_MESSAGES=1`), and the confirmed-completion pattern with generic examples only | AC-18, AC-22, AC-23 | request (analysis F02, F03) |
| FR-012 | `complete` MUST be placed after the side-effect step with a `condition` on the side-effect step's success field, so it runs only after a confirmed side effect | AC-23 | request (analysis F02) |
| FR-013 | The executor MUST let every item of a batch finish before releasing its store connection, use a connection local to each batch call, and then raise the first error | AC-27 | request (analysis F08) |

## 6. Success criteria

| ID | Measurable outcome (technology-agnostic) | How it is measured |
|---|---|---|
| SC-001 | For one key, across a later redelivery, a concurrent dispatch within the lease, and a retry after the lease expired, at most one run is marked claimed per lease period and none after a confirmed completion | Unit tests AC-01 to AC-06, AC-23 to AC-26 |
| SC-002 | 0 raw key or partition values and 0 store error messages in records (default settings), log output, and raised errors | Unit tests AC-10, AC-21 |
| SC-003 | The first-claim path costs one record write per item; completion costs one read and one write per item | Count of store calls in unit tests AC-01, AC-06 |
| SC-004 | Existing library tests keep their results (baseline on this branch: 29 passed, 1 known upstream failure) | Full library test run |

## 7. Key entities

| Entity | Represents | Key attributes and rules | Relationships |
|---|---|---|---|
| Business key | The identity of the side effect | Ordered values of `key_fields`, optional prefix; hashed, never logged | One per content item; one record per key |
| Dedup record | The claim or completion marker for a key | ID = key hash; status `in_progress` → `completed`; claim time, lease expiry, completion time, attempt, optional time to live, optional raw values | Written by `claim` and `complete` |
| Dedup result | The step's decision for an item | `status` (`claimed`, `duplicate`, `completed`, `error`), `reason`, `key_hash`, `partition_key` when the partition is not the ID | Read by downstream conditions and by `complete` |

## 8. Assumptions, dependencies, and scope

**Assumptions** (do not change user-visible behavior):
- The operator creates the database and the container (partition key path matching `partition_key_path`) and grants the ContentFlow identity data-plane write access; the step does not create them.
- Pipelines run the side effect between a `claim` step and a `complete` step that share the connection, output field, and partition settings, and the side-effect step writes a success field that the `complete` step's condition reads.
- The `complete` step identifies the record by the `key_hash` (and `partition_key`) recorded by the `claim` step; it does not need `key_fields`.
- The worker runs pipelines using this step with `QUEUE_MAX_MESSAGES=1` (operator setting; not changed by this work item).

**Dependencies:** `azure-cosmos` is **not** declared in the library's `pyproject.toml` or `requirements.txt`; it is installed in the test environment (4.17.1) and is required at run time, as for the existing Cosmos DB lookup step. The new code guards its imports the same way as the existing connector (clear error when the SDK is missing); no dependency is added. An existing Cosmos DB for NoSQL account and container.

**Out of scope:**
- Locks spanning several keys; cleanup jobs; databases other than Cosmos DB for NoSQL.
- Changing the worker's visibility timeout, its retry counting, or the fact that runs whose pipeline reports `failed` are not retried.
- Creating the container or its role assignments in the infrastructure templates.
- Guarantees beyond the lease rule (a side effect that outlives its lease can repeat).

## 9. Clarifications

### Session 2026-11-16 — binding decisions from the request (resolved)

- Q: One executor or two? → A: one executor with `operation: claim | complete` (FR-001).
- Q: How is the key built and stored? → A: `key_fields` (dotted paths, required for `claim`) joined with `|`, optional `key_prefix`; record ID = SHA-256 hex of the key string; raw values only with `store_key_values: true` (default false); `ttl` when `ttl_seconds` is set, effective only when the container has time to live enabled (FR-002, FR-003).
- Q: Partition key? → A: `partition_key_path` default `/id` (value = record ID); otherwise the value comes from `partition_key_field` (FR-008).
- Q: Claim state machine? → A: create `in_progress` with `lease_expires_at = now + lease_seconds` → claimed/`new`; on 409 read: `completed` → duplicate/`completed`; active lease → duplicate/`in_progress`; expired → replace conditioned on the read version, attempt + 1 → claimed/`lease_expired_takeover`; 412 → duplicate/`concurrent_takeover` (FR-004).
- Q: Complete? → A: only for items whose result is `claimed`; set `completed` and `completed_at`; missing record → create it as completed and log a warning (FR-005).
- Q: Lease default and rule? → A: 120 s; longer than the claim-to-complete time (protected call including its timeout and polling); `lease_seconds` + the maximum receive-to-claim delay below the worker's visibility timeout (300 s by default); `QUEUE_MAX_MESSAGES=1` recommended (section 4, lease rule; analysis F03).
- Q: Result and duplicates? → A: `content.data[output_field]` (default `dedup`) = `{status, reason, key_hash}`; `on_duplicate: mark` (default; downstream condition `data.dedup.status == 'claimed'`) or `drop` (FR-006).
- Q: Store errors? → A: raise (the run fails) unless `continue_on_error: true`, then status `error` and the item passes; downstream conditions treat it as not claimed (FR-007).
- Q: Connector? → A: add async create, conditional replace, and upsert to the Cosmos DB NoSQL connector without changing existing methods; managed identity by default (FR-009).

### Decisions made while specifying (repository owner to confirm at review)

- The worker does not retry a run whose pipeline reports `failed` (section 2). Raising still fails the run visibly and no side effect happens in it; recovery of that item is by the source or a manual re-run. No worker change in this work item.
- Missing or empty key values follow the error rule (raise by default; reason `missing_key` with `continue_on_error`) (AC-15). Store errors use reason `store_error`.
- `complete` uses the recorded `key_hash`; `key_fields` are not required for it. A record created by `complete` for a missing item never stores raw key values.
- Key values are escaped before joining (`\` → `\\`, `|` → `\|`); non-string values are serialized as canonical JSON (AC-09).
- Additional reason `missing_item_created` for a completion that had to create the record (AC-08).

### Session 2026-11-16 — pre-implementation analysis decisions (conductor, resolved)

- F02: `complete` runs only after a confirmed side effect (condition on the side-effect step's success field) → FR-012, AC-23.
- F03: lease rule restated with the receive-to-claim delay; `QUEUE_MAX_MESSAGES=1`; known limitation for deliveries during a dead holder's lease → section 4.
- F04: `fail_pipeline_on_error` defaults to true; `false` together with `continue_on_error: false` is rejected → FR-007, AC-17.
- F05: errors re-raised sanitized (type and status code) without chaining → FR-010, AC-13, AC-21.
- F06: takeover 404 → create retried once; completion create conflict → warning only, reason `completion_conflict` → AC-24, AC-25.
- F07: conflict followed by two not-found reads → duplicate/`conflict_unreadable` → AC-26.
- F08: all items finish before the connection is released; connection local to each call; first error raised → FR-013, AC-27.
- F09: `partition_key_field` must be one of `key_fields`; partition value carried in the result → FR-008, AC-17, AC-20, AC-28.
- F10: managed identity default; unknown credential type and key without `cosmos_key` rejected → FR-009, AC-17, AC-31.
- F11: repository name search with a case-insensitive search over the worktree, run by the conductor → AC-22.
- F12: guarded SDK imports; dependency statement corrected → section 8.
- F13: all dropped → empty list; pipeline result falls back to the input → AC-30. F14: invalid record fields → `store_error` → AC-29. F15: `ttl_seconds` 0 or > `lease_seconds`; no `ttl` written when 0 → AC-16, AC-17. F16: queue client path corrected → section 2. F17: write retries stay off → section 2, FR-009.

### Session 2026-11-16 — pre-review clarifications (conductor, resolved; no behavior change to an acceptance criterion)

- P2: the read after a completion conflict only feeds the warning; if it fails the item still completes (`completion_conflict`, warning status `unknown`) → AC-25.
- P4: a sanitized error carries no original error at all: neither `__cause__` nor `__context__` (it is raised outside the handler that caught the original) → FR-010, AC-13, AC-21.
- P5: key matching is type-insensitive by design (values are rendered to their canonical string form: `123` and `"123"`, `true` and `"true"`, give the same key) → section 4 edge cases, AC-09.
- P6: an `error` result carries `partition_key` (when `partition_key_path` is not `/id`) when the value is known: always for a store error in `claim` (the key was built) and in `complete` (taken from the claim result); not for `missing_key` → FR-006, AC-14.

## 10. Spec Change Requests

None.

## 11. Review

| Round | Date | Revision | Reviewers (role and handle) | Outcome | Record |
|---|---|---|---|---|---|
| R1 | 2026-11-16 | revision 2 (working tree, uncommitted) | Repository owner's delegate (conductor), for mariofonteles (Product Owner and architect roles), under DEC-20261116-mariofonteles-scenario-b-autonomous | Approved after the pre-implementation analysis findings F02–F18 were applied; derived decisions accepted; confirmation at code review | Conductor decisions of 2026-11-16 (section 9) |
