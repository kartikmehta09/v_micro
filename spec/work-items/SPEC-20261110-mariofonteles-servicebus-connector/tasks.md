# Tasks — SPEC-20261110-mariofonteles-servicebus-connector: Azure Service Bus connector

**Spec:** [spec.md](spec.md) · **Plan:** [plan.md](plan.md) · **Last updated:** 2026-11-10

Format: `- [ ] T001 [P] [US1] [AC-02] <action> in <path> — verify: <command or check>`
`[P]` = can run in parallel with other `[P]` tasks of the same phase. `[SUPPORT]` = serves the whole work item.

Implementation runs: **Run 1** = Phases 1–4 (library and worker) · **Run 2** = Phases 5–6 (Bicep, script, Terraform) · **Run 3** = Phase 7 (documentation, sample, repository checks).

## Phase 1 — Setup

- [x] T001 [SUPPORT] [FR-001] Add `azure-servicebus>=7.15.0` to `contentflow-lib/pyproject.toml` dependencies and `contentflow-lib/requirements.txt`; refresh `contentflow-lib/uv.lock` with `uv lock` — verify: `uv run --project contentflow-lib python -c "import azure.servicebus.aio"` exits 0 — uv.lock refresh pending: PyPI unreachable from this network

## Phase 2 — Foundational (blocks every scenario)

- [x] T002 [FR-006] Add async no-op hooks `acknowledge_batch(batch, succeeded, error=None)` and `end_crawl()` to `InputExecutor` in `contentflow-lib/contentflow/executors/input_executor.py` — verify: T004 hook test passes
- [x] T003 [FR-001] Implement `AzureServiceBusConnector` in `contentflow-lib/contentflow/connectors/azure_service_bus_connector.py` and export it from `connectors/__init__.py` — verify: T004 passes
- [x] T004 [P] [AC-10] [AC-17] Write `test_ac10_namespace_normalization_and_env_substitution`, `test_ac10_credential_validation`, `test_ac17_input_executor_hooks_are_noop` in `contentflow-lib/tests/test_azure_service_bus_connector.py` — verify: fail before T002/T003, pass after
- [x] T005 [FR-008] Add `azure_service_bus_input` and `azure_service_bus_output` entries to `contentflow-lib/executor_catalog.yaml` and add `test_ac10_catalog_entries_load` to `test_azure_service_bus_connector.py` — verify: test passes after T008 and T011 exist

**Checkpoint:** connector and hooks tested.

## Phase 3 — Scenario 1: Trigger pipelines from Service Bus (P1)

### Tests first

- [x] T006 [P] [US1] [AC-01] [AC-02] [AC-03] [AC-04] [AC-05] [AC-06] [AC-07] Write the input tests listed in plan section 5 in `contentflow-lib/tests/test_azure_service_bus_input.py` (mock receiver and messages) — verify: fail before T007

### Implementation

- [x] T007 [US1] [FR-002] [FR-003] [FR-004] [FR-005] Implement `AzureServiceBusInputExecutor` in `contentflow-lib/contentflow/executors/azure_service_bus_input.py` and export it from `executors/__init__.py` — verify: T006 passes
- [x] T008 [US1] [FR-006] Call `acknowledge_batch` after each `_create_processing_task` outcome and `end_crawl` in a `finally` in `contentflow-worker/app/worker/source_worker.py` — verify: `python -m py_compile contentflow-worker/app/worker/source_worker.py`; review that other input executors are unaffected

**Checkpoint:** scenario 1 tests pass.

## Phase 4 — Scenario 2: Publish pipeline results (P1)

- [x] T009 [P] [US2] [AC-08] [AC-09] Write the output tests listed in plan section 5 in `contentflow-lib/tests/test_azure_service_bus_output_executor.py` — verify: fail before T010
- [x] T010 [US2] [FR-007] Implement `AzureServiceBusOutputExecutor` in `contentflow-lib/contentflow/executors/azure_service_bus_output_executor.py` and export it from `executors/__init__.py` — verify: T009 passes
- [x] T011 [SUPPORT] [SC-004] Run the full library suite — verify: `uv run --project contentflow-lib --extra dev pytest contentflow-lib/tests -q` all pass

**Checkpoint:** library and worker complete (end of Run 1).

## Phase 5 — Scenario 3: Optional deployment (P1)

- [x] T012 [US3] [FR-010] [FR-011] Create `infra/bicep/modules/service-bus.bicep` with AVM `service-bus/namespace:0.17.1` — verify: `az bicep build --file infra/bicep/modules/service-bus.bicep --stdout > $null`
- [x] T013 [US3] [FR-009] [FR-010] [FR-011] [AC-11] [AC-12] [AC-13] [AC-14] Add parameters, SKU and fail-fast logic, conditional modules, DNS zone group, app environment variables, and outputs to `infra/bicep/main.bicep`; map parameters in `infra/bicep/main.parameters.json` — verify: `az bicep build --file infra/bicep/main.bicep --stdout > $null` and `az bicep lint --file infra/bicep/main.bicep` (no new errors)
- [x] T014 [P] [US3] [FR-012] [AC-15] Discover `privatelink.servicebus.windows.net` in `infra/scripts/get-ailz-resources.sh` — verify: `bash -n infra/scripts/get-ailz-resources.sh`

## Phase 6 — Scenario 4: Terraform parity (P2)

- [x] T015 [US4] [FR-013] [AC-16] Create `infra/terraform/modules/service-bus/{versions,variables,main,outputs}.tf` — verify: `terraform -chdir=infra/terraform/modules/service-bus fmt -check`, `init -backend=false`, `validate` — no explicit `zone_redundant` (argument not supported by azurerm 4.81; Bicep sets it for Premium)

**Checkpoint:** infrastructure validates (end of Run 2).

## Phase 7 — Polish and cross-cutting

- [x] T016 [P] [SUPPORT] [FR-014] [AC-11] Document the option, both modes, the AILZ prerequisite, app settings, Terraform usage, and producer requirements in `infra/README.md`; add variables to `.env.template`; add the connector to `README.md` features and `AGENTS.md` lists — verify: review — also added `infra/terraform/modules/service-bus/README.md`
- [x] T017 [P] [SUPPORT] [FR-014] Add `contentflow-lib/samples/45-service-bus-connector/` (`README.md`, `service_bus_pipeline.yaml`, `run.py`) following `13-blob-output-sample` — verify: YAML parses; `python -m py_compile` on `run.py` — files named `service_bus_config.yaml` and `service_bus_example.py` (conventions of `09-blob-input` and `44-conditional-routing`); YAML checked against catalog settings; pipeline builds offline
- [x] T018 [SUPPORT] [AC-18] Search the repository for customer- or engagement-specific names — verify: no match outside upstream content — `git grep` for names and GUIDs: no matches
- [x] T019 [SUPPORT] Run the validation plan and fill the AC evidence table in `plan.md` — verify: all commands pass

## Phase 8 — Pre-review fixes (plan revision 2)

- [ ] T020 [SC1] [AC-04] [AC-03] [FR-004] In `azure_service_bus_input.py`: when a blob reference is mapped, set `id.source_type="azure_blob"` and `id.source_name=<account>`, keep the origin in `data["service_bus"]["source"]`; require `allowed_blob_storage_account` when `blob_reference_field` is set (init error); validate the URL host as `<account>.blob.<suffix>` and the account against the allowed account; extend the AC-04 tests to assert the identifier meets `azure_blob_content_retriever` requirements and add an AC-03 test for the missing allowed account — verify: targeted pytest
- [ ] T021 [SC1] [AC-01] [AC-02] [FR-003] In `azure_service_bus_input.py`: dead-letter on any mapping exception (`InvalidMessage`) instead of aborting the crawl; log `message_id` and `sequence_number` on settlement failures; add tests `test_ac03_mapping_error_is_dead_lettered` and `test_ac01_complete_failure_is_contained` — verify: targeted pytest
- [ ] T022 [SC2] [AC-08] [FR-007] In `azure_service_bus_output_executor.py`: release the connector at the end of each `process_input` and re-initialize on the next call; add `test_ac08_connector_released_after_run` — verify: targeted pytest
- [ ] T023 [P] [SUPPORT] Add module-level `pytestmark = pytest.mark.asyncio` (or per-test markers) to the three Service Bus test files, following `test_cosmos_db_lookup_executor.py` — verify: targeted pytest
- [ ] T024 [P] [SC3] [SC4] [AC-12] [AC-13] [AC-16] Infrastructure: rename azd queue inputs to `SERVICE_BUS_INPUT_QUEUE` / `SERVICE_BUS_OUTPUT_QUEUE` in `main.parameters.json`; Bicep AILZ `networkRuleSets.defaultAction: 'Deny'`; Terraform `deployer_principal_id` (no principal type); `infra/terraform/.gitignore`; module README notes — verify: `az bicep build`, `az bicep lint` (no new warnings), Terraform `fmt -check`/`init -backend=false`/`validate`
- [ ] T025 [SUPPORT] [FR-014] Documentation: at-least-once delivery and idempotency; polling interval behavior (stored pipeline setting, worker default, scheduler minimum, vault only) with `polling_interval_seconds` in the examples; upgrade note for existing environments and `--no-prompt` CI (set `ENABLE_SERVICE_BUS`); disabled-mode wording (outputs empty or false); renamed queue variables; claim-check settings (`allowed_blob_storage_account` required) in `infra/README.md`, the sample README and config, `.env.template` if affected, and the Terraform README — verify: review against code

## Dependencies

| Task or phase | Depends on |
|---|---|
| T003, T004 | T001 |
| Phase 3, Phase 4 | Phase 2 |
| T008 | T002 |
| T005 test | T007, T010 |
| Phase 5, Phase 6 | none (independent of the library) |
| Phase 7 | Phases 3–6 |

## Coverage

| Spec item | Tasks |
|---|---|
| AC-01–AC-07 | T006, T007, T008 |
| AC-08, AC-09 | T009, T010 |
| AC-10 | T003, T004, T005 |
| AC-11–AC-14 | T012, T013, T016 |
| AC-15 | T014 |
| AC-16 | T015 |
| AC-17 | T002, T004, T008, T011 |
| AC-18 | T018 |
| FR-001 | T001, T003 |
| FR-002–FR-005 | T006, T007 |
| FR-006 | T002, T008 |
| FR-007 | T009, T010 |
| FR-008 | T005 |
| FR-009–FR-011 | T012, T013 |
| FR-012 | T014 |
| FR-013 | T015 |
| FR-014 | T016, T017 |
| SC-001 | T006 |
| SC-002, SC-003 | T013, T015 |
| SC-004 | T011 |

## Added during implementation

| Task | Reason | Date |
|---|---|---|
| T001a | Refresh contentflow-lib/uv.lock with `uv lock` when PyPI is reachable | 2026-11-10 |
