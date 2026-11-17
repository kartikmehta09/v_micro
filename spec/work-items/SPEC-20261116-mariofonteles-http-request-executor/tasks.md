# Tasks — SPEC-20261116-mariofonteles-http-request-executor: HTTP request executor

**Spec:** [spec.md](spec.md) · **Plan:** [plan.md](plan.md) · **Last updated:** 2026-11-17

Format: `- [ ] T001 [P] [US1] [AC-02] <action> in <path> — verify: <command or check>`
`[P]` = can run in parallel with other `[P]` tasks of the same phase. `[SUPPORT]` = serves the whole work item.

Paths are relative to the worktree root. `<py>` = `C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe`; test commands run from `contentflow-lib` with `$env:PYTHONPATH='.'`. `<tests>` = `contentflow-lib/tests/test_http_request_executor.py`; `<exec>` = `contentflow-lib/contentflow/executors/http_request_executor.py`. Test names and parametrized cases are listed in plan §5.

Implementation runs (the resolved analysis findings no longer fit one run of ≤ 75 minutes):
- **Run A** = Phases 1–3: request, authentication, body and query, retries, time budget, results, error behavior, resource lifecycle.
- **Run B** = Phases 4–6: polling, signed Location, edge-case tests, catalog and documentation, final checks.

Setup: none (no new dependency; `yarl` comes with `aiohttp`).

## Run A

### Phase 1 — Foundational (blocks every scenario)

- [x] T001 [SUPPORT] Write the test helpers in `<tests>`: `_make_content`, `_settings(**overrides)` (synthetic values only), `local_endpoint` fixture (`aiohttp.web.Application` + `aiohttp.test_utils.TestServer` on `127.0.0.1` with `access_log=None`, scripted responses, request log with method, path, raw query, headers, JSON body), `fake_credential` fixture (patches `contentflow.executors.http_request_executor.DefaultAzureCredential`; records scopes; `close` is an `AsyncMock`), and `fake_time` (recording `_sleep` that advances fake `_monotonic` and `_wall_clock`) — verify: `& <py> -m pytest tests/test_http_request_executor.py -q` collects without error
- [x] T002 [US4] [AC-22] [AC-23] Write `test_ac22_invalid_configuration_rejected` (all cases in plan §5) and `test_ac23_resources_released_after_run` (success batch; failing batch with an in-flight slow item; `ContextVar` reset) in `<tests>` — verify: they fail because `<exec>` does not exist
- [x] T003 [US4] [FR-002] [FR-003] [FR-011] [FR-013] [FR-014] Create `<exec>`: `HttpRequestError`, `HttpRequestExecutor(ParallelExecutor)` with settings parsing and validation (plan §4.2, D-03, D-04, D-17, L8), allowed-host set, `_sleep`/`_monotonic`/`_wall_clock`, item budget and worst-case warning (D-05), `process_input` per D-06 (`ContextVar` set/reset, own semaphore, `gather(..., return_exceptions=True)`, close, then raise the first error), and a stub `process_content_item`; export it in `contentflow-lib/contentflow/executors/__init__.py` — verify: T002 passes

**Checkpoint:** configuration, lifecycle, and batch completion tested.

### Phase 2 — Scenario 1: call per item and store the response (P1)

- [x] T004 [US1] [AC-01] [AC-02] [AC-03] [AC-04] [AC-05] [AC-06] [AC-07] [AC-08] [AC-20] Write the AC-01–AC-08 and AC-20 tests and `test_edge_item_without_data_still_calls` in `<tests>` — verify: fail before T005 (AC-20 may already pass: inherited behavior)
- [x] T005 [US1] [FR-001] [FR-003] [FR-004] [FR-005] [FR-006] [FR-007] [FR-012] Implement `_get_token` (cache, refresh with `_wall_clock`), `_headers`, body (`make_safe_json`) and query building, `_send_once` (`allow_redirects=False`, per-request timeout capped to the budget), response parsing, `response_path`, the result record, and the catch-all `unexpected error (<Type>)` in `<exec>` — verify: `& <py> -m pytest tests/test_http_request_executor.py -q -k "ac01 or ac02 or ac03 or ac04 or ac05 or ac06 or ac07 or ac08 or ac20 or ac22 or ac23 or item_without_data"` passes

**Checkpoint:** scenario 1 passes on its own.

### Phase 3 — Scenario 3: transient failures, time budget, error propagation (P2)

- [x] T006 [US3] [AC-14] [AC-15] [AC-16] [AC-17] [AC-18] [AC-19] [AC-28] Write the AC-14–AC-19 and AC-28 tests, `test_edge_5xx_retries_exhausted_keeps_last_status`, `test_edge_token_failure_gives_failed_result`, `test_edge_unexpected_error_reports_type_only`, and the 429 cases of `test_edge_invalid_retry_after_falls_back` in `<tests>` — verify: fail before T007 (AC-14 may pass after T005)
- [x] T007 [US3] [FR-009] [FR-010] [FR-011] [FR-012] [FR-018] Implement `_send_with_retries` (retryable set per D-11/L6, backoff with factor, `Retry-After` parsing per D-12, 1–60 s bounds, cap to the deadline left, stop when no time is left), the 3xx failed result, the item budget outcome, and the `continue_on_error` / `HttpRequestError(...) from None` path in `<exec>` — verify: `-k "ac14 or ac15 or ac16 or ac17 or ac18 or ac19 or ac28 or edge"` passes
- [x] T008 [SUPPORT] [AC-25] End of Run A: run the library suite — verify: `& <py> -m pytest tests -q` → baseline 29 + new tests pass; only `tests/test_csv_extractor.py::test_tsv_delimiter` fails

**Checkpoint (end of Run A):** synchronous calls, retries, budget, and error behavior pass.

## Run B

### Phase 4 — Scenario 2: follow long-running operations (P1)

- [x] T009 [US2] [AC-09] [AC-10] [AC-11] [AC-12] [AC-13] [AC-27] Write the AC-09–AC-13 and AC-27 tests listed in plan §5 (including H1 `test_ac11_poll_retries_stop_at_polling_deadline`, the H2 parametrized cases of AC-12 and AC-27, M5 `test_ac09_poll_202_without_location_keeps_previous_location`, L2 encoded `sig`, and the polling cases of `test_edge_invalid_retry_after_falls_back`) in `<tests>` — verify: fail before T010
- [x] T010 [US2] [FR-008] [FR-009] [FR-010] [FR-017] Implement polling in `<exec>`: Location parsing with `yarl.URL(location, encoded=True)` and join (`invalid Location` on parse errors), scheme and allowed-host checks before any request, waits per D-12 capped to the polling deadline, polling deadline passed to `_send_with_retries` (H1), D-10 continuation rules, and the per-poll signed-Location rule (`_is_signed`, `_headers(False)`) — verify: `-k "ac09 or ac10 or ac11 or ac12 or ac13 or ac27 or invalid_retry_after"` passes

**Checkpoint:** scenarios 1–3 pass.

### Phase 5 — Scenario 4: discoverability and documentation (P2)

- [x] T011 [P] [US4] [AC-24] [FR-015] Add the `http_request` entry after `cosmos_db_lookup` in `contentflow-lib/executor_catalog.yaml` (plan §4.2: every setting with type, title, description, default, options/min/max, `ui_component`; `ui_metadata`; descriptions state the whole-value `${ENV_VAR}` rule, that secret header values must be `${ENV_VAR}`, the Logic Apps SAS-vs-token note, and the idempotency note) and write `test_ac24_catalog_entry_registered` in `<tests>` — verify: `-k ac24` passes
- [x] T012 [P] [SUPPORT] [FR-015] Add `http_request` to the **Processing** row of the "Executor Types" table in `contentflow-lib/README.md` (one line) — verify: review
- [x] T013 [SUPPORT] [FR-015] Complete the class docstring in `<exec>` (settings, whole-value `${ENV_VAR}` rule, result record, polling and signed Locations, allowed hosts, retries, time budget, error behavior, logging rules, Logic Apps and idempotency notes, YAML example; generic use cases only) — verify: review against plan §4.2–4.4

### Phase 6 — Cross-cutting checks

- [x] T014 [US1] [AC-21] [FR-012] [SC-002] Write `test_ac21_logs_and_results_contain_no_secrets` in `<tests>` (plan §5: `contentflow*` records only, all paths including signed polling); fix `<exec>` if it fails — verify: `-k ac21` passes
- [x] T015 [SUPPORT] [AC-25] [FR-016] [SC-005] Run the library suite — verify: `& <py> -m pytest tests -q` → 29 baseline + all new tests pass; only `tests/test_csv_extractor.py::test_tsv_delimiter` fails
- [x] T016 [SUPPORT] [AC-24] Load the catalog with the registry — verify: `& <py> -c "from contentflow.executors.executor_registry import ExecutorRegistry as R; r=R.load_default_catalog(); assert 'http_request' in r"` exits 0
- [x] T017 [SUPPORT] Secret scan of the change — verify: `rg -n -i "sig=|Bearer [A-Za-z0-9]" contentflow-lib` shows only synthetic test values
- [x] T018 [SUPPORT] [AC-26] Hand over to the conductor for the case-insensitive name search over the worktree (`rg -i` with the list kept outside the repository) — verify: conductor reports no match
- [x] T019 [SUPPORT] Fill the AC evidence table (§13) in `spec/work-items/SPEC-20261116-mariofonteles-http-request-executor/plan.md` — verify: every AC has a test, command, and result

## Dependencies

| Task or phase | Depends on |
|---|---|
| T002 → T003 | T001 |
| Phase 2 | Phase 1 |
| Phase 3 | T005 (`_send_once`, result record) |
| Run B | Run A (Phase 4 uses `_send_with_retries` with a deadline) |
| T011, T012, T013 | T003; T011 and T012 parallel |
| T014 | Phases 2–4 |
| T015–T019 | all previous tasks |

## Coverage

| Spec item | Tasks |
|---|---|
| AC-01–AC-08, AC-20 | T004, T005 |
| AC-09–AC-13, AC-27 | T009, T010 |
| AC-14–AC-19, AC-28 | T006, T007 |
| AC-21 | T014 |
| AC-22, AC-23 | T002, T003 |
| AC-24 | T011, T016 |
| AC-25 | T008, T015 |
| AC-26 | T018 |
| FR-001, FR-003–FR-007 | T005 |
| FR-002, FR-013, FR-014 | T003 |
| FR-008, FR-017 | T010 |
| FR-009, FR-010 | T007, T010 |
| FR-011 | T003, T007 |
| FR-012 | T005, T007, T014 |
| FR-015 | T011, T012, T013 |
| FR-016 | T008, T015 |
| FR-018 | T003, T007 |
| SC-001 | T006 (AC-18) |
| SC-002 | T014 |
| SC-003 | T006 (AC-14), T009 (AC-12) |
| SC-004 | T006 (AC-28), T009 (AC-11) |
| SC-005 | T015 |

## Bug fixes (after delivery)

- [x] B001 [SUPPORT] [AC-24] [FR-015] Catalog defaults: the API validates each catalog entry with `ExecutorCatalogDefinition`, whose setting `default` accepts only `str | int | float | bool | None`; the `http_request` entry had object and list defaults (`headers`, `body_mapping`, `body_static`, `query_mapping`, `allowed_hosts`), so the API skipped the whole entry and the designer showed the step as unknown. Defaults set to `null` in `contentflow-lib/executor_catalog.yaml` (types, titles, descriptions unchanged; runtime unchanged: the executor treats a null value as `{}` / `[]`). Regression tests added in `contentflow-lib/tests/test_executor_catalog_defaults.py` (every catalog default is scalar or null; `HttpRequestExecutor` builds with the five settings absent or null) — verify: `& <py> -m pytest tests/test_executor_catalog_defaults.py -q`
  - Evidence (2026-11-17): `tests/test_executor_catalog_defaults.py` → 4 passed. The scalar-default test fails on the pre-fix catalog and names the five settings (`http_request.headers`, `body_mapping`, `body_static`, `query_mapping`, `allowed_hosts`). `tests/test_http_request_executor.py` → 156 passed, 1 failed before B002 (`test_ac24_catalog_entry_registered` still expected the old defaults; fixed in B002); every other test of that file passed.
  - Evidence (API model, throwaway script, not committed): every entry of the fixed catalog validated with `ExecutorCatalogDefinition` (the API's check, `synced_at` added as the API service does) → 38 entries, 0 rejected; the catalog at the previous commit → 38 entries, 1 rejected (`http_request`, on the five defaults above).
- [x] B002 [SUPPORT] [AC-24] Update `CATALOG_DEFAULTS` in `contentflow-lib/tests/test_http_request_executor.py`: `headers`, `body_mapping`, `body_static`, `query_mapping`, and `allowed_hosts` now expect `None` (they expected `{}` / `[]`, so `test_ac24_catalog_entry_registered` failed after B001). Only those five values changed — verify: `& <py> -m pytest tests/test_executor_catalog_defaults.py tests/test_http_request_executor.py -q`
  - Evidence (2026-11-17): both files together → 161 passed, 0 failed (the 4 new tests and the 157 existing ones, including `test_ac24_catalog_entry_registered`).
