# Plan — SPEC-20261116-mariofonteles-cosmos-dedup-step: once-per-key side effects (Cosmos DB dedup step)

**Spec:** [spec.md](spec.md) (status Ready, revision 2, 2026-11-16) · **Feature:** none
**Engineer:** mariofonteles · **Agent:** FAF-Execution-Conductor (implementation by FAF-Developer-Agent)
**Branch / worktree:** feature/cosmos-dedup · `C:\Users\mfontelesjr\Documents\projects\contentflow-wt\cosmos-dedup` (based on upstream `df1d90a`)
**Status:** Approved (2026-11-16, same instruction; pre-implementation analysis: no CRITICAL after fixes) · **Created:** 2026-11-16 · **Last updated:** 2026-11-16
**Revision:** 2 — pre-implementation analysis findings F02–F18 applied (conductor decisions of 2026-11-16)

---

## 1. Objective and scope

Add a generic `cosmos_db_dedup` executor (operations `claim` and `complete`) backed by write operations added to the existing Cosmos DB NoSQL connector, its catalog entry, unit tests, and a one-line documentation entry.

- **In scope:** FR-001 to FR-013.
- **Out of scope:** multi-key locks, cleanup jobs, other databases, worker changes (visibility timeout, `QUEUE_MAX_MESSAGES` default, retry counting, retry of pipeline-failed runs), container and role provisioning, new dependencies (spec section 8).

## 2. Constitution check

| Principle | How this work item complies | Before design | After design |
|---|---|---|---|
| I. Spec first | Every task maps to an AC, FR, or SC (tasks.md coverage table) | Pass | Pass |
| II. Reusable, solution-agnostic | Generic names and examples ("send a notification once per incident"); AC-22 name search run by the conductor | Pass | Pass |
| III. Existing extension points | Executor in `contentflow/executors/`, catalog entry with complete `settings_schema`; Cosmos access added to `contentflow/connectors/cosmos_nosql_connector.py`; settings via `get_setting` (`${ENV_VAR}`); existing connector methods and the lookup executor unchanged (AC-19) | Pass | Pass |
| IV. Identity and secure defaults | `credential_type` defaults to `default_azure_credential`; key only with `credential_type: key` and a `cosmos_key` (AC-17, AC-31); no secrets, raw values, record bodies, or store error messages in logs or raised errors (AC-21); raw key values not stored by default (AC-10). No infrastructure change | Pass | Pass |
| V. Optional components | No infrastructure is added | N/A — no deployment change | N/A |
| VI. Reliable messaging | Not an input source, so the acknowledgement rules do not apply. Consistent with the intent (no silent loss): store errors fail the run by default (AC-13); claims only through atomic writes; completion only after a confirmed side effect (AC-23) | N/A — not an input source | N/A |
| VII. Repository test standard | pytest unit tests in `contentflow-lib/tests/` with `unittest.mock` and `pytest-asyncio`, same style as `test_cosmos_db_lookup_executor.py` | Pass | Pass |

### Complexity and deviations

| Deviation (SHOULD only) | Why it is needed | Simpler alternative rejected because | Decision |
|---|---|---|---|
| None | — | — | — |

## 3. Research and decisions

| Unknown | Decision | Basis | Details |
|---|---|---|---|
| Do executor exceptions fail the run? | `BaseExecutor.handle_content` and `ParallelExecutor._process_content_item_internal` swallow exceptions unless `fail_pipeline_on_error` is true. The dedup executor defaults `fail_pipeline_on_error` to **true**, `continue_on_error` to **false**, and rejects both false (F04) | Code: `executors/base.py` L101, L364; `parallel_executor.py` | AC-13, AC-17 |
| Does the worker retry a failed run? | Only when `_execute_task` returns `False` (exception outside the pipeline) or the worker stops mid-run. `PipelineExecutor.execute` (`pipeline/_pipeline_executor.py` L320) turns executor exceptions into status `failed`; the worker then deletes the message | Code (`contentflow-worker/app/worker/processing_worker.py`, `contentflow-worker/app/queue_client.py`) | Spec section 2; no worker change |
| Lease rule (F03) | `lease_seconds` > claim-to-complete time, and `lease_seconds` + max receive-to-claim delay < visibility timeout (300 s); `QUEUE_MAX_MESSAGES=1` because the worker processes a received batch sequentially under one visibility clock | Code (`processing_worker._process_batch`, `settings.py`) | Catalog description and README |
| SDK write API (azure-cosmos 4.17.1, `azure.cosmos.aio.ContainerProxy`) | `create_item(body)` (partition key from the body), `replace_item(item, body, etag=..., match_condition=MatchConditions.IfNotModified)`, `upsert_item(body)`, `read_item(item, partition_key)`; errors `CosmosResourceExistsError` (409), `CosmosAccessConditionFailedError` (412), `CosmosResourceNotFoundError` (404), base `CosmosHttpResponseError`; `retry_write` never passed (F17) | Installed package (`site-packages/azure/cosmos/aio/_container.py`, `exceptions.py`) | `MatchConditions` from `azure.core` |
| Consistency (F07, corrected) | Claims are granted only by atomic writes (create, ETag-conditioned replace), which the service evaluates against the current version. Reads are not guaranteed to be current: with session consistency a read from another client, or with weaker levels, can return an older version or not found right after another run's write. Each stale-read outcome is resolved conservatively: older version with an expired lease → replace gets 412 → duplicate; not found after a 409 → re-read once, then duplicate/`conflict_unreadable` (no side effect in that delivery). No outcome grants a second claim | Inference from item-level atomicity and documented consistency levels | AC-05, AC-26 |
| Write retries (F17) | Off: there is no claim token, so a create retried after an unknown outcome would read its own claim as another run's active lease (duplicate, side effect skipped) | Inference | Connector passes no `retry_write`; documented in the catalog entry |
| Time to live | Item `ttl` applies only when the container has a default time to live (any value, including -1), counted from the last write; `ttl_seconds` must be 0 or > `lease_seconds` (F15) | Documented Cosmos DB behavior | AC-16, AC-17 |
| Credential default (F10) | `default_azure_credential`; `key` requires `cosmos_key`; other values rejected (the connector's own default `key` is unchanged) | Constitution IV | AC-17, AC-31 |
| Connector lifetime and concurrency (F08) | Connector created inside each `process_input` call (local variable, never stored on the instance), items run under a semaphore with `asyncio.gather(..., return_exceptions=True)`, connector closed in `finally` after all items finished, then the first error re-raised | The worker runs each task in its own event loop; `ParallelExecutor.process_input` uses `gather` without `return_exceptions`, which would close the connector under running items | AC-27 |
| SDK imports (F12) | `try: from azure.cosmos import exceptions as cosmos_exceptions` / `except ImportError: cosmos_exceptions = None` in the executor (as in `cosmos_nosql_connector.py`); the connector raises the existing clear `ImportError` at creation; no dependency added | Code | Spec section 8 |
| Category | `control_flow` (existing category) | Catalog categories | — |

## 4. Design

### 4.1 Contracts

| Contract | File | Change | Producers | Consumers | Backward compatible? |
|---|---|---|---|---|---|
| `CosmosNoSQLConnector.create_item(body) -> dict`, `replace_item(item_id, body, etag=None) -> dict` (with `etag`: `match_condition=MatchConditions.IfNotModified`), `upsert_item(body) -> dict` (kept for reuse; not used by the executor); SDK exceptions propagate; no `retry_write` | `contentflow-lib/contentflow/connectors/cosmos_nosql_connector.py` | new methods; `point_read`, `query_items`, `initialize`, `close` unchanged | connector | dedup executor | Yes |
| Catalog entry `cosmos_db_dedup` (`module_path: contentflow.executors.cosmos_db_dedup_executor`, `class_name: CosmosDBDedupExecutor`, category `control_flow`, version `1.0`) | `contentflow-lib/executor_catalog.yaml` (after `cosmos_db_lookup`) | new | library | API, web, workers | Yes |
| Result `content.data[output_field] = {"status": "claimed" \| "duplicate" \| "completed" \| "error", "reason": str, "key_hash": str, "partition_key": <value>` (only when `partition_key_path` ≠ `/id`; on `error`, only when the value is known)`}` | executor | new | `claim`/`complete` | downstream conditions, `complete` | Yes |
| Export `CosmosDBDedupExecutor` | `contentflow-lib/contentflow/executors/__init__.py` | new | library | users | Yes |

Reasons: claimed → `new`, `lease_expired_takeover`; duplicate → `in_progress`, `completed`, `concurrent_takeover`, `conflict_unreadable`; completed → `completed`, `missing_item_created`, `completion_conflict`; error → `store_error`, `missing_key`.

Documented pipeline pattern (catalog example and README line, generic):

```yaml
- id: dedup_claim
  type: cosmos_db_dedup
  settings: {operation: claim, key_fields: ["incident.id"], key_prefix: "incident-notification", ...}
- id: notify
  type: <side-effect step>            # writes data.notify_result.status
  settings: {condition: "data.dedup.status == 'claimed'"}
- id: dedup_complete
  type: cosmos_db_dedup
  settings: {operation: complete, condition: "data.notify_result.status == 'sent'", ...}
```

### 4.2 Data model — dedup record

| Field | Type | Rule |
|---|---|---|
| `id` | string | SHA-256 hex (64 chars) of the key string |
| `key_hash` | string | same as `id` |
| `<pk property>` | any | only when `partition_key_path` ≠ `/id`: value of `partition_key_field` (one of `key_fields`) |
| `status` | string | `in_progress` \| `completed` |
| `claimed_at`, `lease_expires_at` | string | ISO 8601 UTC (`datetime.now(timezone.utc).isoformat()`); `null` on a record created by `complete` |
| `completed_at` | string \| null | set by `complete` |
| `attempt` | int | 1 on create; +1 on takeover |
| `ttl` | int | only when `ttl_seconds` > 0; removed from copied records when 0 |
| `key_values` | object | `{field_path: value}` only when `store_key_values: true` |

Key string: `[key_prefix] + key_fields values`, each value normalized (strings as is; other types `json.dumps(v, sort_keys=True, separators=(",", ":"), default=str)`), escaped (`\` → `\\`, then `|` → `\|`), joined with `|`. A missing (`None`) or empty-string value raises `MissingKeyError(field_path)` (message names the path only).

State machine (per key; claim makes at most two passes):

```
claim, pass p (p = 1 or 2):
  create in_progress(attempt=1)        OK  -> claimed/new
                                       409 -> read
  read                                 404 -> read again; 404 again -> duplicate/conflict_unreadable
  record invalid (status/lease)            -> store_error
  record completed                         -> duplicate/completed
  record in_progress, lease active         -> duplicate/in_progress
  record in_progress, lease expired    replace if-match(attempt+1, new lease)
                                       OK  -> claimed/lease_expired_takeover
                                       412 -> duplicate/concurrent_takeover
                                       404 -> p == 1: restart at create (pass 2); p == 2: duplicate/conflict_unreadable
  any other store error                    -> store_error

complete (item result status == claimed, after the step condition passed):
  read                                 found -> replace (status completed, completed_at, ttl rule)  -> completed/completed
                                                replace 404 -> continue as missing
                                       404   -> warning; create completed record (no raw values)
                                                OK  -> completed/missing_item_created
                                                409 -> read (status only for the log); warning; no write -> completed/completion_conflict
  item result missing or status != claimed  -> no store call; item unchanged
  partition_key_path != /id and result has no partition_key -> missing_key
```

### 4.3 Approach

**Connector** (`cosmos_nosql_connector.py`): add the three async methods, each `await self.initialize()` then the container proxy call; `replace_item` imports `MatchConditions` from `azure.core` and passes `etag`/`match_condition` only when `etag` is given; no `retry_write`. Module docstring mentions writes.

**Executor** (`contentflow/executors/cosmos_db_dedup_executor.py`): `CosmosDBDedupExecutor(ParallelExecutor)`.

- Imports: guarded `azure.cosmos.exceptions` (F12).
- `__init__`: read and validate settings (table below): `operation`, `on_duplicate`, `credential_type` against their options; `cosmos_key` required when `credential_type == "key"`; `key_fields` non-empty list of strings for `claim`; `lease_seconds` > 0; `ttl_seconds == 0 or ttl_seconds > lease_seconds`; `partition_key_path` matches `^/[^/]+$`; when it is not `/id`, `partition_key_field` is required and must be in `key_fields` (only checked for `claim`; `complete` reads `partition_key` from the result); `self.continue_on_error = get_setting("continue_on_error", default=False)`; `self.fail_pipeline_on_error = get_setting("fail_pipeline_on_error", default=True)`; both false → `ValueError` naming both settings.
- `process_input(input, ctx)` (overrides `ParallelExecutor.process_input`): normalize to a list; `connector = self._create_connector()` (local); run `self._run_item(content, connector)` for every item under `asyncio.Semaphore(max_concurrent)` with `asyncio.wait_for(..., timeout_secs)` and `ExecutorLogEntry` entries like `ParallelExecutor`; `results = await asyncio.gather(*tasks, return_exceptions=True)`; `finally: await connector.close()`; then, if any result is an exception, raise the first one; apply `on_duplicate: drop` for `claim` (all dropped → `[]`; single input → the item or `[]`).
- `process_content_item(content)`: required by the base class; delegates to `process_input` for one item.
- `_run_item`: dispatch to `_claim` / `_complete`; map `MissingKeyError` → `missing_key`, `CosmosHttpResponseError`/`AzureError`/`DedupRecordError` (invalid record fields) → `store_error`: with `continue_on_error` set the result `error` (with `key_hash` when known, else `""`) and log a warning (error type and status code); otherwise `raise DedupStoreError(f"{type(e).__name__} status={status_code}") from None` (F05). `MissingKeyError` is raised as is (path only).
- `_claim` / `_complete`: implement 4.2 with `now = self._utcnow()` (overridable in tests); the takeover and completion bodies copy the record without system properties (`_rid`, `_self`, `_etag`, `_attachments`, `_ts`) and apply the `ttl` rule; lease parsing with `datetime.fromisoformat` (invalid → `DedupRecordError`).
- Logging: `logging.getLogger("contentflow.executors.cosmos_db_dedup_executor")`; one `info` per item: executor ID, operation, status, reason, `key_hash[:16]`; warnings for `missing_item_created` and `completion_conflict`; never key or partition values, record bodies, settings, or store error messages. `debug_mode` adds timings only.

**Settings schema** (catalog `settings_schema`, in this order):

| Setting | Type | Default | Notes |
|---|---|---|---|
| `enabled` | boolean | `true` | common |
| `condition` | string | `""` | common; on `complete`, the side-effect success condition |
| `fail_pipeline_on_error` | boolean | `true` | `false` only together with `continue_on_error: true` |
| `debug_mode` | boolean | `false` | no values logged |
| `cosmos_endpoint` | string | `""` (required) | `${ENV_VAR}` |
| `credential_type` | string | `default_azure_credential` | options `default_azure_credential`, `key` |
| `cosmos_key` | string | `""` | `password`; required with `key`; `${ENV_VAR}` |
| `cosmos_database` | string | `""` (required) | `${ENV_VAR}` |
| `cosmos_container` | string | `""` (required) | `${ENV_VAR}` |
| `operation` | string | `claim` | options `claim`, `complete` |
| `key_fields` | array (strings) | `null` | required for `claim`; dotted paths in `content.data` |
| `key_prefix` | string | `""` | namespaces different side effects sharing a container |
| `output_field` | string | `dedup` | — |
| `lease_seconds` | integer | `120` | lease rule and `QUEUE_MAX_MESSAGES=1` in the description |
| `ttl_seconds` | integer | `0` | 0 = no `ttl`; otherwise > `lease_seconds`; effective only when container TTL is enabled |
| `store_key_values` | boolean | `false` | — |
| `partition_key_path` | string | `/id` | single segment |
| `partition_key_field` | string | `""` | required when the path is not `/id`; one of `key_fields` |
| `on_duplicate` | string | `mark` | options `mark`, `drop`; drop of all items → empty output, pipeline result shows the input |
| `continue_on_error` | boolean | `false` | `true` → status `error`, item passes |
| `max_concurrent` | integer | `5` | inherited |
| `timeout_secs` | integer | `300` | inherited |

### 4.4 Files to change

| Path | Change |
|---|---|
| `contentflow-lib/contentflow/connectors/cosmos_nosql_connector.py` | add `create_item`, `replace_item`, `upsert_item` |
| `contentflow-lib/contentflow/executors/cosmos_db_dedup_executor.py` | new executor |
| `contentflow-lib/contentflow/executors/__init__.py` | export |
| `contentflow-lib/executor_catalog.yaml` | `cosmos_db_dedup` entry (description with lease rule, `QUEUE_MAX_MESSAGES=1`, confirmed-completion pattern, write retries off) |
| `contentflow-lib/tests/test_cosmos_nosql_connector_writes.py` | connector unit tests |
| `contentflow-lib/tests/test_cosmos_db_dedup_executor.py` | executor unit tests |
| `contentflow-lib/README.md` | one line under "Built-In Executors → Routing & Control" (claim → side effect → complete with a success condition) |

## 5. AC-to-test matrix

Unit tests with a mocked connector (`AsyncMock`, patched `_create_connector`) or mocked container proxy, raising the real SDK exception classes. `D` = `contentflow-lib/tests/test_cosmos_db_dedup_executor.py`, `C` = `contentflow-lib/tests/test_cosmos_nosql_connector_writes.py`. Command: section 6.

| Spec item | Test (name) | File | Status |
|---|---|---|---|
| AC-01, FR-003, FR-004, SC-003 | `test_ac01_first_claim_creates_in_progress_record` | D | Pass |
| AC-02, FR-004 | `test_ac02_active_lease_marks_duplicate_in_progress` | D | Pass |
| AC-03, FR-004 | `test_ac03_completed_record_marks_duplicate` | D | Pass |
| AC-04, FR-004 | `test_ac04_expired_lease_takeover_increments_attempt` | D | Pass |
| AC-05, FR-004 | `test_ac05_concurrent_takeover_marks_duplicate` | D | Pass |
| AC-06, FR-005, SC-003 | `test_ac06_complete_marks_record_completed` | D | Pass |
| AC-07, FR-005 | `test_ac07_complete_skips_items_not_claimed` | D | Pass |
| AC-08, FR-005 | `test_ac08_complete_creates_missing_record_with_warning` (asserts `create_item`, never `upsert_item`) | D | Pass |
| AC-09, FR-002 | `test_ac09_key_hash_is_deterministic_and_escaped` | D | Pass |
| AC-10, FR-003, SC-002 | `test_ac10_raw_key_values_stored_only_when_enabled` | D | Pass |
| AC-11, FR-006 | `test_ac11_duplicates_marked_and_condition_filters` (`evaluate_condition`) | D | Pass |
| AC-12, FR-006 | `test_ac12_drop_removes_duplicates` | D | Pass |
| AC-13, FR-007, FR-010 | `test_ac13_store_error_raises_sanitized_by_default` (through `process_input`; `__cause__` and `__context__` are None) | D | Pass |
| AC-14, FR-007 | `test_ac14_store_error_continue_marks_error` (an error result carries `partition_key` when known: `test_ac14_error_result_carries_partition_key_when_known`) | D | Pass |
| AC-15, FR-007 | `test_ac15_missing_key_value` (raise and continue variants) | D | Pass |
| AC-16, FR-003 | `test_ac16_ttl_set_only_when_configured` (create, takeover and completion drop a read `ttl` when `ttl_seconds` is 0) | D | Pass |
| AC-17, FR-001, FR-007, FR-008, FR-009 | `test_ac17_invalid_settings_rejected` (parametrized: operation, on_duplicate, credential_type unknown, key without `cosmos_key`, missing `key_fields`, lease ≤ 0, ttl ≤ lease, partition field missing or not in `key_fields`, both error flags false) | D | Pass |
| AC-18, FR-001, FR-011 | `test_ac18_catalog_entry_and_registry` (`ExecutorRegistry.load_default_catalog()`, schema keys, defaults, `${ENV_VAR}` resolution) | D | Pass |
| AC-19, FR-009, SC-004 | `test_ac19_connector_write_methods`, `test_ac19_replace_with_etag_uses_if_not_modified` (no `retry_write` passed); existing `tests/test_cosmos_db_lookup_executor.py` unchanged; full suite | C | Pass |
| AC-20, FR-008 | `test_ac20_custom_partition_key` (claim then complete; result carries `partition_key`) | D | Pass |
| AC-21, FR-010, SC-002 | `test_ac21_no_raw_values_in_logs_or_errors` (through `process_input`, `debug_mode: true`, sentinels in key and partition values and in store error messages, every outcome; checks `caplog.text` and `str()`/`repr()` of raised errors) | D | Pass |
| AC-22, FR-011 | Name search (section 6), run by the conductor | — | Pass (conductor name search, 2026-11-16: 0 hits) |
| AC-23, FR-012 | `test_ac23_complete_skipped_when_side_effect_not_confirmed` (`handle_content` with a mocked context and `condition: "data.notify_result.status == 'sent'"`, result field `failed`; asserts no store call and the item forwarded unchanged; fallback if the `@handler` wrapper blocks direct calls: `evaluate_condition` false plus spy on `process_input`) | D | Pass |
| AC-24, FR-004 | `test_ac24_takeover_not_found_retries_create_once` | D | Pass |
| AC-25, FR-005 | `test_ac25_complete_create_conflict_only_warns` (no replace/upsert after the 409; a failing read there does not fail the item: `test_ac25_failing_read_in_conflict_path_does_not_fail_the_item`) | D | Pass |
| AC-26, FR-004 | `test_ac26_conflict_then_two_not_found_reads_is_duplicate` | D | Pass |
| AC-27, FR-013 | `test_ac27_all_items_finish_before_connector_close` (item 1 fails immediately, item 2 awaits an event; asserts `close` awaited after item 2 finished and the first error raised) | D | Pass |
| AC-28, FR-008 | `test_ac28_complete_missing_partition_value` | D | Pass |
| AC-29, FR-004 | `test_ac29_invalid_record_fields_are_store_errors` (parametrized: missing status, unknown status, missing or unparsable lease) | D | Pass |
| AC-30, FR-006 | `test_ac30_drop_all_returns_empty_list` | D | Pass |
| AC-31, FR-009 | `test_ac31_default_credential_is_managed_identity` (connector settings captured) | D | Pass |
| SC-001 | AC-01 to AC-06 and AC-23 to AC-26 together | D | Pass |

## 6. Validation plan

Run from `C:\Users\mfontelesjr\Documents\projects\contentflow-wt\cosmos-dedup\contentflow-lib`; `$py = 'C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe'`.

| Level | Command | Expected |
|---|---|---|
| Targeted | `$env:PYTHONPATH='.'; & $py -m pytest tests/test_cosmos_db_dedup_executor.py tests/test_cosmos_nosql_connector_writes.py tests/test_cosmos_db_lookup_executor.py -q` | All pass |
| Library suite | `$env:PYTHONPATH='.'; & $py -m pytest tests -q` | 29 + new tests passed; 1 failed: `tests/test_csv_extractor.py::test_tsv_delimiter` (pre-existing upstream) |
| Catalog | `$env:PYTHONPATH='.'; & $py -c "from contentflow.executors.executor_registry import ExecutorRegistry as R; print('cosmos_db_dedup' in R.load_default_catalog().list_executor_ids())"` | `True` |
| Name search (AC-22) | Conductor runs `rg -i -n -e <name> ... C:\Users\mfontelesjr\Documents\projects\contentflow-wt\cosmos-dedup` with the name list kept outside the repository | No matches |
| Manual / environment | Claim/complete against a real container (TTL on and off), worker with `QUEUE_MAX_MESSAGES=1` | Deferred to an integration-test session (needs a subscription) |

## 7. Tasks

See [tasks.md](tasks.md) (two implementation runs).

## 8. Decisions pending

| # | Decision | Options | Recommendation | Decided |
|---|---|---|---|---|
| 1 | Retry of runs whose pipeline reports `failed` | A) keep worker behavior (no retry); B) separate work item | A now; B only if recovery by the source is insufficient | — (owner) |
| 2 | Integration test against a real container | A) smoke test in an isolated subscription; B) none | A, after code review | — |

## 9. Mutations requiring authorization

None. No push, no Azure resource change.

## 10. Spec Change Requests

None (analysis findings were applied before approval as spec revision 2).

## 11. Risks

| Risk | Mitigation |
|---|---|
| Errors swallowed by the base wrappers would let items pass unclaimed | `fail_pipeline_on_error` defaults to true and cannot be false with `continue_on_error: false` (AC-13, AC-17) |
| A failed run is not retried by the worker (pipeline status `failed`) | Documented (spec section 2); no side effect happens in that run; decision pending 1 |
| Receive-to-claim delay inflated by worker batches | `QUEUE_MAX_MESSAGES=1` documented; lease rule in catalog and README |
| Delivery during a dead holder's active lease is skipped | Known limitation documented; the worker's own redelivery after the lease takes over |
| Side effect longer than the lease repeats | Lease rule; default 120 s |
| Clock skew between replicas | Lease ≫ skew; documented |
| Container without TTL grows indefinitely | Documented; cleanup out of scope |
| Mock tests diverge from SDK behavior | Tests raise the real `azure.cosmos.exceptions` classes; connector test asserts `etag`/`match_condition` and no `retry_write`; integration test pending |
| `DefaultAzureCredential` created by the connector is not closed by `close()` (pre-existing) | Unchanged to keep existing behavior; follow-up |

## 12. Pre-implementation analysis and approval

- **Analysis:** independent pre-implementation analysis, 2026-11-16; findings F02–F18 applied in revision 2 of the spec, plan, and tasks; no CRITICAL after fixes.
- **Approval:** repository owner's delegate (conductor), 2026-11-16, under DEC-20261116-mariofonteles-scenario-b-autonomous; nothing blocking.

## 13. AC evidence (filled at verification)

Filled by the implementation runs: **Run A** (Phases 1–3) and **Run B** (Phases 4–6), 2026-11-16; AC-22 is run by the conductor (T014). Commands (section 6, from `contentflow-lib`): `T` = `pytest tests/test_cosmos_db_dedup_executor.py tests/test_cosmos_nosql_connector_writes.py tests/test_cosmos_db_lookup_executor.py -q`; `F` = `pytest tests -q`. `D` = `tests/test_cosmos_db_dedup_executor.py`, `C` = `tests/test_cosmos_nosql_connector_writes.py`.

| AC | Test (file) | Command | Result |
|---|---|---|---|
| AC-01 | `test_ac01_first_claim_creates_in_progress_record` (D; also SC-003: one write) | T, F | Pass |
| AC-02 | `test_ac02_active_lease_marks_duplicate_in_progress`, `test_ac03_same_key_twice_in_one_batch_second_is_duplicate` (D) | T, F | Pass |
| AC-03 | `test_ac03_completed_record_marks_duplicate` (D) | T, F | Pass |
| AC-04 | `test_ac04_expired_lease_takeover_increments_attempt` (conditional replace on the read version, attempt + 1, system properties stripped, new lease), `test_ac04_lease_expiring_exactly_now_is_taken_over`, `test_ac04_takeover_requires_a_version_tag` (D) | T, F | Pass |
| AC-05 | `test_ac05_concurrent_takeover_marks_duplicate` (D; real 412 from the fake store's version tags; winner's record kept) | T, F | Pass |
| AC-24 | `test_ac24_takeover_not_found_retries_create_once`, `test_ac24_takeover_not_found_twice_is_conflict_unreadable` (D) | T, F | Pass |
| AC-06 | `test_ac06_complete_marks_record_completed` (D; also SC-003: one read and one write; completion marker permanent) | T, F | Pass |
| AC-07 | `test_ac07_complete_skips_items_not_claimed` (D) | T, F | Pass |
| AC-08 | `test_ac08_complete_creates_missing_record_with_warning`, `test_ac08_record_deleted_between_read_and_replace_is_created` (D) | T, F | Pass |
| AC-09 | `test_ac09_key_hash_is_deterministic_and_escaped`, `test_ac09_separator_and_non_string_values_are_escaped_and_normalized` (D; also documents that key matching is type-insensitive: `123` = `"123"`, `true` = `"true"`) | T, F | Pass |
| AC-10 | `test_ac10_raw_key_values_stored_only_when_enabled`, `test_ac10_takeover_respects_store_key_values` (D) | T, F | Pass |
| AC-11 | `test_ac11_duplicates_marked_and_condition_filters` (D) | T, F | Pass |
| AC-12 | `test_ac12_drop_removes_duplicates`, `test_ac12_drop_keeps_error_results` (D) | T, F | Pass |
| AC-14 | `test_ac14_store_error_continue_marks_error` (D; 2 flag variants; `failed` executor log entry with error type and status code only), `test_ac14_store_error_on_complete_continue_marks_error`, `test_ac14_store_error_on_complete_raises_by_default`, `test_ac14_error_result_carries_partition_key_when_known` (known partition value in `error` results) | T, F | Pass |
| AC-16 | `test_ac16_ttl_set_only_when_configured` (D; create, takeover, complete, complete-creates; a read `ttl` is dropped when `ttl_seconds` is 0) | T, F | Pass |
| AC-20 | `test_ac20_custom_partition_key`, `test_ac20_partition_key_on_takeover_and_missing_record`, `test_ac20_non_string_partition_value` (D) | T, F | Pass |
| AC-21 | `test_ac21_no_raw_values_in_logs_or_errors` (D; 19 runs covering all 13 claim, complete, and error outcomes, `debug_mode: true`, sentinels in key and partition values, store error messages, and the account key; checks logs, raised errors with traceback, and executor log entries; a deliberate leak was confirmed to fail it) | T, F | Pass |
| AC-28 | `test_ac28_complete_missing_partition_value` (D; absent and null, raise and `continue_on_error`) | T, F | Pass |
| AC-30 | `test_ac30_drop_all_returns_empty_list` (D; list, single item, and `handle_content` forwarding `[]`) | T, F | Pass |
| AC-13 | `test_ac13_store_error_raises_sanitized_by_default`, `test_ac13_unexpected_store_failure_is_sanitized_too` (D; the raised error has `__cause__` and `__context__` both `None`) | T, F | Pass |
| AC-15 | `test_ac15_missing_key_value` (D; 5 variants, raise and `continue_on_error`) | T, F | Pass |
| AC-17 | `test_ac17_invalid_settings_rejected` (D; 20 variants), `test_ac17_valid_settings_create_executor`, `test_ac17_both_error_flags_false_names_both_settings`, `test_ac17_error_flag_defaults_are_safe` | T, F | Pass |
| AC-18 | `test_ac18_catalog_entry_and_registry` (D; schema keys = plan settings = settings read by the code, defaults, `${ENV_VAR}` resolved, created by type), `test_ac18_executor_exported_from_package` | T, F | Pass; catalog check prints `True` |
| AC-19 | `test_ac19_connector_write_methods`, `test_ac19_replace_with_etag_uses_if_not_modified`, `test_ac19_write_errors_propagate_unchanged` (C); existing `tests/test_cosmos_db_lookup_executor.py` (17 tests, unchanged) | T, F | Pass |
| AC-22 | Conductor name search over the worktree with the external list, 2026-11-16: 0 hits (T014) | — | Pass |
| AC-23 | `test_ac23_complete_skipped_when_side_effect_not_confirmed` (D; through `handle_content`, with a positive control) | T, F | Pass |
| AC-25 | `test_ac25_complete_create_conflict_only_warns`, `test_ac25_failing_read_in_conflict_path_does_not_fail_the_item` (D) | T, F | Pass |
| AC-26 | `test_ac26_conflict_then_two_not_found_reads_is_duplicate`, `test_ac26_second_read_finds_the_record` (D) | T, F | Pass |
| AC-27 | `test_ac27_all_items_finish_before_connector_close` (D) | T, F | Pass |
| AC-29 | `test_ac29_invalid_record_fields_are_store_errors` (D; 5 variants, raise and `continue_on_error`) | T, F | Pass |
| AC-31 | `test_ac31_default_credential_is_managed_identity`, `test_ac31_key_credential_only_when_configured` (D) | T, F | Pass |

**Run A results (2026-11-16, 14:13Z):** `T` = 76 passed; `F` = 88 passed, 1 failed (the known upstream failure; baseline on this branch was 29 passed, 1 failed).

**Fix run after the pre-review (2026-11-16, 14:41Z):** `T` = 98 passed, 0 failed (78 in D, 3 in C, 17 existing lookup tests unchanged); `F` = 110 passed, 1 failed (the same known upstream failure); catalog check prints `True`. AC-22 is recorded above (conductor name search: 0 hits). Section 5 statuses now match this table.

**Final results, Run B (2026-11-16, 14:24Z, T015):** `T` = 96 passed, 0 failed (76 in D, 3 in C, 17 existing lookup tests unchanged); `F` = 108 passed, 1 failed (`tests/test_csv_extractor.py::test_tsv_delimiter`, the known upstream failure; baseline was 29 passed, 1 failed, so 79 new tests); catalog check prints `True`. SC-001: AC-01 to AC-06 and AC-23 to AC-26 pass together. SC-002: AC-10 and AC-21 pass. SC-003: AC-01 (one record write) and AC-06 (one read and one write). SC-004: the existing library tests keep their results. AC-22 (name search) is run by the conductor.
