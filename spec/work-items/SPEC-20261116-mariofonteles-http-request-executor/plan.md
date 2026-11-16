# Plan — SPEC-20261116-mariofonteles-http-request-executor: HTTP request executor

**Spec:** [spec.md](spec.md) (status Ready — R2, 2026-11-16) · **Feature:** none
**Engineer:** mariofonteles · **Agent:** FAF-Execution-Conductor (implementation by FAF-Developer-Agent)
**Branch / worktree:** feature/http-request · `contentflow-wt\http-request` (based on upstream `df1d90a`)
**Status:** Approved (2026-11-16, same instruction; pre-implementation analysis: no CRITICAL; findings resolved)
**Created:** 2026-11-16 · **Last updated:** 2026-11-16
**Constitution:** 1.0.0 (read from the integration repository; this branch does not contain `spec/constitution.md`)

---

## 1. Objective and scope

Add a generic `http_request` executor to `contentflow-lib`: per-item HTTP call with Microsoft Entra authentication, request body and query built from `content.data`, the 202-and-poll pattern restricted to allowed hosts (signed status URLs polled without authorization), retries, a per-item time budget, a per-item result record, and safe logging. Register it in the catalog, export it, test it, and add one line to the library's executor overview.

- **In scope:** FR-001 to FR-018.
- **Out of scope:** spec section 7 (content-templated addresses, other auth flows, multipart, streaming, operation-status headers, redirects, sample pipeline, live Azure tests).

## 2. Constitution check

| Principle | How this work item complies | Before design | After design |
|---|---|---|---|
| I. Spec first | Every task maps to an AC, FR, or SC (section 5, `tasks.md`) | Pass | Pass |
| II. Reusable, solution-agnostic | Generic names (`http_request`, `http_response`); use cases described generically; synthetic hosts and values in tests (`example.test`, `test-token-value`); AC-26 search by the conductor | Pass | Pass |
| III. Existing extension points | New executor in `contentflow/executors/`, catalog entry with complete `settings_schema`, `${ENV_VAR}` through `BaseExecutor._resolve_setting_value`; no base-class change. No connector — interpretation recorded below (D-07) | Pass (interpretation) | Pass (interpretation) |
| IV. Identity and secure defaults | `managed_identity` default (async `DefaultAzureCredential`), `https` required except loopback, host allow-list, no redirects, no tokens, header values, bodies, addresses, or path/query in logs, results, or exception text | Pass | Pass |
| V. Optional components | N/A — no infrastructure; the executor is opt-in by being added to a pipeline | N/A | N/A |
| VI. Reliable messaging | N/A — not an input source; no acknowledgement semantics | N/A | N/A |
| VII. Repository test standard | pytest unit tests in `contentflow-lib/tests/test_http_request_executor.py` with mocks and `pytest-asyncio` (`asyncio_mode = "auto"`); the local endpoint uses `aiohttp.test_utils.TestServer`, part of the existing `aiohttp` dependency (no new framework or package) | Pass | Pass |

### Complexity and deviations

| Deviation or interpretation | Why it is needed | Simpler alternative rejected because | Decision |
|---|---|---|---|
| Principle III "reusable service access lives in `contentflow/connectors/`" read as "access to a specific service"; the generic HTTP transport stays private to the executor (D-07) | Connectors in this repository each wrap one Azure service; this executor has the only HTTP-with-Entra consumer | A connector now would add a class and lifecycle with a single caller | D-07, accepted by the conductor 2026-11-16 (analysis L1). Token, send, and retry code are self-contained private methods (`_get_token`, `_send_once`, `_send_with_retries`) so they can move to `contentflow/connectors/http_connector.py` when a second consumer appears |

## 3. Research and decisions

| ID | Unknown | Decision | Basis |
|---|---|---|---|
| D-01 | Per-item base | `HttpRequestExecutor(ParallelExecutor)`; implements `process_content_item`; overrides `process_input` to own per-batch resources and to wait for every item (D-06) | Brief; `parallel_executor.py` |
| D-02 | Condition handling | Inherited from `BaseExecutor.handle_content` (items not meeting the condition are passed through before `process_input`) | `base.py` lines 297–330 |
| D-03 | `${ENV_VAR}` | Whole-value only, like the base class: `get_setting` resolves top-level strings; the executor applies `self._resolve_setting_value` to each string value of `headers`, to `body_static` string values at any depth, and to `allowed_hosts` entries. After resolution, any configured string value that still contains `${` (whole or embedded) is a configuration error naming the setting (M9). The rule is documented in the docstring and catalog descriptions | `base.py` `_resolve_setting_value`; analysis M9 |
| D-04 | Dict/list settings from the UI | Catalog declares `type: object` (`ui_component: json`) and `type: array`; the executor accepts a dict or a JSON string for object settings, and a list or comma-separated string for `allowed_hosts` | `executor_config.py` coerces `type: string` values with `str()` |
| D-05 | Time limits | `ParallelExecutor` cancels an item after `timeout_secs` without a result record. The executor enforces its own budget (M2): `budget = max(1, timeout_secs - 5)` seconds from the item start; every request timeout and wait is capped to the budget left; when it runs out the item ends `failed` with `time budget exceeded after <n> s`. Default `timeout_secs` is 720 (conductor decision 2026-11-16, so the default worst case of about 630 s fits the 715 s budget and the default configuration logs no warning). Init warning when the worst case exceeds the budget: `worst = (1 + max_retries) * timeout_seconds + max_retries * 60` for the initial request, plus `polling_timeout_seconds + timeout_seconds` when `async_polling` is true | `parallel_executor.py`; analysis M2 |
| D-06 | Resource lifetime and batch completion | Session and credential are created per `process_input` call and held in a `contextvars.ContextVar` set with a token and reset in `finally` (L4). `process_input` runs every item through `_process_content_item_internal` under its own `asyncio.Semaphore(max_concurrent)` with `asyncio.gather(..., return_exceptions=True)`, so all items finish before the session and credential are closed; then it raises the first exception, if any (M3). A direct `process_content_item` call outside `process_input` opens and closes its own resources | Integration repository plan SPEC-20261110 §4.3 rev. 2; analysis M3, L4 |
| D-07 | Connector or not | See the deviations table | Constitution III; analysis L1 |
| D-08 | Credential and token | `azure.identity.aio.DefaultAzureCredential()` (brief), imported at module level so tests patch `contentflow.executors.http_request_executor.DefaultAzureCredential`; honors `AZURE_CLIENT_ID`. Token cached per batch and refreshed when `expires_on - self._wall_clock() < 300` (L3) | Brief; azure-identity; analysis L3 |
| D-09 | Logic Apps auth schemes | A Request trigger rejects calls that combine SAS and OAuth. Initial request: with `managed_identity` the address must not contain `sp`/`sv`/`sig` (documented, no code check; an initial URL with `sig` keeps the configured authentication). Poll requests (FR-017): a Location whose query has a `sig` parameter name (case-insensitive) is polled without the token and without any `Authorization` header; decided per poll request | Microsoft Learn, "Secure access and data for workflows in Azure Logic Apps"; conductor decision 2026-11-16 |
| D-10 | 202 semantics | Applies to the initial answer only (M5): an initial 202 without Location (or with polling disabled) ends as succeeded. During polling: continue while 202; a 202 with a Location replaces the current one; a 202 without a Location keeps polling the current one | Microsoft Learn, "Asynchronous Request-Reply pattern"; analysis M5 |
| D-11 | Retry policy | Retryable: `aiohttp.ClientConnectionError`, `aiohttp.ClientPayloadError`, `asyncio.TimeoutError` (L6), 429, 5xx; other `aiohttp.ClientError`s are not retried. Retry n (1-based) waits `retry_backoff_seconds * retry_backoff_factor**(n-1)`; a valid `Retry-After` replaces it. Every wait is at least 1 s and at most 60 s, then capped to the deadline left (polling deadline while polling — H1 — and the item budget always); when no time is left, retrying stops and the last outcome stands | Brief; analysis H1, M6, L6 |
| D-12 | `Retry-After` parsing | Delta-seconds (integer) or HTTP date (`email.utils.parsedate_to_datetime`, converted with `self._wall_clock`). Unparsable, zero, negative, or past values are ignored (M6): the backoff (retries) or `poll_interval_seconds` (polling) applies | RFC 9110 §10.2.3; analysis M6 |
| D-13 | Testability of time | Waits go through `self._sleep` (default `asyncio.sleep`), deadlines through `self._monotonic` (default `time.monotonic`), HTTP dates and token expiry through `self._wall_clock` (default `time.time`) (M7, L3). Tests replace all three; no global patch of `asyncio` | Analysis M7 |
| D-14 | Location handling | `yarl.URL(location, encoded=True)` (L2) keeps the received encoding (signatures are not re-encoded); relative references resolved with `current_url.join(...)`; any `ValueError`/`TypeError` while parsing → `failed`, `invalid Location`, no request (M4). Scheme check (`https`, or `http` on loopback) and host check (case-insensitive, without port) before any request | Analysis L2, M4 |
| D-15 | `yarl` | Not a new dependency: it is a required dependency of `aiohttp` (L7) | aiohttp packaging |
| D-16 | Error hygiene | All result errors are fixed templates (section 4.3); `process_content_item` has a final `except Exception` that records `unexpected error (<ExceptionType>)`; `HttpRequestError(message)` is raised `from None` so chained aiohttp exceptions (whose text holds the URL) are not attached; no exception text ever includes a URL, header, token, or body (M4) | Analysis M4 |
| D-17 | Error-behavior combination | `continue_on_error: false` with `fail_pipeline_on_error: false` is rejected at creation: the base class would swallow the raised error and the item would carry no executor result (rule for all new executors) | Conductor decision 2026-11-16 |
| D-18 | Category and documentation | Category `transform`, like `cosmos_db_lookup`. One documentation line: `http_request` in the **Processing** row of the "Executor Types" table of `contentflow-lib/README.md`. No sample (`cosmos_db_lookup` and `csv_extractor` shipped without one) | Catalog; repository history (`ee787c4`, `918e1d7`) |

## 4. Design

### 4.1 Contracts

| Contract | File | Change | Consumers | Backward compatible? |
|---|---|---|---|---|
| Catalog entry `http_request` (category `transform`, `module_path: contentflow.executors.http_request_executor`, `class_name: HttpRequestExecutor`) | `contentflow-lib/executor_catalog.yaml` | new | API, web, workers | Yes |
| Result record in `content.data[output_field]` | executor | new | downstream executors, conditions | Yes |
| Export `HttpRequestExecutor` | `contentflow-lib/contentflow/executors/__init__.py` | new | library users | Yes |

Result record: `{"status": "succeeded" | "failed", "http_status": int | None, "body": Any, "error": str | None, "elapsed_ms": int}`. No other content field is written.

### 4.2 Settings schema (catalog and `__init__`)

| Setting | Type (catalog) | Default | Rules |
|---|---|---|---|
| `enabled`, `condition`, `fail_pipeline_on_error`, `debug_mode` | boolean / string / boolean / boolean | `true` / `""` / `false` / `false` | Common settings, inherited; see `continue_on_error` |
| `url` | string | `""` (required) | Whole-value `${ENV_VAR}`; absolute; `https`, or `http` only for `localhost`, `127.0.0.1`, `::1` |
| `method` | string (`select`) | `POST` | Upper-cased; one of POST, GET, PUT, PATCH, DELETE |
| `headers` | object (`json`) | `{}` | Values whole-value `${ENV_VAR}`; catalog description: secret header values MUST be given as `${ENV_VAR}` (L9); `Authorization` not allowed with `managed_identity`; never logged |
| `auth_type` | string (`select`) | `managed_identity` | `none` or `managed_identity` |
| `token_scope` | string | `""` | Required for `managed_identity`; must end with `/.default` |
| `body_mapping` | object (`json`) | `{}` | Body key → dotted path in `content.data` (`try_extract_nested_field_from_content`) |
| `body_static` | object (`json`) | `{}` | Merged into the body; string values whole-value `${ENV_VAR}` at any depth; keys must not overlap `body_mapping` |
| `include_missing_as_null` | boolean | `false` | Applies to `body_mapping` only |
| `query_mapping` | object (`json`) | `{}` | Parameter → dotted path; scalars as strings (`true`/`false` for booleans), lists/dicts JSON-encoded; missing omitted |
| `timeout_seconds` | integer | `30` | min 1; per request, capped to the budget left |
| `async_polling` | boolean | `true` | |
| `poll_interval_seconds` | integer | `5` | min 1 |
| `polling_timeout_seconds` | integer | `300` | min 1 |
| `allowed_hosts` | array (`items: {type: string}`) | `[]` | Bare host names only (an entry with `://`, `/`, or `:port` is a configuration error, L8); case-insensitive; the address host is always allowed |
| `max_retries` | integer | `3` | min 0, max 10 |
| `retry_backoff_seconds` | number | `1` | min 1 (every wait is at least 1 s, M6) |
| `retry_backoff_factor` | number | `2` | min 1 |
| `output_field` | string | `http_response` | |
| `response_path` | string | `""` | Dotted path into a JSON response; applied to succeeded responses only |
| `continue_on_error` | boolean | `true` | `false` requires `fail_pipeline_on_error: true` (D-17) |
| `max_concurrent` | integer | `5` | Inherited |
| `timeout_secs` | integer | `720` | Inherited per-item limit (default raised from 600, conductor decision 2026-11-16); the item budget is `timeout_secs - 5` (D-05) |

`ui_metadata`: icon `globe`, short and long descriptions (generic: "call an Azure Logic App or an Azure REST API"); descriptions also state the whole-value `${ENV_VAR}` rule, the Logic Apps SAS-vs-token note, and the idempotency note.

### 4.3 Behavior (`contentflow-lib/contentflow/executors/http_request_executor.py`)

- `HttpRequestError(Exception)` — raised (`from None`) when `continue_on_error` is false; message equals the result `error`.
- `__init__`: read and validate all settings (AC-22, D-03, D-17, L8); raise `ValueError` naming the setting, never the value. Parse `url` with `yarl.URL`; store `self._url_host` (lower-case) and `self._allowed_hosts = {url_host} ∪ allowed_hosts`; compute the item budget and log the worst-case warning (D-05). Set `self._sleep`, `self._monotonic`, `self._wall_clock`.
- `process_input(input, ctx)`: open the session (`aiohttp.ClientSession()`) and, for `managed_identity`, the credential; `token = _resources.set(...)`; run items per D-06 (all finish); `finally`: close the session, `await credential.close()`, `_resources.reset(token)`; then raise the first item exception, if any (AC-23).
- `process_content_item(content)`: `start = self._monotonic()`; `budget_deadline = start + budget`; build query (`url.update_query(...)`, keeping existing parameters) and body; run `_call(...)` inside `try`/`except Exception` (catch-all → `unexpected error (<Type>)`, D-16); build the result; on failure with `continue_on_error` false, write the result and `raise HttpRequestError(error) from None`.
- `_get_token()`: cached token per batch; refresh per D-08; any credential exception → outcome `token acquisition failed (<Type>)`, not retried.
- `_send_once(method, url, body, authenticated)`: `session.request(method, url, json=body or omitted, headers=_headers(authenticated), timeout=ClientTimeout(total=min(timeout_seconds, budget left)), allow_redirects=False)`; reads and parses the body; returns `(status, headers, parsed_body)`.
- `_send_with_retries(method, url, body, authenticated, deadline)`: attempts `0..max_retries`; retryable per D-11; wait per D-11/D-12, capped to `deadline - now` (deadline = min(polling deadline, item budget deadline)); stop when no time is left; on exhaustion return the last response or `network error (<Type>) after <n> attempts`.
- Polling (initial 202 with Location and `async_polling` true): `poll_deadline = min(now + polling_timeout_seconds, budget_deadline)`; loop: resolve and validate the Location (D-14: `invalid Location`, `Location host '<host>' is not allowed`, `Location scheme not allowed` → failed, no request); wait `min(valid Retry-After or poll_interval_seconds, poll_deadline - now)`; stop with `polling timed out after <n> s` (`http_status` 202) when the deadline is reached; else `GET` via `_send_with_retries(..., authenticated=not _is_signed(location), deadline=poll_deadline)`; continue per D-10.
- Signed Location (FR-017): `_is_signed(url)` is true when any query parameter name equals `sig` case-insensitively. `_headers(False)` = static headers minus any `Authorization` key (case-insensitive), no token requested. The rule applies only to poll requests and is evaluated for each one.
- Budget exhaustion at any point (before a request or a wait) → failed `time budget exceeded after <n> s`, keeping the last `http_status` (AC-28).
- Response parsing: empty body → `None`; content type containing `json` → `json.loads` (fallback to text when invalid); else text. `response_path` on a succeeded response: dict walk; missing or non-JSON → failed `response_path '<path>' not found`.
- Status mapping: 2xx (except a 202 being polled) → succeeded; 3xx → failed `redirect not followed (HTTP <code>)`; other → failed `HTTP <code>`. Failed results keep the parsed response body (no `response_path`).
- Body serialization: `make_safe_json` (`contentflow/utils/make_safe_json.py`); no body when both `body_mapping` and `body_static` are empty.

### 4.4 Logging rules

- Logger `contentflow.executors.http_request_executor`.
- Info per completed request: `"{id}: {METHOD} {host} -> {status} in {ms} ms (attempt {n})"`; warning per retry with the status or exception type and the wait; info for polling start/stop with host and elapsed time; a signed poll is logged as `"{id}: polling {host} without authorization (signed status URL)"`.
- Never log: token, header values, request or response bodies, address path or query (including `sig`), `str(exception)` of any exception; log `type(exc).__name__` only.
- `debug_mode` adds polling and retry decisions with the same fields only.

### 4.5 Files to change

| Path | Change |
|---|---|
| `contentflow-lib/contentflow/executors/http_request_executor.py` | new executor with docstring (settings, whole-value `${ENV_VAR}` rule, behavior, security notes, Logic Apps note, idempotency note, YAML example) |
| `contentflow-lib/contentflow/executors/__init__.py` | import and `__all__` entry |
| `contentflow-lib/executor_catalog.yaml` | `http_request` entry after `cosmos_db_lookup` |
| `contentflow-lib/tests/test_http_request_executor.py` | new unit tests |
| `contentflow-lib/README.md` | one line: `http_request` in the Processing row |

## 5. AC-to-test matrix

All tests in `contentflow-lib/tests/test_http_request_executor.py` (unit level). Fixtures: an `aiohttp.web.Application` served by `aiohttp.test_utils.TestServer` on `127.0.0.1` (started with `access_log=None`), scripted responses, and a request log; a fake credential patched at `contentflow.executors.http_request_executor.DefaultAzureCredential` (`get_token` returns `AccessToken("test-token-value", <wall clock + 3600>)`, records scopes; `close` is an `AsyncMock`); a fake time helper providing `_sleep` (records waits, advances the fake clocks), `_monotonic`, and `_wall_clock`.

| Spec item | Test |
|---|---|
| AC-01, FR-003 | `test_ac01_managed_identity_bearer_token_for_scope` |
| AC-02, FR-003, FR-004 | `test_ac02_auth_none_sends_static_headers_without_token` |
| AC-03, FR-005 | `test_ac03_body_from_mapping_and_static_omits_missing`, `test_edge_item_without_data_still_calls` |
| AC-04, FR-005 | `test_ac04_missing_paths_sent_as_null_when_enabled` |
| AC-05, FR-006 | `test_ac05_query_mapping_adds_query_parameters` |
| AC-06, FR-001, FR-007 | `test_ac06_json_2xx_response_stored` |
| AC-07, FR-007 | `test_ac07_text_and_empty_responses_stored` |
| AC-08, FR-007 | `test_ac08_response_path_extracts_value`, `test_ac08_response_path_missing_gives_failed_result` |
| AC-09, FR-008 | `test_ac09_202_location_polled_until_200_honoring_retry_after`, `test_ac09_relative_location_resolved`, `test_ac09_poll_202_without_location_keeps_previous_location` (M5), `test_ac09_retry_after_http_date` |
| AC-10, FR-008 | `test_ac10_poll_interval_used_without_retry_after`, `test_edge_invalid_retry_after_falls_back` (parametrized: `abc`, `0`, `-5`, past HTTP date; also for a 429 retry → backoff; asserts every wait ≥ 1 s) (M6) |
| AC-11, FR-008, FR-010, SC-004 | `test_ac11_polling_timeout_gives_failed_result`, `test_ac11_retry_after_beyond_polling_limit_times_out`, `test_ac11_poll_retries_stop_at_polling_deadline` (polls answer 503 with `Retry-After: 60`; each wait ≤ polling time left; no request after the deadline; result is the polling timeout) (H1) |
| AC-12, FR-009, SC-003 | `test_ac12_location_rejected_without_request` (parametrized, H2/M4: host not allowed — address on `127.0.0.1`, Location on `localhost:<same port>`; `http` Location to a non-loopback allowed host; scheme-relative `//other-host/status`; unparsable Location → `invalid Location`); the server log shows one request in each case |
| AC-13, FR-008 | `test_ac13_202_without_polling_is_succeeded` (parametrized: polling disabled; initial 202 without Location) |
| AC-14, FR-009, SC-003 | `test_ac14_redirect_not_followed` |
| AC-15, FR-010 | `test_ac15_429_and_5xx_retried_then_succeeded`, `test_edge_5xx_retries_exhausted_keeps_last_status` |
| AC-16, FR-010 | `test_ac16_network_error_retried_then_succeeded` (patch `_send_once` to raise `aiohttp.ClientConnectionError` once), `test_ac16_network_error_exhausted_gives_failed_result` (closed loopback port, `max_retries: 1`, two attempts — L5), `test_ac16_other_client_error_not_retried` (patch `_send_once` to raise `aiohttp.InvalidURL`; one attempt — L6), `test_edge_token_failure_gives_failed_result` |
| AC-17, FR-010 | `test_ac17_client_error_not_retried` (parametrized 400, 401, 403, 404) |
| AC-18, FR-011, SC-001 | `test_ac18_continue_on_error_writes_failed_result_and_batch_continues`, `test_edge_unexpected_error_reports_type_only` (M4) |
| AC-19, FR-011 | `test_ac19_without_continue_on_error_raises` (`fail_pipeline_on_error: true`; `HttpRequestError` with `__cause__` and `__context__` suppressed, message without URL) |
| AC-20, FR-011 | `test_ac20_condition_not_met_passes_item_unchanged` (calls `handle_content` with a mock `ctx` having `AsyncMock` `send_message`/`yield_output`) |
| AC-21, FR-012, SC-002 | `test_ac21_logs_and_results_contain_no_secrets` (`caplog` at DEBUG with `debug_mode: true`; inspects only records whose logger name starts with `contentflow`; success, retry, polling, signed-polling, and failure paths; synthetic token, header value, body value, path segment, query value, and `sig` value absent from those records and from result errors) (M1) |
| AC-22, FR-002, FR-009, FR-011, FR-013 | `test_ac22_invalid_configuration_rejected` (parametrized over every AC-22 case, including embedded `${` in `url`, `headers`, `body_static`, `token_scope`; `allowed_hosts` entries `https://h`, `h:443`, `h/x`; `continue_on_error: false` with `fail_pipeline_on_error: false`); asserts the message names the setting and excludes the value |
| AC-23, FR-014 | `test_ac23_resources_released_after_run` (success batch; failing batch with one item raising while a slow item is still in flight: the slow item's request completes before `credential.close` is awaited and the session is closed; the first error is raised after closing; the `ContextVar` is reset) (M3, L4) |
| AC-24, FR-015 | `test_ac24_catalog_entry_registered` (`ExecutorRegistry.load_default_catalog()`, class import, schema keys and defaults) |
| AC-25, FR-016, SC-005 | Full library suite |
| AC-26, FR-015 | Conductor's case-insensitive search (section 6) |
| AC-27, FR-017, FR-008 | `test_ac27_signed_location_polled_without_authorization` (parametrized, H2/L2: `managed_identity`; `none` with a static `Authorization` header plus another static header; `sig` and `SIG`; Location with `sig=abc%2Bdef%3D` requested with the identical raw query; initial URL containing `sig` keeps its authentication; signed then unsigned Location — the unsigned poll carries the token again) |
| AC-28, FR-018, SC-004 | `test_ac28_item_time_budget_gives_failed_result` (small `timeout_secs`, endpoint keeps answering 503 or 202; result `failed`, `time budget exceeded`, no wait beyond the budget), `test_ac28_worst_case_warning_logged` |

## 6. Validation plan

Run from `C:\Users\mfontelesjr\Documents\projects\contentflow-wt\http-request\contentflow-lib`:

| Level | Command | Expected |
|---|---|---|
| Targeted | `$env:PYTHONPATH='.'; & 'C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe' -m pytest tests/test_http_request_executor.py -q` | All pass |
| Library suite | `$env:PYTHONPATH='.'; & 'C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe' -m pytest tests -q` | Baseline 29 passed + new tests passed; 1 failed: `tests/test_csv_extractor.py::test_tsv_delimiter` (pre-existing upstream) |
| Catalog | same interpreter: `-c "from contentflow.executors.executor_registry import ExecutorRegistry as R; r=R.load_default_catalog(); assert 'http_request' in r; print(len(r))"` | Prints the executor count; no error |
| Agnostic (conductor) | `rg -i -n -f <names-file> <worktree>` — the names file is kept outside the repository and run by the conductor (M8) | No match |
| Secrets | `rg -n -i "sig=|Bearer [A-Za-z0-9]" contentflow-lib` | Only synthetic test values |

## 7. Tasks

See [tasks.md](tasks.md).

## 8. Decisions pending

| # | Decision | Options | Recommendation | Decided |
|---|---|---|---|---|
| 1 | Confirm the derived defaults (spec §8) | Accept / change | Accept | Accepted as written — conductor, 2026-11-16 (R1) |
| 2 | Live test against a Logic App with Entra auth and an Azure management async operation | A) after implementation in a test subscription; B) none | A | — (owner) |
| 3 | Default `timeout_secs` and the worst-case warning (D-05) | A) keep 600 and accept a warning for the default configuration; B) default 720 so the default worst case (about 630 s) fits the budget | B | Decided B — conductor, 2026-11-16 (spec §8); executor and catalog default 720, warning test uses a non-default configuration |

## 9. Mutations requiring authorization

None by the implementer. The conductor commits the three work item files on `feature/http-request` to pin the approved revision (DEC-20261116-mariofonteles-scenario-b-autonomous). No push, no Azure change.

## 10. Spec Change Requests

None. The amendment (FR-017, AC-27) and the analysis resolutions (FR-018, AC-28, refinements) were applied before approval (spec §8, review R1–R2).

## 11. Risks

| Risk | Mitigation |
|---|---|
| Retrying POST duplicates side effects (for example two workflow runs) | Docstring and catalog description recommend an idempotency key in the body (a unique field of the item that is already in `content.data`, mapped through `body_mapping`; mappings read `content.data` only, not `content.id`) or `max_retries: 0` for non-idempotent endpoints |
| Logic Apps status URLs carry a SAS signature and may reject a bearer token sent with it | **Mitigated** by FR-017 / AC-27 (conductor decision 2026-11-16): signed Locations are polled without any `Authorization` header, with the query unchanged. Live confirmation still pending (decision 2) |
| Outer `timeout_secs` cancels an item before the result is written | **Mitigated** by the item budget (FR-018, D-05) and the worst-case warning |
| Exception text leaks the URL with its query | Fixed error templates, type-only reporting, `raise ... from None` (D-16); AC-19 and AC-21 tests |
| Session closed while items are still in flight | All items awaited before closing (D-06); AC-23 test |
| Large responses stored in content data | Out of scope; `response_path` reduces size; documented |
| `TestServer` on loopback blocked by local policy | Loopback only, no external network; fall back to mocking `_send_once` |
| `DefaultAzureCredential` differs from the library helper `get_azure_credential_async` | Follows the brief; both honor `AZURE_CLIENT_ID`; revisit if the owner prefers the helper |

## 12. Pre-implementation analysis and approval

- **Analysis:** independent pre-implementation analysis, 2026-11-16 — no CRITICAL. HIGH H1–H3, MEDIUM M1–M9, LOW L1–L9 resolved by conductor decisions of 2026-11-16 (spec §8 "Analysis resolutions"; this plan D-03–D-17, section 5).
- **Approval:** Approved 2026-11-16 by the conductor as the repository owner's delegate under the autonomous-execution instruction (DEC-20261116-mariofonteles-scenario-b-autonomous). The approved revision is pinned by the conductor's commit of the three work item files.

## 13. AC evidence (filled at verification)

Run A (T001–T008), Run B (T009–T019), and the fix run after the pre-review (M1, M2, L1–L4), 2026-11-16. Commands run from `contentflow-lib` with `$env:PYTHONPATH='.'`; `<py>` is the shared venv interpreter. Test file: `tests/test_http_request_executor.py` (157 tests, local aiohttp `TestServer` on `127.0.0.1`, fake credential, fake clock; no real endpoint).

- Targeted (final, after the fix run): `& <py> -m pytest tests/test_http_request_executor.py -q` → 157 passed, exit 0.
- Fix run: the new tests (`test_m1_*`, `test_m2_*`, `test_l1_*`, `test_l2_*`, the added AC-12, AC-22 cases) failed on the Run B code (26 failures) and pass after the fixes.
- Library suite (final): `& <py> -m pytest tests -q` → 186 passed, 1 failed (`tests/test_csv_extractor.py::test_tsv_delimiter`, known upstream failure; baseline was 29 passed, 1 failed). End of Run A: 114 passed; end of Run B: 154 passed.
- Catalog (T016): `& <py> -c "from contentflow.executors.executor_registry import ExecutorRegistry as R; r=R.load_default_catalog(); assert 'http_request' in r; print(len(r))"` → prints 38, exit 0.
- Secret scan (T017): `rg -n -i "sig=|Bearer [A-Za-z0-9]" contentflow-lib` → only synthetic test values (`sig=abc`, `sig=def`, `sig=secret-sig-value`) and documentation prose; no real value.
- Mutation checks (not committed): breaking each of redirects, the batch wait, the signed-poll rule, the host check, the polling wait cap, and an address in a log line made the matching tests fail; the code was restored each time.

| AC | Test | Command | Result |
|---|---|---|---|
| AC-01 | `test_ac01_managed_identity_bearer_token_for_scope`, `test_ac01_token_cached_per_batch_and_refreshed_near_expiry` | targeted `-k ac01` | Pass |
| AC-02 | `test_ac02_auth_none_sends_static_headers_without_token` | targeted `-k ac02` | Pass |
| AC-03 | `test_ac03_body_from_mapping_and_static_omits_missing`, `test_edge_item_without_data_still_calls` | targeted `-k "ac03 or item_without_data"` | Pass |
| AC-04 | `test_ac04_missing_paths_sent_as_null_when_enabled` | targeted `-k ac04` | Pass |
| AC-05 | `test_ac05_query_mapping_adds_query_parameters` | targeted `-k ac05` | Pass |
| AC-06 | `test_ac06_json_2xx_response_stored`, `test_ac06_custom_output_field_and_only_that_field_written`, `test_ac06_items_processed_concurrently_up_to_max_concurrent` | targeted `-k ac06` | Pass |
| AC-07 | `test_ac07_text_and_empty_responses_stored` | targeted `-k ac07` | Pass |
| AC-08 | `test_ac08_response_path_extracts_value`, `test_ac08_response_path_missing_gives_failed_result` (4 cases) | targeted `-k ac08` | Pass |
| AC-09 | `test_ac09_202_location_polled_until_200_honoring_retry_after`, `test_ac09_relative_location_resolved`, `test_ac09_poll_202_without_location_keeps_previous_location`, `test_ac09_relative_previous_location_kept_unchanged_when_poll_has_no_location`, `test_ac09_retry_after_http_date`, `test_ac09_response_path_applies_to_final_poll_answer`, `test_ac09_final_non_success_poll_answer_gives_failed_result` (404, 302) | targeted `-k ac09` | Pass |
| AC-10 | `test_ac10_poll_interval_used_without_retry_after`, `test_edge_invalid_retry_after_falls_back_polling` (5 cases), `test_edge_invalid_retry_after_falls_back` (6 cases, retry path), `test_l1_overlong_retry_after_digits_fall_back` and `…_while_polling` (400 and 5000 digits), `test_l1_extreme_http_date_retry_after_is_invalid` | targeted `-k "ac10 or invalid_retry_after or l1"` | Pass |
| AC-11 | `test_ac11_polling_timeout_gives_failed_result`, `test_ac11_retry_after_beyond_polling_limit_times_out`, `test_ac11_poll_retries_stop_at_polling_deadline` | targeted `-k ac11` | Pass |
| AC-12 | `test_ac12_location_rejected_without_request` (7 cases: host not allowed, scheme-relative other host, `http` to a non-loopback allowed host, other scheme, unparsable, credentials in the Location → `invalid Location`, internationalized host not allowed → its ASCII name), `test_ac12_new_location_while_polling_is_checked`, `test_ac12_location_on_allowed_host_is_polled`, `test_l2_idna_hosts_are_compared_in_ascii_form` (12 cases), `test_l2_configured_url_host_in_unicode_matches_a_punycode_location`, `test_l2_other_internationalized_host_is_rejected_by_its_ascii_name` | targeted `-k "ac12 or l2"` | Pass |
| AC-13 | `test_ac13_202_without_polling_is_succeeded` (polling disabled; initial 202 without Location) | targeted `-k ac13` | Pass |
| AC-14 | `test_ac14_redirect_not_followed` | targeted `-k ac14` | Pass |
| AC-15 | `test_ac15_429_and_5xx_retried_then_succeeded`, `test_ac15_retry_after_http_date_honored_for_retry`, `test_ac15_retry_after_capped_at_sixty_seconds`, `test_edge_invalid_retry_after_falls_back` (6 cases: 429 path), `test_edge_5xx_retries_exhausted_keeps_last_status`, `test_edge_max_retries_zero_sends_one_request` | targeted `-k "ac15 or edge"` | Pass |
| AC-16 | `test_ac16_network_error_retried_then_succeeded` (3 cases), `test_ac16_network_error_exhausted_gives_failed_result`, `test_ac16_other_client_error_not_retried`, `test_edge_token_failure_gives_failed_result`, `test_m1_token_timeout_before_the_deadline_is_a_token_failure`, `test_m2_credential_constructor_failure_gives_failed_results_and_closes_session`, `test_m2_credential_constructor_failure_raises_sanitized_error_without_continue`, `test_m2_auth_none_does_not_create_a_credential` | targeted `-k "ac16 or edge or m1 or m2"` | Pass |
| AC-17 | `test_ac17_client_error_not_retried` (400, 401, 403, 404) | targeted `-k ac17` | Pass |
| AC-18 | `test_ac18_continue_on_error_writes_failed_result_and_batch_continues`, `test_edge_unexpected_error_reports_type_only` | targeted `-k "ac18 or edge"` | Pass |
| AC-19 | `test_ac19_without_continue_on_error_raises` | targeted `-k ac19` | Pass |
| AC-20 | `test_ac20_condition_not_met_passes_item_unchanged` | targeted `-k ac20` | Pass |
| AC-21 | `test_ac21_logs_and_results_contain_no_secrets` (success, retry, polling, signed polling, polling timeout, rejected Location, failed answer, network error, token failure, unexpected error, raising mode; DEBUG logs of `contentflow*` loggers and every result error checked for the synthetic token, header value, body value, path segment, query value, and `sig` value) | targeted `-k ac21` | Pass |
| AC-22 | `test_ac22_invalid_configuration_rejected` (26 cases, including an address with credentials and an over-long allowed-host label), `test_ac22_valid_configurations_accepted` (11 cases, including internationalized hosts) | targeted `-k ac22` | Pass |
| AC-23 | `test_ac23_resources_released_after_run`, `test_ac23_failing_batch_waits_for_in_flight_item_then_raises`, `test_ac23_resources_closed_when_every_item_fails_fast`, `test_ac23_concurrent_batches_use_separate_resources`, `test_edge_direct_process_content_item_opens_and_closes_own_resources`, `test_edge_empty_batch_returns_empty_list_without_opening_resources`, `test_m2_credential_constructor_failure_*` (session closed once, `ContextVar` reset, in both error modes) | targeted `-k "ac23 or edge or m2"` | Pass |
| AC-24 | `test_ac24_catalog_entry_registered` (entry listed, class loadable, every setting of the spec with its default, options, ranges, descriptions), `test_ac24_catalog_defaults_create_the_executor_without_warning`, `test_ac24_catalog_requires_the_url`; catalog command prints 38 | targeted `-k ac24`; T016 command | Pass |
| AC-25 | Full library suite | `& <py> -m pytest tests -q` | Pass: 186 passed (29 baseline + 157 new), 1 known failure (`test_tsv_delimiter`, same as the baseline) |
| AC-26 | Conductor name search over the worktree with the external list, 2026-11-16: 0 hits (T018) | Conductor's case-insensitive search (`rg -i`, list kept outside the repository) | Pass: 0 hits (conductor, T018) |
| AC-27 | `test_ac27_signed_location_polled_without_authorization` (4 cases: `managed_identity` with `sig`, `SIG`, an encoded signature requested with its exact raw query, `none` with a static `Authorization` header), `test_ac27_signed_location_followed_by_poll_answer_failure`, `test_ac27_initial_url_with_sig_keeps_authentication`, `test_ac27_signed_then_unsigned_location_gets_token_again` | targeted `-k ac27` | Pass |
| AC-28 | `test_ac28_item_time_budget_gives_failed_result` (503 retries), `test_ac28_item_time_budget_during_polling_gives_failed_result` (202 polling), `test_ac28_budget_caps_every_wait_to_time_left`, `test_ac28_worst_case_warning_logged`, `test_ac28_default_configuration_logs_no_worst_case_warning`, `test_m1_slow_token_acquisition_near_budget_end_gives_failed_result` (real 5 s credential against a 1 s budget: result written, no cancellation), `test_m1_token_lock_wait_is_bounded_by_the_budget`, `test_m1_no_time_left_after_the_token_gives_failed_result_without_request`, `test_m1_request_timeout_is_computed_after_the_token_is_acquired` | targeted `-k "ac28 or m1"` | Pass |
