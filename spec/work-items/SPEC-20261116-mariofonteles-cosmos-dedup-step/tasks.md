# Tasks — SPEC-20261116-mariofonteles-cosmos-dedup-step: once-per-key side effects (Cosmos DB dedup step)

**Spec:** [spec.md](spec.md) (revision 2) · **Plan:** [plan.md](plan.md) (revision 2) · **Last updated:** 2026-11-16

Format: `- [ ] T001 [P] [US1] [AC-02] <action> in <path> — verify: <command or check>`
`[P]` = can run in parallel with other `[P]` tasks of the same phase. `[SUPPORT]` = serves the whole work item.

Paths are relative to the worktree `C:\Users\mfontelesjr\Documents\projects\contentflow-wt\cosmos-dedup`. `<pytest>` = from `contentflow-lib`: `$env:PYTHONPATH='.'; & 'C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe' -m pytest`. `D` = `contentflow-lib/tests/test_cosmos_db_dedup_executor.py`; `E` = `contentflow-lib/contentflow/executors/cosmos_db_dedup_executor.py`.

Implementation runs (revision 2 scope exceeds one 75-minute run):
- **Run A** = Phases 1–3 (foundation, claim, complete; estimated 55–65 minutes). Ends with scenarios 1 and 2 passing.
- **Run B** = Phases 4–6 (takeover, options and errors, polish; estimated 45–55 minutes). Starts from the committed Run A.

Tests are written before the code they cover, and must fail for the right reason first.

## Run A

### Phase 1 — Foundational (blocks every scenario)

- [x] T001 [P] [AC-19] [FR-009] Write `test_ac19_connector_write_methods` and `test_ac19_replace_with_etag_uses_if_not_modified` (mocked container proxy; no `retry_write` passed) in `contentflow-lib/tests/test_cosmos_nosql_connector_writes.py` — verify: fail (methods missing)
- [x] T002 [P] [AC-17] [AC-18] [AC-27] [AC-31] Write `test_ac17_invalid_settings_rejected` (parametrized, plan section 5), `test_ac18_catalog_entry_and_registry`, `test_ac27_all_items_finish_before_connector_close` (patched `_create_connector` and `_claim`), `test_ac31_default_credential_is_managed_identity` in `D` with helpers `_make_content`, `_base_settings`, fixed clock — verify: fail (module missing)
- [x] T003 [FR-009] Add async `create_item`, `replace_item(item_id, body, etag=None)`, `upsert_item` to `contentflow-lib/contentflow/connectors/cosmos_nosql_connector.py` without touching existing methods — verify: `<pytest> tests/test_cosmos_nosql_connector_writes.py tests/test_cosmos_db_lookup_executor.py -q` passes
- [x] T004 [FR-001] [FR-007] [FR-008] [FR-009] [FR-013] Create `E`: guarded SDK imports, settings and validation (plan 4.3), error-flag defaults and rejection, key builder and hash, `_create_connector`, `_utcnow`, `process_input` (local connector, semaphore, `gather(return_exceptions=True)`, close in `finally`, raise first error, drop filter), `process_content_item` delegation, `_run_item` error mapping with sanitized `DedupStoreError ... from None`, stub `_claim`/`_complete`; export in `contentflow/executors/__init__.py`; add the `cosmos_db_dedup` entry to `contentflow-lib/executor_catalog.yaml` (schema, lease rule, `QUEUE_MAX_MESSAGES=1`, confirmed-completion example, write retries off) — verify: T002 tests pass

**Checkpoint:** connector writes tested; executor validated and loadable from the catalog; batch entry point settles all items before closing.

### Phase 2 — Scenario 1: claim and skip duplicates (P1)

- [x] T005 [US1] [AC-01] [AC-02] [AC-03] [AC-09] [AC-10] [AC-11] [AC-13] [AC-15] [AC-26] [AC-29] Write `test_ac01_first_claim_creates_in_progress_record`, `test_ac02_active_lease_marks_duplicate_in_progress`, `test_ac03_completed_record_marks_duplicate`, `test_ac09_key_hash_is_deterministic_and_escaped`, `test_ac10_raw_key_values_stored_only_when_enabled`, `test_ac11_duplicates_marked_and_condition_filters`, `test_ac13_store_error_raises_sanitized_by_default`, `test_ac15_missing_key_value`, `test_ac26_conflict_then_two_not_found_reads_is_duplicate`, `test_ac29_invalid_record_fields_are_store_errors` in `D` — verify: fail on the stub for the right reason
- [x] T006 [US1] [FR-002] [FR-003] [FR-004] [FR-006] [FR-007] Implement `_claim` without takeover (create; 409 → read, re-read on 404, `conflict_unreadable`; record validation; completed and active-lease duplicates) and the result field in `E` — verify: T005 tests pass

**Checkpoint:** scenario 1 passes on its own.

### Phase 3 — Scenario 2: complete after a confirmed side effect (P1)

- [x] T007 [US2] [AC-06] [AC-07] [AC-08] [AC-23] [AC-25] Write `test_ac06_complete_marks_record_completed`, `test_ac07_complete_skips_items_not_claimed`, `test_ac08_complete_creates_missing_record_with_warning`, `test_ac23_complete_skipped_when_side_effect_not_confirmed`, `test_ac25_complete_create_conflict_only_warns` in `D` — verify: fail before T008
- [x] T008 [US2] [FR-005] [FR-012] Implement `_complete` (claimed only; read → replace to completed; replace 404 or read 404 → create completed with warning; create 409 → read status, warning, no write) in `E` — verify: T007 tests pass; `<pytest> tests/test_cosmos_db_dedup_executor.py tests/test_cosmos_nosql_connector_writes.py tests/test_cosmos_db_lookup_executor.py -q` passes

**Checkpoint (end of Run A):** scenarios 1 and 2 pass; full suite shows only the known `test_tsv_delimiter` failure.

## Run B

### Phase 4 — Scenario 3: takeover of expired claims (P1)

- [x] T009 [US3] [AC-04] [AC-05] [AC-24] Write `test_ac04_expired_lease_takeover_increments_attempt` (asserts `etag` passed, `attempt` + 1, system properties stripped), `test_ac05_concurrent_takeover_marks_duplicate` (412), `test_ac24_takeover_not_found_retries_create_once` in `D` — verify: fail before T010
- [x] T010 [US3] [FR-004] Implement the takeover branch (new lease, conditional replace, 412 → `concurrent_takeover`, 404 → second pass once, then `conflict_unreadable`) in `E` — verify: T009 tests pass

**Checkpoint:** SC-001 — AC-01 to AC-06 and AC-23 to AC-26 pass together.

### Phase 5 — Scenario 4: duplicates, errors, records (P2)

- [x] T011 [US4] [AC-12] [AC-14] [AC-16] [AC-20] [AC-21] [AC-28] [AC-30] Write `test_ac12_drop_removes_duplicates`, `test_ac14_store_error_continue_marks_error`, `test_ac16_ttl_set_only_when_configured`, `test_ac20_custom_partition_key`, `test_ac21_no_raw_values_in_logs_or_errors` (through `process_input`, sentinels in values and in store error messages), `test_ac28_complete_missing_partition_value`, `test_ac30_drop_all_returns_empty_list` in `D` — verify: fail where behavior is missing
- [x] T012 [US4] [FR-003] [FR-006] [FR-007] [FR-008] [FR-010] Complete `continue_on_error` results, the `ttl` rule on create/takeover/complete, partition value in the result and its use by `complete`, and the logging rules in `E` — verify: `<pytest> tests/test_cosmos_db_dedup_executor.py -q` all pass

### Phase 6 — Polish and cross-cutting

- [x] T013 [P] [SUPPORT] [FR-011] Add one line for `cosmos_db_dedup` (claim → side effect → complete with a success condition; lease rule with `QUEUE_MAX_MESSAGES=1`) under "Built-In Executors → Routing & Control" in `contentflow-lib/README.md`; re-read the catalog description against plan 4.1 — verify: review; generic wording only
- [x] T014 [SUPPORT] [AC-22] Hand over to the conductor for the name search: `rg -i` over the worktree with the name list kept outside the repository — verify: conductor reports no matches
- [x] T015 [SUPPORT] [AC-19] [SC-004] Run the validation plan (plan section 6) and fill the AC evidence table in `plan.md` — verify: targeted tests pass; full suite = 29 + new passed, only `test_csv_extractor.py::test_tsv_delimiter` failing; catalog check prints `True`

## Dependencies

| Task or phase | Depends on |
|---|---|
| T003 | T001 |
| T004 | T002, T003 |
| Phases 2–5 | Phase 1 |
| Phase 3 | Phase 2 (result field, error mapping) |
| Run B | Run A committed |
| Phase 5 | Phases 2–4 |
| T014, T015 | all implementation tasks |

## Coverage

| Spec item | Tasks |
|---|---|
| AC-01, AC-02, AC-03, AC-09, AC-10, AC-11, AC-13, AC-15, AC-26, AC-29 | T005, T006 |
| AC-04, AC-05, AC-24 | T009, T010 |
| AC-06, AC-07, AC-08, AC-23, AC-25 | T007, T008 |
| AC-12, AC-14, AC-16, AC-20, AC-21, AC-28, AC-30 | T011, T012 |
| AC-17, AC-18, AC-27, AC-31 | T002, T004 |
| AC-19 | T001, T003, T015 |
| AC-22 | T014 |
| FR-001 | T002, T004 |
| FR-002 | T006 |
| FR-003 | T006, T012 |
| FR-004 | T006, T010 |
| FR-005, FR-012 | T008 |
| FR-006 | T004, T006, T012 |
| FR-007 | T004, T006, T012 |
| FR-008 | T004, T012 |
| FR-009 | T001, T003, T004 |
| FR-010 | T004, T012 |
| FR-011 | T004 (catalog description), T013 |
| FR-013 | T002, T004 |
| SC-001 | T005–T010 |
| SC-002 | T005 (AC-10), T011 (AC-21) |
| SC-003 | T005 (AC-01), T007 (AC-06) — assert store call counts |
| SC-004 | T015 |
