# Tasks — SPEC-20261116-mariofonteles-servicebus-intake-checks: Service Bus intake content checks and optional duplicate detection

**Spec:** [spec.md](spec.md) · **Plan:** [plan.md](plan.md) · **Last updated:** 2026-11-16

Format: `- [ ] T001 [P] [US1] [AC-02] <action> in <path> — verify: <command or check>`
`[P]` = can run in parallel with other `[P]` tasks of the same phase. `[SUPPORT]` = serves the whole work item.

Implementation run: **one run, at most 60 minutes** (Phases 1–7). Library commands run from `<worktree>\contentflow-lib` with `$env:PYTHONPATH='.'; & 'C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe' -m pytest <target> -q` (abbreviated below as `pytest <target>`). Infrastructure commands run from the worktree root.

## Phase 1 — Setup

- [x] T001 [SUPPORT] [FR-008] Add `jsonschema>=4.18.0` to `contentflow-lib/pyproject.toml` `dependencies` and to `contentflow-lib/requirements.txt` (`uv.lock` refresh is a follow-up when PyPI is reachable) — verify: `& '<venv python>' -c "import importlib.metadata as m; print(m.version('jsonschema'))"` prints 4.26.0

## Phase 2 — Foundational (blocks every scenario)

- [x] T002 [P] [AC-07] [AC-08] [AC-13] Write `test_checks_ac07_invalid_json_schema_fails_init` (including a remote `$ref` and a missing local `$ref`; error text must not contain the schema or reference), `test_checks_ac07_json_schema_text_and_env_var`, `test_checks_ac08_invalid_required_fields_fails_init`, `test_checks_ac13_catalog_declares_content_check_settings` in `contentflow-lib/tests/test_azure_service_bus_input.py` — verify: `pytest tests/test_azure_service_bus_input.py -k "checks_ac07 or checks_ac08 or checks_ac13"` fails before T003/T004
- [x] T003 [FR-001] [FR-002] Parse and validate `required_fields` and `json_schema` in `AzureServiceBusInputExecutor.__init__` (`_parse_required_fields`, `_build_schema_validator` with `validator_for` + `check_schema` + `_check_schema_references` (every `$ref`/`$dynamicRef` must resolve inside the schema: `#`, `#/<pointer>`, or a declared anchor — plan D-09); `ValueError` naming the executor and the setting, never the schema content), add constants `_CONTENT_VALIDATION_REASON`, `_MAX_LISTED_FAILURES`, `_MAX_DESCRIPTION_LENGTH` and `_Rejection`, in `contentflow-lib/contentflow/executors/azure_service_bus_input.py` — verify: AC-07 and AC-08 tests of T002 pass
- [x] T004 [P] [FR-008] Add `required_fields` (`type: array`, `ui_component: "input"`) and `json_schema` (`type: object`, `ui_component: "json"`) with title, description, `required: false`, `default: null` to the `azure_service_bus_input` entry, and one sentence on content checks to its description, in `contentflow-lib/executor_catalog.yaml` — verify: AC-13 test of T002 passes

**Checkpoint:** settings parse, fail fast, and are discoverable.

## Phase 3 — Scenario 1: Reject incomplete messages (P1)

### Tests first

- [x] T005 [US1] [AC-01] [AC-02] [AC-04] [AC-05] [AC-06] [AC-09] [AC-10] [AC-11] [AC-12] Write `test_checks_ac01_missing_required_field_is_dead_lettered`, `test_checks_ac02_empty_required_field_is_dead_lettered` (parametrized), `test_checks_ac02_zero_and_false_are_present`, `test_checks_ac04_valid_message_content_unchanged`, `test_checks_ac05_no_settings_no_checks`, `test_checks_ac06_abandon_when_dead_lettering_disabled`, `test_checks_ac09_no_values_in_description_or_logs` (sentinel value, `caplog` at DEBUG), `test_checks_ac10_description_is_bounded`, `test_checks_ac11_non_json_body_fails_checks`, `test_checks_ac11_require_json_body_keeps_invalid_message`, `test_checks_ac11_invalid_utf8_keeps_invalid_message`, `test_checks_ac12_peek_skips_failing_message` (also asserts `receive_messages` and every settlement method are not awaited) in `contentflow-lib/tests/test_azure_service_bus_input.py` — verify: new tests fail for the missing behavior; AC-05 and AC-11 (`require_json_body`, invalid UTF-8) tests may already pass

### Implementation

- [x] T006 [US1] [FR-001] [FR-003] [FR-004] [FR-005] [FR-006] [FR-007] Implement `_check_content` (required paths, object keys only, empty rule; non-JSON body entry), `_describe_failures` (order, de-duplication, 10 entries, `(+N more)`, 4,096-character cap), the call in `_map_message` after parsing and the `require_json_body` check and before blob reference resolution (track `is_json`), and `_reject_message` accepting `str` or `_Rejection`; update the class docstring, in `contentflow-lib/contentflow/executors/azure_service_bus_input.py` — verify: `pytest tests/test_azure_service_bus_input.py` all pass (new and existing)

**Checkpoint:** Scenario 1 passes on its own; existing input tests unchanged.

## Phase 4 — Scenario 2: JSON schema validation (P2)

- [x] T007 [US2] [AC-03] [AC-09] Write `test_checks_ac03_schema_violation_is_dead_lettered` (asserts `/severity`, `#/properties/severity/enum`, value and enum members absent), `test_checks_ac03_schema_required_names_missing_property`, and `test_checks_ac09_no_keys_in_description_or_logs` (sentinel as an undeclared key failing `additionalProperties` → reported as `*`, absent from description and every log record; a declared name with `/` or `~` reported as `~1`/`~0`) in `contentflow-lib/tests/test_azure_service_bus_input.py`; extend `test_checks_ac04_valid_message_content_unchanged` and `test_checks_ac09_no_values_in_description_or_logs` with a schema if T005 did not — verify: fail before T008
- [x] T008 [US2] [FR-002] [FR-005] Add schema validation to `_check_content` (`iter_errors`; instance pointer from `absolute_path` masked against `absolute_schema_path` — keep array indexes and names that follow a `properties` keyword, replace other segments with `*`; schema pointer from `absolute_schema_path`; RFC 6901 escaping of all segments; one entry per missing property for `required`; never `error.message`; schema entries sorted after required-field entries) in `contentflow-lib/contentflow/executors/azure_service_bus_input.py` — verify: `pytest tests/test_azure_service_bus_input.py` all pass

**Checkpoint:** library complete.

## Phase 5 — Scenario 3: Duplicate detection in Bicep (P2)

- [x] T009 [US3] [FR-009] [AC-14] [AC-15] Add parameters `requiresDuplicateDetection` (default `false`) and `duplicateDetectionHistoryTimeWindow` (default `'PT10M'`), variable `duplicateDetectionProperties` (empty object when disabled), and `union(...)` on both queue objects in `infra/bicep/modules/service-bus.bicep` — verify: `az bicep build --file infra/bicep/modules/service-bus.bicep --stdout` succeeds; compiled `duplicateDetectionProperties` is `if(parameters('requiresDuplicateDetection'), ..., createObject())` and both queues use it
- [x] T010 [US3] [FR-009] [FR-010] [AC-14] [AC-15] [AC-16] Add `serviceBusRequiresDuplicateDetection bool = false` and `serviceBusDuplicateDetectionWindow string = 'PT10M'` (descriptions with range and creation-time limitation) and pass them to `module serviceBus` in `infra/bicep/main.bicep`; map `${SERVICE_BUS_DUPLICATE_DETECTION=false}` and `${SERVICE_BUS_DUPLICATE_DETECTION_WINDOW=PT10M}` in `infra/bicep/main.parameters.json` — verify: `az bicep build --file infra/bicep/main.bicep --stdout > $null` exit 0; `az bicep lint --file infra/bicep/main.bicep` no new warnings; `ConvertFrom-Json` on the parameters file; no `output` in `main.bicep` named `SERVICE_BUS_DUPLICATE_DETECTION` or `SERVICE_BUS_DUPLICATE_DETECTION_WINDOW`

## Phase 6 — Scenario 4: Terraform parity (P3)

- [x] T011 [P] [US4] [FR-011] [AC-17] Add variables `requires_duplicate_detection` (bool, default `false`, replacement warning) and `duplicate_detection_history_time_window` (default `"PT10M"`, regex + range validation 20 s–7 days) in `infra/terraform/modules/service-bus/variables.tf`; set `requires_duplicate_detection` and `duplicate_detection_history_time_window = var.requires_duplicate_detection ? var.duplicate_detection_history_time_window : null` on `azurerm_servicebus_queue.input` and `.output` in `infra/terraform/modules/service-bus/main.tf` — verify: `terraform -chdir=infra/terraform/modules/service-bus fmt -check -recursive`, `init -backend=false -input=false`, `validate` exit 0; remove `.terraform/`

**Checkpoint:** infrastructure validates.

## Phase 7 — Polish and cross-cutting

- [x] T012 [P] [SUPPORT] [FR-012] [AC-18] Document the two azd variables (accepted values `true`/`false` for `SERVICE_BUS_DUPLICATE_DETECTION`), a "Duplicate detection (optional)" subsection (creation-time only with recreate-or-rename procedure, `MessageId` business key, Basic tier unsupported, window and throughput, Learn links), content checks and the `ContentValidationFailed` reason in "Message producers and consumers", and the updated "Delivery guarantee" sentence in `infra/README.md` — verify: review against AC-18
- [x] T013 [P] [SUPPORT] [FR-012] [AC-18] Document content checks (settings, example, description format without values) and a duplicate-detection note in `contentflow-lib/samples/45-service-bus-connector/README.md` (optional commented `required_fields` in `service_bus_config.yaml`); document the two Terraform inputs, the replacement warning, and the limitations in `infra/terraform/modules/service-bus/README.md` — verify: review against AC-18; YAML still parses if edited
- [x] T014 [SUPPORT] [AC-19] Search the repository (tree and this work item folder) for customer-, tenant-, or engagement-specific names with the term list kept outside the repository — verify: no matches
- [x] T015 [SUPPORT] [SC-004] Run the validation plan (plan section 6), including `pytest tests` and the infrastructure checks, and fill the AC evidence table in `plan.md` (AC-14/AC-15: compiled-template evidence; live deployment check, including `azd provision --preview`, stays pending for the integration-test session) — verify: all pass except the known `tests/test_csv_extractor.py::test_tsv_delimiter`

## Phase 8 — SCR-SPEC-20261116-mariofonteles-servicebus-intake-checks-1: duplicate detection on by default

- [x] T016 [US3] [US4] [FR-009] [FR-010] [FR-011] [AC-14] [AC-15] [AC-16] [AC-17] [AC-18] Make duplicate detection on by default (spec revision 2): `serviceBusRequiresDuplicateDetection` default `true` in `infra/bicep/main.bicep` and `requiresDuplicateDetection` default `true` in `infra/bicep/modules/service-bus.bicep` (descriptions say "on by default" and keep the error 40000 note); `${SERVICE_BUS_DUPLICATE_DETECTION=true}` in `infra/bicep/main.parameters.json` (window stays `PT10M`); `requires_duplicate_detection` default `true` (keep `nullable = false`, description updated) in `infra/terraform/modules/service-bus/variables.tf`; update `infra/README.md`, `infra/terraform/modules/service-bus/README.md`, and `contentflow-lib/samples/45-service-bus-connector/README.md` plus the YAML comment (on by default, how to turn it off, upgrade note for queues created without it: set the value to `false` or recreate the queues, otherwise error 40000; producers must set `MessageId` to a business key for it to have effect); add decision D-11 and update the AC-14 to AC-18 matrix and evidence rows in `plan.md` — verify: `az bicep build --file infra/bicep/main.bicep --stdout` exit 0 and `az bicep lint` no new warnings; compiled default case (no env value) → both queues carry `requiresDuplicateDetection` true and the window, explicit `false` → queue objects identical to the pre-feature shape; Terraform `fmt -check`, `init -backend=false`, `validate` exit 0 (remove `.terraform/` and the lock file); `pytest tests` unchanged (122 passed, 1 known failure)

## Dependencies

| Task or phase | Depends on |
|---|---|
| T002–T004 | T001 |
| Phase 3 | Phase 2 |
| Phase 4 | T006 (shares `_check_content` and `_describe_failures`) |
| Phase 5, Phase 6 | none (independent of the library; may run in parallel with Phases 2–4) |
| T012, T013 | T006, T008, T010, T011 (document the final names) |
| T014, T015 | all other tasks |
| T016 | T009, T010, T011, T012, T013 (changes their defaults and wording) |

## Coverage

| Spec item | Tasks |
|---|---|
| AC-01, AC-02, AC-04, AC-05, AC-06, AC-10, AC-11, AC-12 | T005, T006 |
| AC-09 | T005, T006, T007, T008 |
| AC-03 | T007, T008 |
| AC-07, AC-08 | T002, T003 |
| AC-13 | T002, T004 |
| AC-14, AC-15 | T009, T010, T016 |
| AC-16 | T010, T016 |
| AC-17 | T011, T016 |
| AC-18 | T012, T013, T016 |
| AC-19 | T014 |
| FR-001 | T003, T006 |
| FR-002 | T003, T008 |
| FR-003, FR-004, FR-006, FR-007 | T006 |
| FR-005 | T006, T008 |
| FR-008 | T001, T004 |
| FR-009 | T009, T010, T016 |
| FR-010 | T010, T016 |
| FR-011 | T011, T016 |
| FR-012 | T012, T013 |
| SC-001 | T005, T007 |
| SC-002 | T005 (AC-09 test) |
| SC-003 | T009 |
| SC-004 | T015 |
| SC-005 | T005 (AC-10 test) |

## Added during implementation

| Task | Reason | Date |
|---|---|---|
| T016 | SCR-SPEC-20261116-mariofonteles-servicebus-intake-checks-1 accepted by the repository owner: duplicate detection on by default (spec revision 2) | 2026-11-16 |
