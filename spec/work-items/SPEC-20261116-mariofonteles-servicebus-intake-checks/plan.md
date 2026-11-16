# Plan — SPEC-20261116-mariofonteles-servicebus-intake-checks: Service Bus intake content checks and optional duplicate detection

**Spec:** [spec.md](spec.md) (status Ready, revision 2, last updated 2026-11-16) · **Feature:** none
**Engineer:** mariofonteles · **Agent:** FAF-Execution-Conductor (implementation by FAF-Developer-Agent)
**Branch / worktree:** feature/servicebus-connector · `C:\Users\mfontelesjr\Documents\projects\contentflow-wt\servicebus-connector`
**Status:** Approved (2026-11-16, same instruction; pre-implementation analysis: no CRITICAL after fixes)
**Created:** 2026-11-16 · **Last updated:** 2026-11-16

---

## 1. Objective and scope

Add two capabilities to the Service Bus connector delivered by SPEC-20261110-mariofonteles-servicebus-connector: opt-in content checks (`required_fields`, `json_schema`) in `AzureServiceBusInputExecutor` that dead-letter semantically invalid messages with reason `ContentValidationFailed`, and a duplicate-detection setting on the deployed input and output queues in Bicep (with azd mapping) and Terraform that is **on by default** since spec revision 2 (SCR-SPEC-20261116-mariofonteles-servicebus-intake-checks-1, decision D-11) and can be turned off, with documentation.

- **In scope:** FR-001 to FR-012.
- **Out of scope:** sessions, partitioned queues, changing existing defaults, ContentFlow-side de-duplication, content checks in the output executor, migrating existing queues, live deployment tests (spec section 7).

## 2. Constitution check

| Principle | How this work item complies | Before design | After design |
|---|---|---|---|
| I. Spec first | Every task maps to an AC, FR, or SC, or is `[SUPPORT]` | Pass | Pass |
| II. Reusable, solution-agnostic | Generic examples only (`incident.id`, `severity`); AC-19 repository search covers code, docs, samples, and this folder | Pass | Pass |
| III. Existing extension points | No new executor: two settings added to the existing `azure_service_bus_input` catalog entry with full `settings_schema` fields; `json_schema` resolves `${ENV_VAR}` through `get_setting`; no base-class change | Pass | Pass |
| IV. Identity and secure defaults | No new identity, role, endpoint, or secret; dead-letter descriptions and logs carry paths only, never values (FR-005, AC-09) | Pass | Pass |
| V. Optional components | The connector itself stays opt-in (`ENABLE_SERVICE_BUS`, unchanged); duplicate detection is a property of its queues and, since SCR-…-1 (D-11), is **on by default** when the connector is enabled: read by azd from `SERVICE_BUS_DUPLICATE_DETECTION` (no prompt, default `true`), controlled by a deployment parameter, and it leaves the queue properties unchanged when turned off (AC-14). It is mode-independent (queue property; Standard and Premium both support it). Fail-fast and AILZ helper discovery: N/A — no new mode prerequisite or private DNS zone, so `infra/scripts/get-ailz-resources.sh` is unchanged | Pass | Pass |
| VI. Reliable messaging | Semantically invalid input is isolated with a specific reason (`ContentValidationFailed`); valid messages keep the complete-after-hand-off model; abandon path unchanged when dead-lettering is disabled | Pass | Pass |
| VII. Repository test standard | pytest unit tests added to `contentflow-lib/tests/test_azure_service_bus_input.py` (mocks, `pytest-asyncio`); Bicep build/lint; Terraform fmt/validate; no new test framework or type (no `terraform test`) | Pass | Pass |

### Complexity and deviations

| Deviation (SHOULD only) | Why it is needed | Simpler alternative rejected because | Decision |
|---|---|---|---|
| None | — | — | — |

## 3. Research and decisions

| Unknown | Decision | Basis | Details |
|---|---|---|---|
| Effect of omitting vs passing `false` on existing queues (Bicep) | **Omit** the two properties when disabled (D-01) | Documented in the module: AVM `avm/res/service-bus/namespace:0.17.1` (cached `main.json`) passes `tryGet(queue, 'requiresDuplicateDetection')` / `tryGet(queue, 'duplicateDetectionHistoryTimeWindow')` to the queue child module, whose parameters default to `false` and `'PT10M'`, and the `Microsoft.ServiceBus/namespaces/queues@2024-01-01` resource always sends both | Today's queues are therefore already deployed with `requiresDuplicateDetection: false` and `duplicateDetectionHistoryTimeWindow: 'PT10M'`; omitting sends the same values (unchanged), and explicit `false` would too. Omitting additionally prevents a window value set without the flag from changing existing queues |
| Enabling on an existing queue | Not supported by the platform; document recreate-or-rename | Documented: Microsoft Learn "Enable duplicate message detection" — "You can't enable or disable duplicate detection after the queue or topic is created"; the window can be changed later only when detection was enabled at creation | Exact ARM outcome for a PUT that flips the flag: **fails** with Bad Request, sub code 40000 (Learn, "Azure Service Bus Resource Manager exceptions"; risk R-02 closed) |
| Terraform behavior on change | `requires_duplicate_detection` is ForceNew in `azurerm_servicebus_queue`: changing it replaces (deletes and recreates) the queue, losing its messages | Documented: azurerm provider docs, `servicebus_queue` arguments | Documented in both READMEs as a warning (R-03) |
| Window range | 20 seconds to 7 days, default `PT10M` | Documented (Learn: default 10 minutes, max 7 days) plus the owner brief (minimum 20 seconds) | Terraform validates format and range (D-04); Bicep documents it and relies on the resource provider |
| Basic tier | Not supported; the module only allows `Standard` or `Premium` (`@allowed` in `modules/service-bus.bicep`, validation in Terraform `sku`) | Documented (Learn) | No change needed; documented |
| Dead-letter description limit | At most 10 failures + omitted count, hard cap 4,096 characters (D-02) | Documented quota: 32 KB per message property, 64 KB cumulative header (Learn "Service Bus quotas"); 4,096 is a conservative inference leaving headroom | Constant `_MAX_DESCRIPTION_LENGTH = 4096`, `_MAX_LISTED_FAILURES = 10` |
| Schema error text | Never use `ValidationError.message` (embeds instance values and enumerations); build entries from `error.absolute_path` and `error.absolute_schema_path` (D-03), masking every instance segment that is neither a schema-declared property name nor an array index as `*` and escaping segments per RFC 6901 (D-10, F-02) | Library behavior (jsonschema 4.26.0 installed in the integration venv) | For `required` errors, append each missing property name (taken from `error.validator_value`, a schema value) to the masked instance pointer |
| Validator selection | `jsonschema.validators.validator_for(schema)` (honors `$schema`, else latest draft), `check_schema` at init; no format checker; no remote retrieval | Library documentation and installed version | `SchemaError` → `ValueError` at init (AC-07). Every `$ref` must resolve inside the schema itself, checked at init (D-09, F-03) |
| azd bool and string inputs | `${SERVICE_BUS_DUPLICATE_DETECTION=true}` (default `true` since SCR-…-1; accepted values `true` or `false`, documented — F-06) and `${SERVICE_BUS_DUPLICATE_DETECTION_WINDOW=PT10M}`; parameters have defaults, so azd does not prompt | Inference from the existing mapping `enableServiceBus` → `${ENABLE_SERVICE_BUS}` (azd converts the substituted text to the parameter type) | R-04 |
| azd name collisions | Inputs `SERVICE_BUS_DUPLICATE_DETECTION*`; no new outputs (D-05) | Reference DEC "servicebus-azd-queue-inputs" (inputs must never equal output names) | Existing outputs: `SERVICE_BUS_ENABLED`, `SERVICE_BUS_NAMESPACE_NAME`, `SERVICE_BUS_FULLY_QUALIFIED_NAMESPACE`, `SERVICE_BUS_INPUT_QUEUE_NAME`, `SERVICE_BUS_OUTPUT_QUEUE_NAME` |
| Dependency | Add `jsonschema>=4.18.0` (first version with the `referencing` library; no implicit remote retrieval) to `contentflow-lib/pyproject.toml` and `contentflow-lib/requirements.txt`; refresh `uv.lock` when PyPI is reachable (follow-up as in the reference T001a) | Installed 4.26.0 satisfies it | — |

## 4. Design

### 4.1 Contracts (first)

| Contract | File | Change | Producers | Consumers | Backward compatible? |
|---|---|---|---|---|---|
| Setting `required_fields` (`type: array`, `ui_component: "input"`, default `null`): list of dotted paths, or comma-separated text | `contentflow-lib/executor_catalog.yaml` (`azure_service_bus_input`), `azure_service_bus_input.py` | new | pipeline builders | input executor | Yes (absent = no check) |
| Setting `json_schema` (`type: object`, `ui_component: "json"`, default `null`): object or JSON text, `${ENV_VAR}` supported (whole value) | same | new | pipeline builders | input executor | Yes |
| Dead-letter reason `ContentValidationFailed` with description `Content validation failed: <entry>; <entry>; ... (+N more)` | `azure_service_bus_input.py` | new | input executor | operators reading dead-letter queues | Yes (existing `InvalidMessage` unchanged) |
| Bicep parameters `serviceBusRequiresDuplicateDetection bool = true` (SCR-…-1; was `false`), `serviceBusDuplicateDetectionWindow string = 'PT10M'` | `infra/bicep/main.bicep` | new | operator | `modules/service-bus.bicep` | Yes for new deployments; queues created without detection need the value `false` (D-11) |
| Module parameters `requiresDuplicateDetection bool = true` (SCR-…-1; was `false`), `duplicateDetectionHistoryTimeWindow string = 'PT10M'` | `infra/bicep/modules/service-bus.bicep` | new | `main.bicep` | AVM queues | Same |
| azd inputs `SERVICE_BUS_DUPLICATE_DETECTION` (default `true`, SCR-…-1), `SERVICE_BUS_DUPLICATE_DETECTION_WINDOW` (default `PT10M`) | `infra/bicep/main.parameters.json` | new | operator | `main.bicep` | Same; no new outputs |
| Terraform variables `requires_duplicate_detection` (bool, default `true`, SCR-…-1; `nullable = false`), `duplicate_detection_history_time_window` (string, default `"PT10M"`, validated) | `infra/terraform/modules/service-bus/variables.tf`, `main.tf` | new | platform teams | `azurerm_servicebus_queue.input`/`.output` | Same (Terraform replaces queues created without detection unless the value is `false`) |

Description entry formats (no values, ever):

- Required field: `missing or empty: incident.id` (dotted path exactly as configured).
- Schema failure: `<instance pointer> [<schema pointer>]`, for example `/severity [#/properties/severity/enum]`; root is `/`; `required` failures name the missing property: `/incident/id [#/properties/incident/required]`.
- Instance pointer masking (F-02, D-10): walk `error.absolute_path` together with `error.absolute_schema_path` (consumed in order). An integer segment (array index) is kept. A string segment is kept only when the schema path contains the keyword `properties` followed by that same name at the matching step; any other segment (reached through `additionalProperties`, `patternProperties`, `unevaluatedProperties`, `propertyNames`, `dependentSchemas`, and similar) becomes `*`. Example: a failure under an undeclared key is reported as `/attributes/* [#/properties/attributes/additionalProperties/type]`.
- Escaping: every instance and schema pointer segment is escaped per RFC 6901 (`~` → `~0`, then `/` → `~1`) before joining.
- Body not JSON: `message body is not a JSON document`.
- Order: required-field failures in configured order, then schema failures sorted by instance pointer then schema pointer (deterministic); duplicates removed; first 10 listed, then `(+N more)`; whole description truncated to 4,096 characters (ending with `...` when cut).

### 4.2 Data model

No persisted entity or content field changes. Valid messages produce exactly the content produced today (FR-006): no validation metadata is added to `data["service_bus"]`.

### 4.3 Approach

**Library — `contentflow-lib/contentflow/executors/azure_service_bus_input.py`.**

- Constants: `_CONTENT_VALIDATION_REASON = "ContentValidationFailed"`, `_MAX_LISTED_FAILURES = 10`, `_MAX_DESCRIPTION_LENGTH = 4096`. A small `_Rejection(NamedTuple)` with `reason` and `description`.
- `__init__` (after the existing mapping settings): `self.required_fields = self._parse_required_fields(self.get_setting("required_fields", default=None))` → `List[List[str]]` (each path split on `.`); accepts `None`, a list of strings, or comma-separated text; raises `ValueError(f"{self.id}: required_fields must be ...")` for other types, empty entries, or empty segments (AC-08). `self._schema_validator = self._build_schema_validator(self.get_setting("json_schema", default=None))`: `None` → no schema; `str` → `json.loads` (error → `ValueError` naming `json_schema`); result must be a `dict`; `cls = jsonschema.validators.validator_for(schema)`; `cls.check_schema(schema)` (`jsonschema.exceptions.SchemaError` → `ValueError(f"{self.id}: json_schema is not a valid JSON schema ({'/'.join(map(str, e.schema_path)) or 'root'})")`); `self._check_schema_references(schema)` (F-03, D-09): collect every `$ref` and `$dynamicRef` string in the schema (recursively through objects and arrays); each must be a fragment reference that resolves inside the schema itself — `#` or `#/<JSON pointer>` resolved by walking the schema (RFC 6901 unescaping), or `#<anchor>` matching an `$anchor`/`$dynamicAnchor` declared in the schema; anything else (remote or relative URI, missing pointer target, unknown anchor) → `ValueError(f"{self.id}: json_schema contains a $ref that cannot be resolved inside the schema")` without the reference value or schema content; return `cls(schema)` (AC-07). `self._content_checks_enabled = bool(self.required_fields or self._schema_validator)`.
- `_map_message`: after the existing UTF-8 read (an invalid UTF-8 body keeps returning the existing `InvalidMessage` problem before any content check — F-04, FR-006) and JSON parse (and the existing `require_json_body` rejection, which keeps precedence), and before blob reference resolution: `if self._content_checks_enabled:` compute `failures = self._check_content(parsed, is_json)`; when non-empty return `(None, _Rejection(_CONTENT_VALIDATION_REASON, self._describe_failures(failures)))`. Track `is_json` with a local flag set when `json.loads` succeeds (a JSON string body is still JSON).
- `_check_content(parsed, is_json) -> List[str]`: if not `is_json` → `["message body is not a JSON document"]`; for each required path, walk object keys only (non-dict or missing key → missing); empty = `None`, `str` with `strip() == ""`, empty `list`/`dict`; then, if a schema validator exists, `for error in validator.iter_errors(parsed)` build pointer entries as in 4.1 (masked instance pointer from `error.absolute_path` checked against `error.absolute_schema_path`, escaped schema pointer `"#/" + "/".join(escape(p) for p in error.absolute_schema_path)`; for `error.validator == "required"` emit one entry per name in `error.validator_value` that is absent from `error.instance` when the instance is a dict). Never read `error.message`.
- `_describe_failures(failures) -> str`: de-duplicate preserving order, sort the schema part as in 4.1, join the first 10 with `"; "`, append `" (+N more)"`, prefix `"Content validation failed: "`, cap at 4,096 characters.
- `_reject_message(message, problem)`: accept `str` (reason `InvalidMessage`, unchanged behavior) or `_Rejection` (its reason and description). The dead-letter vs abandon branch is unchanged (AC-06). The existing warning log line stays (`message_id`, `sequence_number`, source, description): the description holds paths only, so the log stays value-free (AC-09).
- `process_input` (peek): unchanged loop; a `_Rejection` is skipped like today's invalid messages, debug log with the description only (AC-12).
- Update the class docstring with the two settings and the new reason.

**Catalog — `contentflow-lib/executor_catalog.yaml`.** Add after `dead_letter_invalid_messages` (or after `require_json_body`): `required_fields` (`type: array`, title "Required Fields", description naming dotted paths, non-empty rule, dead-letter reason; `placeholder: "incident.id, severity"`; `required: false`; `default: null`; `ui_component: "input"`) and `json_schema` (`type: object`, title "JSON Schema", description: object or JSON text or `${ENV_VAR}`, validated at start, violations dead-lettered with `ContentValidationFailed`; `default: null`; `ui_component: "json"`). Extend the entry `description` with one sentence on content checks.

**Dependency.** `jsonschema>=4.18.0` in `contentflow-lib/pyproject.toml` `dependencies` and `contentflow-lib/requirements.txt`; `uv.lock` refresh is a follow-up when PyPI is reachable.

**Bicep — `infra/bicep/modules/service-bus.bicep`.**

```bicep
@description('Create the queues with duplicate detection (on by default). Can only be set when a queue is created.')
param requiresDuplicateDetection bool = true

@description('Duplicate detection history window (ISO 8601 duration, 20 seconds to 7 days). Used only when requiresDuplicateDetection is true.')
param duplicateDetectionHistoryTimeWindow string = 'PT10M'

// Omitted when turned off: the AVM queue module then sends its defaults (false, PT10M), the same values as before this option
var duplicateDetectionProperties = requiresDuplicateDetection ? {
  requiresDuplicateDetection: true
  duplicateDetectionHistoryTimeWindow: duplicateDetectionHistoryTimeWindow
} : {}
```

Each queue object becomes `union({ name: ..., lockDuration: ..., maxDeliveryCount: ..., deadLetteringOnMessageExpiration: true }, duplicateDetectionProperties)`.

**Bicep — `infra/bicep/main.bicep`.** In the `SERVICE BUS CONNECTOR (OPTIONAL)` parameter block: `serviceBusRequiresDuplicateDetection bool = true` (SCR-…-1) and `serviceBusDuplicateDetectionWindow string = 'PT10M'` with `@description` stating that it is on by default, the creation-time limitation (error 40000), and the range. Pass them to `module serviceBus` as `requiresDuplicateDetection` and `duplicateDetectionHistoryTimeWindow`. No new outputs, no app settings, no change to fail-fast checks. `main.json` is not regenerated (reference DEC "servicebus-mainjson").

**azd — `infra/bicep/main.parameters.json`.** `"serviceBusRequiresDuplicateDetection": { "value": "${SERVICE_BUS_DUPLICATE_DETECTION=true}" }` (SCR-…-1), `"serviceBusDuplicateDetectionWindow": { "value": "${SERVICE_BUS_DUPLICATE_DETECTION_WINDOW=PT10M}" }`.

**Terraform — `infra/terraform/modules/service-bus`.**

- `variables.tf`: `requires_duplicate_detection` (`bool`, default `true` since SCR-…-1, `nullable = false`, description says it is on by default and warns that changing it replaces existing queues); `duplicate_detection_history_time_window` (`string`, default `"PT10M"`) with a `validation` block that accepts `^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$` (at least one component) and computes total seconds with `regex` + `try`/`coalesce`, requiring 20 ≤ seconds ≤ 604800; error message names the variable and the range. Only the variable itself is referenced (works with Terraform ≥ 1.6 as pinned in `versions.tf`).
- `main.tf`: in `azurerm_servicebus_queue.input` and `.output`: `requires_duplicate_detection = var.requires_duplicate_detection` and `duplicate_detection_history_time_window = var.requires_duplicate_detection ? var.duplicate_detection_history_time_window : null` (null keeps the provider default `PT10M`, so a plan with detection turned off shows no change).
- No new outputs.

**Documentation.**

- `infra/README.md`, section "Optional: Azure Service Bus connector": two rows in "Optional variables" (`SERVICE_BUS_DUPLICATE_DETECTION` → `serviceBusRequiresDuplicateDetection`, default `true` (SCR-…-1), accepted values `true` or `false`; `SERVICE_BUS_DUPLICATE_DETECTION_WINDOW` → `serviceBusDuplicateDetectionWindow`, default `PT10M`); the subsection "Duplicate detection" states that it is on by default and how to turn it off, the upgrade note for queues created without it (set `false` or recreate the queues, otherwise error 40000), set before the first `azd up` that creates the queues, cannot be changed afterwards (recreate the queues or set new `SERVICE_BUS_INPUT_QUEUE`/`SERVICE_BUS_OUTPUT_QUEUE` names), producers must set `MessageId` to a business key for it to have effect (for example the event identifier), the output executor's deterministic `message_id_template` already does, Basic tier unsupported (the module deploys Standard or Premium), the window keeps a history that reduces throughput — keep it as short as the producers' retry horizon, link to Microsoft Learn "Enable duplicate message detection" and "Duplicate detection". Update "Message producers and consumers" with `required_fields`/`json_schema` and reason `ContentValidationFailed`, and "Delivery guarantee" to point to the new option instead of the raw property name.
- `contentflow-lib/samples/45-service-bus-connector/README.md`: "Input message format" adds content checks (settings, example, dead-letter reason and description format, no values); a short "Duplicate detection" note linking to `infra/README.md`. Optionally a commented `required_fields` example in `service_bus_config.yaml`.
- `infra/terraform/modules/service-bus/README.md`: two rows in "Inputs", the ForceNew warning, creation-time limitation, Basic tier, throughput.

### 4.4 Behavior and error handling summary

| Situation | Result |
|---|---|
| No `required_fields`, no `json_schema` | Exactly today's behavior (AC-05) |
| Checks pass | Content identical to today; complete after hand-off (AC-04) |
| Checks fail, `dead_letter_invalid_messages: true` | `dead_letter_message(message, reason="ContentValidationFailed", error_description=<paths only>)`; no content yielded (AC-01–AC-03) |
| Checks fail, `dead_letter_invalid_messages: false` | `abandon_message(message)` (AC-06) |
| Body not JSON, checks configured, `require_json_body: false` | `ContentValidationFailed`, "message body is not a JSON document" (AC-11) |
| Body not JSON, `require_json_body: true` | `InvalidMessage` as today (AC-11) |
| Settlement of a rejected message fails | Warning with `message_id`/`sequence_number` and exception type; redelivered (unchanged) |
| Invalid `json_schema` (including a `$ref` not resolvable inside the schema) / `required_fields` | `ValueError` at `__init__` naming the executor and the setting, without the schema content (AC-07, AC-08) |
| Body not valid UTF-8 (checks configured or not) | `InvalidMessage` as today (F-04, FR-006) |
| Peek (in-process) | Failing messages skipped, debug log with description (AC-12) |

**Logging rules.** Log only executor ID, `message_id`, `sequence_number`, source label, reason, and the masked, path-only description; never the body, field values, message keys not declared by the schema, the schema's allowed values, or `ValidationError.message`.

### 4.5 Files to change

| Path | Change |
|---|---|
| `contentflow-lib/contentflow/executors/azure_service_bus_input.py` | settings, checks, rejection reason |
| `contentflow-lib/executor_catalog.yaml` | two settings in `azure_service_bus_input` |
| `contentflow-lib/pyproject.toml`, `contentflow-lib/requirements.txt` | `jsonschema>=4.18.0` |
| `contentflow-lib/tests/test_azure_service_bus_input.py` | new tests (section 5) |
| `infra/bicep/modules/service-bus.bicep` | two parameters, conditional queue properties |
| `infra/bicep/main.bicep` | two parameters, module arguments |
| `infra/bicep/main.parameters.json` | two azd mappings |
| `infra/terraform/modules/service-bus/variables.tf`, `main.tf` | two variables, queue arguments |
| `infra/README.md`, `infra/terraform/modules/service-bus/README.md`, `contentflow-lib/samples/45-service-bus-connector/README.md` (and optionally `service_bus_config.yaml`) | documentation |

Not changed: `infra/scripts/get-ailz-resources.sh` (no new prerequisite), `contentflow-worker`, output executor, connector, `main.json`, `.env.template` (no new app setting).

## 5. AC-to-test matrix

New tests go in `contentflow-lib/tests/test_azure_service_bus_input.py`, reusing `FakeMessage`, `_json_message`, `_make_receiver`, `_make_executor`, `_crawl_all`. They use the prefix `test_checks_acNN_` so they are not confused with the reference work item's `test_acNN_` tests (D-06).

| Spec item | Test (name) or check | Level | File / location | Status |
|---|---|---|---|---|
| AC-01, FR-001, FR-004, SC-001 | `test_checks_ac01_missing_required_field_is_dead_lettered` (asserts reason, description contains `incident.id`, no yielded batch, `complete_message` not awaited) | Unit | test file | Planned |
| AC-02, FR-001 | `test_checks_ac02_empty_required_field_is_dead_lettered` (parametrized: `None`, `""`, `"  "`, `[]`, `{}`) and `test_checks_ac02_zero_and_false_are_present` | Unit | same | Planned |
| AC-03, FR-002, FR-004 | `test_checks_ac03_schema_violation_is_dead_lettered` (asserts `/severity` and `#/properties/severity/enum`, value and enum members absent) and `test_checks_ac03_schema_required_names_missing_property` | Unit | same | Planned |
| AC-04, FR-003, FR-006 | `test_checks_ac04_valid_message_content_unchanged` (same message mapped by an executor with and without checks → equal `data` and identifier; completed after `acknowledge_batch(..., True)`) | Unit | same | Planned |
| AC-05, FR-006 | `test_checks_ac05_no_settings_no_checks` (message lacking the fields is yielded) + existing Service Bus input tests unchanged | Unit | same | Planned |
| AC-06, FR-004 | `test_checks_ac06_abandon_when_dead_lettering_disabled` | Unit | same | Planned |
| AC-07, FR-002 | `test_checks_ac07_invalid_json_schema_fails_init` (parametrized: invalid JSON text, JSON list, `{"type": 5}`, remote `$ref` `https://example.invalid/s.json`, missing local `$ref` `#/$defs/absent`) — `pytest.raises(ValueError, match="json_schema")` and the error text does not contain the schema or reference text; plus `test_checks_ac07_json_schema_text_and_env_var` (valid JSON text with a resolvable local `$ref`, and `${ENV_VAR}` via `monkeypatch.setenv`) | Unit | same | Planned |
| AC-08, FR-001 | `test_checks_ac08_invalid_required_fields_fails_init` (parametrized: `123`, `[""]`, `["a..b"]`, `[1]`) and comma-separated text accepted | Unit | same | Planned |
| AC-09, FR-005, SC-002 | `test_checks_ac09_no_values_in_description_or_logs` (sentinel value in failing and other fields; `caplog` at DEBUG; sentinel absent from description and every record) and `test_checks_ac09_no_keys_in_description_or_logs` (schema with `additionalProperties: {"type": "string"}` under a declared object; the sentinel is the undeclared key holding a non-string value → description shows `*` in its place, sentinel absent from description and every record; a declared property name containing `/` or `~` appears escaped as `~1`/`~0`) | Unit | same | Planned |
| AC-10, FR-005, SC-005 | `test_checks_ac10_description_is_bounded` (50 missing fields → 10 listed, `(+40 more)`, `len <= 4096`; long path names exercise the hard cap) | Unit | same | Planned |
| AC-11, FR-003, FR-006 | `test_checks_ac11_non_json_body_fails_checks`, `test_checks_ac11_require_json_body_keeps_invalid_message`, and `test_checks_ac11_invalid_utf8_keeps_invalid_message` (bytes `b"\xff\xfe"` with checks configured → reason `InvalidMessage`, description unchanged from today) | Unit | same | Planned |
| AC-12, FR-007 | `test_checks_ac12_peek_skips_failing_message` (peek returns only the valid message; `receive_messages`, `complete_message`, `abandon_message`, and `dead_letter_message` not awaited) | Unit | same | Planned |
| AC-13, FR-008 | `test_checks_ac13_catalog_declares_content_check_settings` (`ExecutorRegistry.load_default_catalog()` or YAML load; both keys with `type`, `title`, `description`, `default`) | Unit | same | Planned |
| AC-14, FR-009, SC-003 | `az bicep build --file infra/bicep/modules/service-bus.bicep --stdout` → compiled `variables.duplicateDetectionProperties` is `[if(parameters('requiresDuplicateDetection'), createObject(...), createObject())]` and both queue objects are `union(...)` with it; **explicit `false`** (`SERVICE_BUS_DUPLICATE_DETECTION=false`, module parameter `false`): the queue objects contain no duplicate-detection key, so the AVM defaults (`false`, `PT10M`, verified in the cached AVM 0.17.1 `main.json`) apply as before the feature; compiled from a parameters file with the value `false` and the module's default; `az bicep build`/`lint` of `main.bicep`, no new warnings | Static | `infra/bicep/` | Planned (revision 2) |
| AC-15, FR-009 | Same build; **default case** (no env value, module default): `main.bicep` and the module default to `true`, so the queue objects carry `requiresDuplicateDetection: true` and the `PT10M` window; compiled `main.bicep` passes `serviceBusRequiresDuplicateDetection` and `serviceBusDuplicateDetectionWindow` to the `serviceBus` module; review that the module is shared by both modes. Deployment check (queues created with detection) deferred to the integration-test session | Static (+ deferred environment check) | `infra/bicep/` | Planned (revision 2) |
| AC-16, FR-010 | `main.parameters.json` parsed with `ConvertFrom-Json`; both mappings have defaults (`true` and `PT10M`, no prompt); names compared against `output` names in `main.bicep` (`Select-String '^output SERVICE_BUS_'`) — no equality | Static | `infra/bicep/` | Planned (revision 2) |
| AC-17, FR-011 | `terraform fmt -check -recursive`, `init -backend=false -input=false`, `validate` in the module folder; review of the `validation` expression, the conditional `null` window, and the default `true` with `nullable = false` (scratch plan: default and `null` give `true`, `false` gives `false`) | Static | `infra/terraform/modules/service-bus` | Planned (revision 2) |
| AC-18, FR-012 | Review of the three guides against the AC-18 checklist of revision 2: on by default, accepted values, how to turn it off, upgrade note (error 40000), message ID, tier, throughput, content checks | Manual (documentation) | docs | Planned (revision 2) |
| AC-19, FR-012 | Engagement-term search (`git grep -n -i --untracked -E "<terms kept outside the repository>"`) over the tree, no matches | Static | repository | Planned |
| SC-004 | Full library suite | Unit | `contentflow-lib/tests` | Planned |

## 6. Validation plan

Library commands run from `C:\Users\mfontelesjr\Documents\projects\contentflow-wt\servicebus-connector\contentflow-lib`; infrastructure commands from the worktree root.

| Level | Command | Expected |
|---|---|---|
| Targeted | `$env:PYTHONPATH='.'; & 'C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe' -m pytest tests/test_azure_service_bus_input.py -q` | All pass |
| Library suite | `$env:PYTHONPATH='.'; & 'C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe' -m pytest tests -q` | All pass except the known upstream failure `tests/test_csv_extractor.py::test_tsv_delimiter` |
| Catalog | `& '<venv python>' -c "from contentflow.executors.executor_registry import ExecutorRegistry; ..."` (or the AC-13 test) | Entry loads with both settings |
| Bicep module | `az bicep build --file infra/bicep/modules/service-bus.bicep --stdout` (inspect `duplicateDetectionProperties` and the queue `union`) | Build succeeds |
| Bicep main | `az bicep build --file infra/bicep/main.bicep --stdout > $null`; `az bicep lint --file infra/bicep/main.bicep` | Build exit 0; lint warnings identical to the baseline (8 upstream warnings at the reference validation), none new |
| azd mapping | `Get-Content infra/bicep/main.parameters.json -Raw | ConvertFrom-Json` and the output-name comparison of AC-16 | Valid JSON; no collision |
| Terraform | `terraform -chdir=infra/terraform/modules/service-bus fmt -check -recursive`; `terraform -chdir=infra/terraform/modules/service-bus init -backend=false -input=false`; `terraform -chdir=infra/terraform/modules/service-bus validate`; remove `.terraform/` afterwards (ignored by `infra/terraform/.gitignore`) | All exit 0 |
| Repository | AC-19 search | No matches |
| Environment (deferred) | `azd provision --preview` with `SERVICE_BUS_DUPLICATE_DETECTION` unset (default `true`) on an environment with no queues yet (expect both queues created with detection and the `PT10M` window), then `false` on a new environment (expect queues without detection, as before the feature); on an environment whose queues were created without detection, with the value unset or `true` (expect the documented Bad Request, sub code 40000; confirm the observed message; the upgrade note says to set `false`). Send two messages with the same `MessageId`; one is accepted. Confirm that setting it back to `false` on queues created with detection fails the same way. Terraform `plan` with an out-of-range window, and with a non-normalized window (for example `PT90S`) to confirm whether it shows a permanent difference | Integration-test session |

## 7. Tasks

See [tasks.md](tasks.md).

## 8. Decisions

| # | Decision | Rationale | Status |
|---|---|---|---|
| D-01 | Bicep omits the duplicate-detection properties when disabled (instead of passing explicit `false`) | Verified equivalent for existing queues (AVM defaults `false`/`PT10M` are always sent); omitting also ignores a window set without the flag | Accepted (conductor, 2026-11-16) |
| D-02 | Description: max 10 failures + omitted count, max 4,096 characters | Within the documented 32 KB per-property and 64 KB header quotas with headroom | Accepted (conductor, 2026-11-16) |
| D-03 | Schema failures described by instance and schema pointers only; `ValidationError.message` never used | It embeds instance values and enumerations | Accepted (conductor, 2026-11-16) |
| D-04 | Window range validated in Terraform; Bicep documents it and relies on the resource provider | Bicep has no regex or duration parsing; a partial check would add complexity without full coverage | Accepted (conductor, 2026-11-16) |
| D-05 | No new azd outputs | Keeps outputs unchanged and avoids input/output collisions | Accepted (conductor, 2026-11-16) |
| D-06 | New tests in the existing input test file with prefix `test_checks_acNN_` | Reuses helpers; avoids confusion with the reference work item's AC numbers | Accepted (conductor, 2026-11-16) |
| D-07 | Content checks run before blob reference resolution; `require_json_body` keeps precedence for non-JSON bodies | Matches "after parsing, before content creation"; keeps the existing `InvalidMessage` contract | Accepted (conductor, 2026-11-16) |
| D-08 | Required-field traversal uses object keys only; `0`/`false` are present | Same convention as `blob_reference_field`; numeric falsy values are legitimate data | Accepted (conductor, 2026-11-16) |
| D-09 | `$ref`/`$dynamicRef` must resolve inside the schema (fragment pointer or declared anchor), checked at init without a new dependency; anything else fails creation without echoing the schema (F-03) | Fail fast instead of dead-lettering every message at run time; no remote retrieval | Accepted (conductor, 2026-11-16) |
| D-10 | Reported instance locations keep only schema-declared property names and array indexes, other segments become `*`; all pointer segments escaped per RFC 6901 (F-02) | Message keys can carry content (identifiers, names); descriptions and logs must not | Accepted (conductor, 2026-11-16) |
| D-11 | **SCR-SPEC-20261116-mariofonteles-servicebus-intake-checks-1:** duplicate detection is **on by default** when the connector is enabled: Bicep `serviceBusRequiresDuplicateDetection` and module `requiresDuplicateDetection` default `true`, azd `${SERVICE_BUS_DUPLICATE_DETECTION=true}`, Terraform `requires_duplicate_detection` default `true` (`nullable = false`); the window stays `PT10M`; operators turn it off with `SERVICE_BUS_DUPLICATE_DETECTION=false` / `requires_duplicate_detection = false`, which leaves the queue properties unchanged (D-01 still applies: the properties are omitted when off) | The incident-triage pattern needs it. Safe now because no deployment of the connector exists yet, so no existing queue is affected and nothing changes for anyone who has already deployed. Upgrade note (documented in the three guides): queues created **without** detection must keep the value `false` (set `SERVICE_BUS_DUPLICATE_DETECTION=false` or `requires_duplicate_detection = false`) or be recreated (or renamed), otherwise provisioning fails with Bad Request, sub code 40000 (Terraform would replace the queues); detection only has effect when producers set `MessageId` to a business key | Accepted (repository owner, 2026-11-16, spec revision 2) |

Pending: none blocking. Environment verification (`azd provision --preview` and the other deferred checks of section 6) is scheduled for the integration-test session.

## 9. Mutations requiring authorization

None. No push, no Azure resource change; all validation is local and static.

## 10. Spec Change Requests

| ID | Summary | Decision |
|---|---|---|
| SCR-SPEC-20261116-mariofonteles-servicebus-intake-checks-1 | Duplicate detection on by default in the provisioning step (Bicep, azd defaults, Terraform), 10-minute window default, can be turned off | Accepted by the repository owner on 2026-11-16 (spec revision 2: AC-14 to AC-18, FR-009 to FR-011, sections 9 and 10); implemented in T016, decision D-11 |

## 11. Risks

| ID | Risk | Mitigation |
|---|---|---|
| R-01 | Operators change the duplicate detection setting after the queues exist (including the default now being `true`, so a deployment whose queues were created without detection fails with error 40000) and expect it to apply | Parameter descriptions and all three guides state the on-by-default behavior, the creation-time limitation, the upgrade note (set the value to `false`, or recreate or rename the queues), and the recreate-or-rename procedure. No deployment of the connector exists yet (D-11), so no current environment is affected |
| R-02 | ARM outcome of a PUT that flips `requiresDuplicateDetection` on an existing queue was undocumented (error vs ignored) | **Closed (2026-11-16, fix run).** Documented by Microsoft Learn, "Azure Service Bus Resource Manager exceptions": `Bad Request`, sub code 40000, "The value for the 'requiresDuplicateDetection' property of an existing Queue(or Topic) can't be changed" (duplicate detection must be enabled or disabled at creation; the suggested workaround is a new queue with detection and forwarding from the original queue). So provisioning fails; the guide and the Bicep parameter descriptions say so, in either direction, and give the recovery (revert the azd value, or recreate or rename the queues). The integration-test session only confirms the observed message |
| R-03 | Terraform replaces (deletes and recreates) queues when `requires_duplicate_detection` changes, losing messages | Warning in the variable description and the module README; recommend draining the queue or using new queue names |
| R-04 | azd does not convert `${SERVICE_BUS_DUPLICATE_DETECTION=true}` to a bool | Same mechanism as `${ENABLE_SERVICE_BUS}`, already in use; verified at the first `azd provision` in the integration-test session |
| R-05 | A large or complex schema slows intake | Validator compiled once at init; validation is per message in memory; batch size default 1 |
| R-06 | A schema with a remote or missing `$ref` would dead-letter every message | **Closed (2026-11-16, fix run).** Creation resolves every `$ref`/`$dynamicRef` with jsonschema's own machinery (`referencing`, a registry without retrieval, nested `$id` bases, anchors, pointers inside a resource) and fails with the sanitized `ValueError` when a reference cannot be resolved; the validator uses the same registry, so nothing is fetched at run time. Test `test_checks_ac07_reference_resolution_matches_jsonschema` asserts creation fails exactly when validation would raise a referencing error (10 cases) |
| R-07 | Message keys in descriptions could reveal content | Mitigated: keys not declared by the schema are masked as `*` (D-10, AC-09 key test); remaining names come from configuration (required fields, schema) |
| R-08 | `uv.lock` not refreshed offline | `pyproject.toml` and `requirements.txt` remain the install source; follow-up as in the reference work item |

## 12. Pre-implementation analysis and approval

- **Pre-implementation analysis:** 2026-11-16, independent fresh context — no CRITICAL after fixes. Dispositions (conductor decisions, 2026-11-16): F-02 (HIGH) fixed — masked, RFC 6901-escaped locations (D-10, FR-005, AC-09 key test); F-03 (MEDIUM) fixed — unresolvable `$ref` rejected at init (D-09, FR-002, AC-07 cases); F-04 (MEDIUM) fixed — invalid UTF-8 keeps `InvalidMessage` (FR-006, edge case, AC-11 test); F-05 fixed — AC-12 test asserts `receive_messages` not awaited; F-06 fixed — accepted values `true`/`false` documented, `azd provision --preview` added to the deferred environment check; F-07 accepted as is; F-08 fixed under F-02 — pointer segments containing `/` or `~` escaped per RFC 6901 (`~` → `~0`, `/` → `~1`, D-10); F-09 fixed — T001 reads the version with `importlib.metadata.version("jsonschema")` instead of the deprecated `jsonschema.__version__`; F-10 accepted as is — evidence for AC-14/AC-15 is the compiled-template inspection, live deployment check pending (section 13).
- **Approval:** repository owner's delegate (conductor), 2026-11-16, under DEC-20261116-mariofonteles-scenario-b-autonomous; drafting decisions D-01 to D-08 accepted.

## 13. AC evidence (filled at verification)

| AC | Test | Command | Result |
|---|---|---|---|
| AC-01 … AC-13 | Unit tests of section 5, prefix `test_checks_acNN_` in `contentflow-lib/tests/test_azure_service_bus_input.py`: AC-01 ×3, AC-02 ×7, AC-03 ×4, AC-04 ×2, AC-05 ×1, AC-06 ×1, AC-07 ×23 (init-failure cases including non-string `$schema`, and 10 reference-resolution cases checked against jsonschema's own behavior), AC-08 ×12, AC-09 ×9 (value and key tests, `caplog` at DEBUG), AC-10 ×1 (bounded, `(+10 more)` kept when cut, and the cut without omitted entries), AC-11 ×3, AC-12 ×1, AC-13 ×1 (68 test cases) | Targeted: `$env:PYTHONPATH='.'; <venv python> -m pytest tests/test_azure_service_bus_input.py -q` · library suite: `... -m pytest tests -q` (from `contentflow-lib`) | **Pass.** Targeted: 84 passed (16 existing unchanged + 68 new), exit 0. Library suite: 122 passed, 1 failed (the known upstream `tests/test_csv_extractor.py::test_tsv_delimiter`, also failing on the untouched baseline). Red evidence before implementation: first run T002 tests 22 failed; T005 tests 15 failed, 5 passed (the five the plan predicted); T007/T008 tests 12 failed, 1 passed; fix run (F-01, F-02, F-03) 7 failed before the fixes, 84 passed after |
| AC-14 | **Revision 2 (SCR-…-1): turned off with `false`.** Compiled-template evidence (F-10): `variables.duplicateDetectionProperties` is `if(parameters('requiresDuplicateDetection'), …, createObject())`, both queue objects are `union(…)` with it, and with the flag false the queue objects carry no duplicate-detection key (AVM 0.17.1 defaults `false`/`PT10M` apply as today); `main.bicep` build and lint without new warnings | `az bicep build --file infra/bicep/modules/service-bus.bicep --stdout`; `az bicep build --file infra/bicep/main.bicep --stdout > $null`; `az bicep lint --file infra/bicep/main.bicep` | **Pass (compiled template).** Module build exit 0: `variables.duplicateDetectionProperties` = `[if(parameters('requiresDuplicateDetection'), createObject('requiresDuplicateDetection', true(), 'duplicateDetectionHistoryTimeWindow', parameters('duplicateDetectionHistoryTimeWindow')), createObject())]`; both queues = `[union(createObject('name', …, 'lockDuration', …, 'maxDeliveryCount', …, 'deadLetteringOnMessageExpiration', true()), variables('duplicateDetectionProperties'))]`, so with the flag false each queue object equals today's. Premise D-01 re-confirmed in the compiled AVM template: the namespace module passes `tryGet(queue, 'requiresDuplicateDetection')` and `tryGet(queue, 'duplicateDetectionHistoryTimeWindow')` to the queue module (defaults `false` / `PT10M`, always sent). `main.bicep`: build exit 0; lint exit 0 with 7 warnings, identical to the pre-change baseline after normalizing line numbers (0 new; re-run in the fix run after the description changes: module and main build exit 0, lint exit 0, the same 7 warnings). Line diff of the compiled `main.bicep` before vs. after: only the two new parameters, the two module arguments, the variable, and the `union` wrappers · **Revision 2 (T016), explicit `false` compiled from the real templates** (`main.bicep` compiled to ARM JSON; the azd substitution of `main.parameters.json` simulated with `SERVICE_BUS_DUPLICATE_DETECTION=false` and `SERVICE_BUS_DUPLICATE_DETECTION_WINDOW=PT30S`; the queue expressions evaluated by a small ARM-expression evaluator run from a scratch script, nothing written to the repository): both queue objects are `{"deadLetteringOnMessageExpiration": true, "lockDuration": "PT1M", "maxDeliveryCount": 10, "name": …}`, equal to the objects evaluated from the module compiled at the pre-feature commit (the window value is ignored). Build and lint re-run after the default change: module and `main.bicep` build exit 0, lint exit 0, the same 7 warnings, none new · live deployment check (`azd provision --preview` with `false` on a new environment: queues without detection; on queues created without detection: no change): **pending** (integration-test session) |
| AC-15 | **Revision 2 (SCR-…-1): on by default.** Compiled-template evidence (F-10): `main.bicep` passes both parameters to the `serviceBus` module used in both modes; module adds both properties to both queues when the flag is true | same as AC-14 | **Pass (compiled template).** `main.bicep` passes `requiresDuplicateDetection: serviceBusRequiresDuplicateDetection` and `duplicateDetectionHistoryTimeWindow: serviceBusDuplicateDetectionWindow` to `module serviceBus`, the single module used by both deployment modes (no mode condition); with the flag true the variable above adds both properties to both queues · **Revision 2 (T016), default case (no env value) compiled from the real templates:** the compiled defaults are `serviceBusRequiresDuplicateDetection` = `true` in `main.bicep` and `requiresDuplicateDetection` = `true` in the module; the azd mapping `${SERVICE_BUS_DUPLICATE_DETECTION=true}` with no env value gives `true` and the window `PT10M`, and both queue objects evaluate to `{"deadLetteringOnMessageExpiration": true, "duplicateDetectionHistoryTimeWindow": "PT10M", "lockDuration": "PT1M", "maxDeliveryCount": 10, "name": …, "requiresDuplicateDetection": true}`. With `true` and `PT30S` both queues carry `PT30S`. The module is the single one used by both deployment modes · live deployment check (new queues created with detection and the `PT10M` window; duplicate `MessageId` discarded; on queues created without detection the documented error 40000): **pending** (integration-test session) |
| AC-16 | Static check: `main.parameters.json` parsed with `ConvertFrom-Json`; mapping and output-name comparison | `Get-Content infra/bicep/main.parameters.json -Raw \| ConvertFrom-Json`; `Select-String '^output SERVICE_BUS_' infra/bicep/main.bicep` | **Pass (revision 2).** Valid JSON; `serviceBusRequiresDuplicateDetection` → `${SERVICE_BUS_DUPLICATE_DETECTION=true}` (default `true`, SCR-…-1), `serviceBusDuplicateDetectionWindow` → `${SERVICE_BUS_DUPLICATE_DETECTION_WINDOW=PT10M}` (defaults, no prompt); outputs are `SERVICE_BUS_ENABLED`, `…_NAMESPACE_NAME`, `…_FULLY_QUALIFIED_NAMESPACE`, `…_INPUT_QUEUE_NAME`, `…_OUTPUT_QUEUE_NAME`; no output equals either input name (0 matches); no new output |
| AC-17 | Static checks: formatting, init, validate; the variable validation exercised with a scratch copy of `variables.tf` (deleted afterwards) | `terraform -chdir=infra/terraform/modules/service-bus fmt -check -recursive`; `init -backend=false -input=false`; `validate`; `terraform plan -var duplicate_detection_history_time_window=<value>` over 25 values (fix run) and a scratch config with `requires_duplicate_detection: null` | **Pass.** `fmt -check` exit 0, `init` exit 0, `validate` exit 0 ("configuration is valid"); `.terraform/` and the lock file removed. Validation accepted `PT10M`, `PT20S`, `PT30S`, `PT90S`, `PT1M30S`, `PT1H30M`, `P1D`, `P1DT12H`, `P7D`, `PT168H`, `PT604800S` and rejected `PT19S`, `P7DT1S`, `PT169H`, `PT604801S`, `10 minutes`, `P1M`, `PT`, `P`, `P1DT`, `PT10.5S`, `pt10m`, empty, `PT-5S`, `P0D` (25 of 25 as expected, re-run in the fix run). `requires_duplicate_detection` has `nullable = false` and, since SCR-…-1 (T016), the default `true`: scratch plans (a copy of `variables.tf` in `%TEMP%`, deleted afterwards) give `true` when unset, `true` for `null`, `false` for an explicit `false`, `true` for an explicit `true`; 11 window spot checks as expected again; module `fmt -check`, `init -backend=false`, `validate` exit 0 after the change and `.terraform/` plus the lock file removed. Both queues set `requires_duplicate_detection` and `duplicate_detection_history_time_window = var.requires_duplicate_detection ? var.duplicate_detection_history_time_window : null` (null keeps the provider default). Provider docs confirm `requires_duplicate_detection` forces a new queue; the window does not |
| AC-18 | Documentation review against the AC-18 checklist | Manual review of `infra/README.md`, `contentflow-lib/samples/45-service-bus-connector/README.md`, `infra/terraform/modules/service-bus/README.md` | **Pass.** Accepted values `true`/`false`; creation-time only: changing it on existing queues fails provisioning with Bad Request, sub code 40000, in either direction (Learn, "Azure Service Bus Resource Manager exceptions"), with the recovery (revert the azd value, or recreate or rename the queues) in the infrastructure guide, the sample guide, and both Bicep parameter descriptions (Terraform replaces the queues); message ID as a business key; Basic tier unsupported (Standard or Premium deployed); window affects throughput; normalized window spelling documented in the Terraform guide and variable description; `required_fields`, `json_schema`, and `ContentValidationFailed` described in the infrastructure guide and the sample guide, and in a short paragraph of the Terraform module guide that links to both (fix run, FR-012); the sample guide and the sample YAML comment state that in-process (peek) runs skip failing messages without settling them and that dead-lettering applies to worker runs (fix run). The README example settings were run through the executor and produce the documented description. Learn links return 200. Sample `service_bus_config.yaml` and README YAML blocks parse. **Revision 2 (T016) review:** the infrastructure guide (variables table, "What is deployed", section renamed "Duplicate detection (on by default)", delivery guarantee), the Terraform module guide (inputs, section "Duplicate detection (on by default)", example) and the sample guide plus the sample YAML header comment state that detection is on by default and accepted values `true`/`false`; how to turn it off (`SERVICE_BUS_DUPLICATE_DETECTION=false`, `requires_duplicate_detection = false`); the upgrade note for queues created without it (set the value to `false`, or recreate or rename the queues, otherwise error 40000; Terraform would replace the queues); that producers must set `MessageId` to a business key for it to have effect; Basic tier, creation-time limitation and window throughput. Anchors renamed to `#duplicate-detection-on-by-default` and every link updated (no `duplicate-detection-optional` left) |
| AC-19 | Search of tree (tracked and untracked), branch history (`git log --all -G`), file names, and this work item folder for `<engagement terms>` | `git grep -n -i --untracked -E <engagement terms>`; `git log --all -i -G <engagement terms> --oneline` | **Pass:** 0 matches in each. The term list was not in the brief, so the terms were derived from the names of the workspace the run started in; the conductor should repeat the search with its own list |

### Verification notes (implementation run, 2026-11-16)

| Success criterion | Evidence |
|---|---|
| SC-001, SC-002, SC-005 | AC-01/02/03/06/11, AC-09 (value and key tests with sentinels in description and `caplog` DEBUG records), and AC-10 tests pass |
| SC-003 | AC-14 compiled-template evidence and unchanged lint |
| SC-004 | Library suite: 122 passed, 1 failed (known upstream `test_tsv_delimiter`) |

Observations for review (none changes behavior defined by the spec):

- The schema location of a failure reached through `$ref` is the evaluation path jsonschema reports (for example `#/properties/ref/type` for a `$ref` to `#/$defs/t`), not a pointer into the schema text; it still holds no value.
- The `$ref` check at creation (fix run, replaces the first implementation) resolves references with jsonschema's own machinery: the `referencing` library with a registry that has no retrieval, starting at the root resource, following each `$ref`/`$dynamicRef`, and walking every subschema with the base URI jsonschema would use (nested `$id` resources, anchors, JSON pointers inside a resource). Anything it cannot resolve fails creation with the sanitized `ValueError`; the validator is built with the same registry. It is deliberately a little stricter than run time: a subschema that no message can reach (for example an unused `$defs` entry) is checked too, and a reference to a standard metaschema URL is rejected like any other non-local document.
- Tests beyond the plan's list, all inside AC scope: `test_checks_ac01_non_object_traversal_and_array_body`, `test_checks_ac01_checks_run_before_blob_reference`, `test_checks_ac03_required_fields_are_listed_before_schema_failures`, `test_checks_ac03_local_ref_schema_validates_messages`, `test_checks_ac04_parse_json_body_false_still_checks_parsed_json`, `test_checks_ac08_required_fields_list_and_comma_text`, `test_checks_ac09_no_values_for_schema_failures`. `test_checks_ac04_valid_message_content_unchanged` uses both settings from the start (T005), so T007 needed no extension of it.
- The catalog description of `dead_letter_invalid_messages` now also mentions messages that fail the content checks.
- Not done, as planned: `uv.lock` refresh (follow-up), `main.json` regeneration, live deployment checks (integration-test session).

### Fix run (2026-11-16, after the fresh-context pre-reviews)

| Finding | Disposition |
|---|---|
| Code F-01 (MEDIUM) | Fixed: a `$schema` that is not a string fails creation with the sanitized `ValueError` (`from None`); `validator_for` and `check_schema` are wrapped likewise. AC-07 cases: list, number, object |
| Code F-02 (MEDIUM) | Fixed: references resolved with jsonschema's own machinery (see the observations above); AC-07 reference-resolution test asserts creation fails exactly when validation raises a referencing error; R-06 closed |
| Code F-03 (LOW) | Fixed: the `(+N more)` suffix is built first and kept; only the joined entries are cut with `...`; AC-10 asserts `(+10 more)` for the long-path case and covers the cut without omitted entries |
| Code F-04 (LOW) | Fixed: single space in the catalog description (five spaces had been introduced between two sentences) |
| Infra F-01 (MEDIUM) | Fixed: provisioning fails with Bad Request, sub code 40000 when the value changes on existing queues (either direction); stated in `infra/README.md`, the sample guide, and both Bicep parameter descriptions with the recovery; R-02 closed with the Learn reference. The spec's edge case (the platform "does not change an existing queue's setting") reads softer than the documented behavior; the conductor may align the spec wording |
| Infra F-02 (MEDIUM) | Fixed: content-checks paragraph in the Terraform module guide with links to the infrastructure guide and the sample (FR-012, AC-18) |
| Infra F-03 (LOW) | Fixed: sample guide and sample YAML comment state that in-process (peek) runs skip failing messages without settling them and that dead-lettering applies to worker runs |
| Infra F-04 (LOW) | Fixed: `nullable = false` on `requires_duplicate_detection` (a `null` input falls back to `false`) |
| Infra F-05 (LOW) | Fixed: normalized window spellings documented in the Terraform guide and variable description; confirmation of whether a non-normalized value shows a permanent plan difference added to the deferred environment checks (section 6) |

### SCR-SPEC-20261116-mariofonteles-servicebus-intake-checks-1 run (2026-11-16, T016, spec revision 2)

Duplicate detection is on by default (decision D-11); the library is untouched.

| Item | Result |
|---|---|
| Bicep | `serviceBusRequiresDuplicateDetection` (`main.bicep`) and `requiresDuplicateDetection` (module) default `true`; descriptions say "on by default" and keep the error 40000 note plus the upgrade hint; window stays `PT10M` |
| azd | `main.parameters.json`: `${SERVICE_BUS_DUPLICATE_DETECTION=true}`; window `${SERVICE_BUS_DUPLICATE_DETECTION_WINDOW=PT10M}` |
| Terraform | `requires_duplicate_detection` default `true`, `nullable = false`, description updated (on by default, replacement warning, upgrade note); `main.tf` comment wording |
| Docs | Infrastructure guide, Terraform module guide, sample guide and sample YAML header comment: on by default, how to turn it off, upgrade note (error 40000), `MessageId` as a business key for it to have effect; section anchors renamed to `#duplicate-detection-on-by-default` with all links updated |
| Checks | `az bicep build` (module and main) exit 0; lint exit 0, the same 7 warnings; compiled default and explicit `false` cases evaluated (AC-14, AC-15 rows); Terraform `fmt -check`, `init -backend=false`, `validate` exit 0, artifacts removed; scratch plans for the variable default; library suite 122 passed, 1 known failure |
| Not done | `infra/bicep/main.json` (checked-in compiled template, which has no Service Bus content: it predates the connector) is not regenerated, as before (reference decision "servicebus-mainjson"); live deployment checks stay with the integration-test session (section 6) |

Observation for review: the compiled-case evidence comes from evaluating the compiled ARM expressions of the real templates offline (the queue `union(...)` and the module parameter chain from `main.bicep`), not from a deployment; `azd provision --preview` in the integration-test session remains the check that azd converts `${SERVICE_BUS_DUPLICATE_DETECTION=true}` to a bool (R-04).
