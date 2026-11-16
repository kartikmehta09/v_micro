# Tasks — SPEC-20261116-mariofonteles-foundry-agent-executor: Foundry prompt agent executor and agent publishing

**Spec:** [spec.md](spec.md) · **Plan:** [plan.md](plan.md) (revision 2) · **Last updated:** 2026-11-16

Format: `- [ ] T001 [P] [US1] [AC-02] <action> in <path> — verify: <command or check>`
`[P]` = can run in parallel with other `[P]` tasks of the same phase. `[SUPPORT]` = serves the whole work item.

Paths are relative to the worktree `C:\Users\mfontelesjr\Documents\projects\contentflow-wt\foundry-agent`; commands run from its `contentflow-lib` folder with `$py = 'C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe'`. Test command: `$env:PYTHONPATH='.'; & $py -m pytest <target> -q` — referred to below as `pytest <target>`.

Scenario mapping: US1 = invoke agent, US2 = fail safely, US3 = retries, budget, and failure scope, US4 = publish definitions, US5 = catalog.

**Implementation runs** (revision 2 adds H1, M2, M4 work, so one run no longer fits 75 minutes):
- **Run A — executor (≈70 min):** Phases 1–5 and Phase 7A. Independent of Run B.
- **Run B — publishing script and sample (≈30 min):** Phases 6 and 7B. Needs only T001 (can start in parallel with Run A in a separate session; T020 runs after both).

## Run A — executor

### Phase 1 — Setup (≈5 min)

- [x] T001 [SUPPORT] [FR-014] Set `azure-ai-projects>=2.4.0`, `openai>=2.54.0`, `jsonschema>=4.26.0` in `contentflow-lib/pyproject.toml` dependencies and `contentflow-lib/requirements.txt`; run `uv lock --upgrade-package azure-ai-projects --upgrade-package openai --upgrade-package jsonschema` in `contentflow-lib`; if `git diff --stat uv.lock` shows unrelated pin changes, `git checkout -- uv.lock` and add follow-up T001a — verify: `& $py -c "import azure.ai.projects.aio, openai, jsonschema"` exits 0; lock diff reviewed

### Phase 2 — Foundational (blocks Phases 3–5, ≈15 min)

- [x] T002 [P] [US1] [US5] [AC-01] [AC-15] [AC-19] Write `test_ac01_invokes_agent_reference_with_default_credential` (asserts only the agent reference, credential, and request parameters, not the message text — L7), `test_ac15_invalid_configuration_rejected` (parametrized, including an invalid list-form path label, `fail_pipeline_on_error: false` + `continue_on_error: false`, and a per-request timeout that does not fit `timeout_secs`), `test_ac15_failure_defaults`, `test_ac19_catalog_entry_loads_and_resolves_class`, plus shared helpers (`_settings(**overrides)`, `_content(data)`, `_response(text, status="completed", output_types=("message",), usage=(10, 5))`, openai error factories, patched `AIProjectClient` / `get_azure_credential_async`) in `contentflow-lib/tests/test_foundry_agent_executor.py` — verify: `pytest tests/test_foundry_agent_executor.py` fails (import error) before T003–T005
- [x] T003 [P] [US1] [FR-001] Implement `FoundryProjectConnector` (`initialize`, `create_agent_response`, `cleanup`) per plan 3.1 and 4.2 in `contentflow-lib/contentflow/connectors/foundry_project_connector.py`; export in `contentflow-lib/contentflow/connectors/__init__.py` — verify: `& $py -m py_compile contentflow/connectors/foundry_project_connector.py`
- [x] T004 [US1] [FR-002] [FR-007] [FR-009] [FR-011] Create `FoundryAgentExecutor(ParallelExecutor)` in `contentflow-lib/contentflow/executors/foundry_agent_executor.py` with settings parsing and validation (plan 4.1), defaults `fail_pipeline_on_error=True`, `continue_on_error=False`, `timeout_secs=600` and the flag/budget checks (D-10, D-11), unpinned-version warning once, `process_input` with connector lifecycle, and a `process_content_item` that sends the request and stores raw text (completed in Phases 3–5); export in `contentflow-lib/contentflow/executors/__init__.py` — verify: `pytest tests/test_foundry_agent_executor.py -k "ac01 or ac15"` passes
- [x] T005 [US5] [FR-014] Add the `foundry_agent` catalog entry after `azure_openai_agent` in `contentflow-lib/executor_catalog.yaml` (all settings of plan 4.1 with type, title, description, required, default, ui_component; `input_fields`/`output_schema` as `object` + `json`; `parse_response_as_json` default null; `fail_pipeline_on_error` true; `continue_on_error` false; `timeout_secs` 600; `ui_metadata` with the pinning and logging notes of plan 4.2) — verify: `pytest tests/test_foundry_agent_executor.py -k ac19` passes

**Checkpoint:** executor can be created from the catalog with safe defaults and sends the correct agent reference.

### Phase 3 — Scenario 1: invoke a versioned prompt agent (P1, ≈15 min)

- [x] T006 [US1] [AC-02] [AC-03] [AC-04] [AC-06] [AC-09] Write `test_ac02_message_has_prompt_notice_and_data_blocks`, `test_ac02_list_input_fields_use_path_as_label`, `test_ac03_data_tags_in_values_are_neutralized`, `test_ac04_valid_output_stored_with_metadata`, `test_ac04_fenced_json_is_extracted`, `test_ac04_top_level_array_is_extracted`, `test_ac04_text_output_without_schema`, `test_ac06_invalid_then_valid_output_is_stored`, `test_ac09_empty_version_warns_once_and_omits_version` in `contentflow-lib/tests/test_foundry_agent_executor.py` — verify: they fail for the missing behavior before T007–T008
- [x] T007 [US1] [FR-003] Implement `_build_message` (prompt, fixed data notice, ordered `<data name="…">` blocks, `json.dumps(..., ensure_ascii=False, indent=2, default=str)`, neutralization `re.sub(r"<(?=/?data)", r"\\u003c", s, flags=re.IGNORECASE)`, missing path → error naming the path) in `foundry_agent_executor.py` — verify: `pytest tests/test_foundry_agent_executor.py -k "ac02 or ac03"` passes
- [x] T008 [US1] [FR-004] [FR-005] [FR-007] Implement JSON extraction (whole text → fenced block → earliest `{`/`[` to last matching `}`/`]`), `jsonschema` validation with D-14 error text, output-retry loop (`max_output_retries`), output and metadata writing (plan 4.1 shape, token totals, `elapsed_ms`, `attempts`, service-reported version when unpinned), and the success INFO record in `foundry_agent_executor.py` — verify: `pytest tests/test_foundry_agent_executor.py -k "ac04 or ac06 or ac09"` passes

**Checkpoint:** scenario 1 passes on its own.

### Phase 4 — Scenario 2: fail safely (P1, ≈15 min)

- [x] T009 [US2] [AC-05] [AC-07] [AC-08] [AC-14] [AC-23] Write `test_ac05_invalid_output_retried_then_fails`, `test_ac07_approval_request_fails_without_approval`, `test_ac07_real_response_with_oauth_consent_request_fails` (`openai._models.construct_type(type_=Response, value=…)`), `test_ac08_non_completed_status_fails`, `test_ac14_logs_exclude_prompt_data_and_output` (marker also in an output key), `test_ac23_client_side_tool_call_fails_without_retry`, `test_ac23_service_side_tool_calls_are_accepted` in `contentflow-lib/tests/test_foundry_agent_executor.py` — verify: they fail before T010
- [x] T010 [US2] [FR-006] [FR-010] [FR-004] Implement `_check_response` in the D-13 order using `item.type` only (approval/consent types and suffixes → `FoundryAgentApprovalError`; client-side call types and unknown `*_call` outside the service-executed set → `FoundryAgentToolCallError` naming the type; status ≠ `completed` → `FoundryAgentResponseError` with status and reason code; none retried), sanitized messages (D-14 for schema errors; class, status, error code for service errors), `raise … from None`, and debug logging limited to counts, labels, and lengths in `foundry_agent_executor.py` — verify: `pytest tests/test_foundry_agent_executor.py -k "ac05 or ac07 or ac08 or ac14 or ac23"` passes

**Checkpoint:** scenario 2 passes on its own.

### Phase 5 — Scenario 3: retries, budget, and failure scope (P1, ≈15 min)

- [x] T011 [US3] [AC-10] [AC-11] [AC-12] [AC-13] [AC-22] [AC-24] Write `test_ac10_rate_limit_is_retried`, `test_ac10_server_timeout_and_connection_errors_are_retried`, `test_ac11_retries_exhausted_fails`, `test_ac11_client_error_not_retried`, `test_ac12_continue_on_error_records_failure`, `test_ac13_failure_raises_by_default`, `test_ac13_missing_input_field_fails` (both with `continue_on_error: false` and `fail_pipeline_on_error: true` set explicitly), `test_ac22_time_budget_stops_retries_and_records_failure` (patched `_monotonic`), `test_ac24_all_items_finish_before_cleanup_then_first_error_raised` in `contentflow-lib/tests/test_foundry_agent_executor.py` (patch `asyncio.sleep`) — verify: they fail before T012
- [x] T012 [US3] [FR-008] [FR-009] [FR-016] Implement `_invoke_with_retries(message, deadline)` (transient set and backoff of plan 3.1/D-03, `retry-after` ≤ 60 s, request timeout `min(timeout_seconds, remaining)`, budget check before every retry and output retry per D-10, retry WARNING without content), the `continue_on_error` branch (metadata `status: failed`, sanitized `error`, output untouched; else raise), and the `process_input` override of D-12 (`gather(..., return_exceptions=True)`, cleanup, then first error in input order) in `foundry_agent_executor.py` — verify: `pytest tests/test_foundry_agent_executor.py` all pass

**Checkpoint:** executor complete (scenarios 1–3, catalog).

### Phase 7A — Executor documentation and validation (≈5 min)

- [x] T013 [P] [SUPPORT] [FR-014] Add the executor bullet after line 158 and the `foundry_agent_executor` token in the AI/ML row (line 89) of `contentflow-lib/README.md`, with the pinning recommendation and the production logging warning (`AZURE_AI_PROJECTS_CONSOLE_LOGGING`, `openai` DEBUG / `OPENAI_LOG`) — verify: review
- [x] T014 [SUPPORT] [AC-20] [SC-006] Run the executor rows of the validation plan (targeted executor tests, suite, compile, catalog) and fill the executor rows of the AC evidence table in `plan.md` — verify: suite shows 29 + new passed and only `tests/test_csv_extractor.py::test_tsv_delimiter` failing

**End of Run A.**

## Run B — publishing script and sample

### Phase 6 — Scenario 4: publish agent definitions (P2, ≈18 min; needs T001 only)

- [x] T015 [US4] [AC-16] [AC-17] [AC-18] Write `test_ac16_dry_run_validates_without_service_calls`, `test_ac17_invalid_definitions_rejected` (parametrized, with and without `--dry-run`), `test_ac18_publish_creates_one_version_per_file` (two `create_version` calls with `PromptAgentDefinition` model, instructions, `text.format` json_schema including `description`, tools unchanged; printed `published <name> version <v>`) in `contentflow-lib/tests/test_publish_foundry_agents.py` (load the script with `importlib.util.spec_from_file_location("publish_foundry_agents", <path>)`) — verify: fail before T016
- [x] T016 [US4] [FR-012] [FR-013] Implement `infra/scripts/publish_foundry_agents.py` (argparse CLI, `load_definitions`, `validate_definition`, `build_definition` with optional output schema `description`, `publish`, `main(argv) -> int`; validate all files before any call; `DefaultAzureCredential` + sync `AIProjectClient` only in `publish`; module docstring with usage and a generic example) — verify: `pytest tests/test_publish_foundry_agents.py` passes; `& $py ..\infra\scripts\publish_foundry_agents.py --help` exits 0

**Checkpoint:** scenario 4 passes on its own.

### Phase 7B — Sample, documentation, and final validation (≈12 min)

- [x] T017 [P] [SUPPORT] [FR-012] [FR-014] Add `contentflow-lib/samples/46-foundry-agent/` with `README.md` (publish with dry run, pin the printed version, run the pipeline, production logging warning), `foundry_agent_config.yaml` (generic incident triage pipeline with `input_fields` mapping and `output_schema`), `agents/content-triage.yaml` — verify: `& $py ..\infra\scripts\publish_foundry_agents.py --definitions samples\46-foundry-agent\agents --dry-run` exits 0; YAML parses
- [x] T018 [P] [SUPPORT] [FR-014] Add `publish_foundry_agents.py` to the scripts tree in `infra/README.md` — verify: review
- [x] T019 [SUPPORT] [AC-21] Hand over for the name search: the conductor runs `rg -i` over the worktree with the name list kept outside the repository — verify: conductor reports no match
- [x] T020 [SUPPORT] [AC-20] [SC-006] After Runs A and B: run the full validation plan (plan section 6) and complete the AC evidence table in `plan.md` — verify: suite shows 29 + all new passed and only the known failure

**End of Run B.**

## Dependencies

| Task or phase | Depends on |
|---|---|
| Phase 2 | T001 |
| T004 | T003 |
| T005 test pass | T004 |
| Phases 3, 4, 5 (in order; same files) | Phase 2 |
| T013, T014 | Phase 5 |
| Phase 6 (Run B) | T001 only |
| T017 dry-run check | T016 |
| T019, T020 | Runs A and B |

## Coverage

| Spec item | Tasks |
|---|---|
| AC-01 | T002, T003, T004 |
| AC-02, AC-03 | T006, T007 |
| AC-04, AC-06, AC-09 | T006, T008 (AC-09 also T004) |
| AC-05, AC-07, AC-08, AC-14, AC-23 | T009, T010 (AC-05 also T008) |
| AC-10, AC-11, AC-12, AC-13, AC-22, AC-24 | T011, T012 (AC-13 missing field also T007) |
| AC-15 | T002, T004 |
| AC-16, AC-17, AC-18 | T015, T016, T017 |
| AC-19 | T002, T005 |
| AC-20 | T014, T020 |
| AC-21 | T019 |
| FR-001 | T003 |
| FR-002, FR-011 | T004 |
| FR-003 | T007 |
| FR-004, FR-005 | T008, T010 |
| FR-006, FR-010 | T010 |
| FR-007 | T004, T008 |
| FR-008, FR-016 | T012 |
| FR-009 | T004, T012 |
| FR-012, FR-013 | T016, T017 |
| FR-014 | T001, T005, T013, T017, T018 |
| FR-015 | T019, T020 |
| SC-001 | T009 |
| SC-002 | T009 |
| SC-003 | T006, T009 |
| SC-004 | T009, T011 |
| SC-005 | T015 |
| SC-006 | T014, T020 |

## Added during implementation

| Task | Reason | Date |
|---|---|---|
| T001a [SUPPORT] [FR-014] Refresh `uv.lock` for `azure-ai-projects`, `openai`, and `jsonschema` (follow-up, not done) | `uv lock --upgrade-package azure-ai-projects --upgrade-package openai --upgrade-package jsonschema` failed three times with a TLS handshake failure when fetching package metadata from files.pythonhosted.org (environment network issue; one run with `--native-tls`, one with `UV_CONCURRENT_DOWNLOADS=1`); `uv.lock` is unchanged. `pyproject.toml` and `requirements.txt` carry the new floors; the shared venv already has azure-ai-projects 2.4.0, openai 2.54.0, jsonschema 4.26.0. Run the command again where PyPI is reachable and review `git diff --stat uv.lock` | 2026-11-16 |
| Connector tests (3) in `tests/test_foundry_agent_executor.py` | Cover `FoundryProjectConnector` directly (initialize idempotent, version omitted when unset, cleanup tolerant of close errors without logging their message, credential released when initialization fails); additive, no behavior change | 2026-11-16 |
| Fix run (F1–F5 executor; items 7–12 script and sample) | Conductor-approved fixes after the fresh-context pre-reviews: Foundry service-side tool call types, no remote `$ref` retrieval, full `<`/`>` escaping, no chained original exceptions, `failed` executor log entry; strict-output-safe sample schema, malformed `$schema` handling, `utf-8-sig`, README `.env` handling, extra tests. Details in `plan.md` §13 | 2026-11-16 |
