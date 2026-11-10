# Plan — SPEC-20261110-mariofonteles-servicebus-connector: Azure Service Bus connector

**Spec:** [spec.md](spec.md) (status Ready, last updated 2026-11-10) · **Feature:** none
**Engineer:** mariofonteles · **Agent:** FAF-Execution-Conductor (implementation by FAF-Developer-Agent)
**Branch / worktree:** feat/SPEC-20261110-mariofonteles-servicebus-connector · main worktree
**Status:** Done (Definition of Done met; environment checks deferred to the integration-test session)
**Created:** 2026-11-10 · **Last updated:** 2026-11-10
**Revision:** 2 — design corrections from the pre-review analysis (same spec revision; AC-04 and FR-004 were not met by revision 1). Changes: sections 4.1, 4.2, 4.3, and tasks T020–T025. Approved under the repository owner's autonomous-execution instruction.

---

## 1. Objective and scope

Add an optional, use-case-agnostic Azure Service Bus connector to ContentFlow: a reusable connector, an input executor that turns messages into vault executions with safe settlement, an output executor that publishes results, the source-worker hooks that make settlement safe, an optional Bicep deployment that works in `basic` and `ailz-integrated` modes, AILZ helper discovery, an equivalent Terraform module, documentation, and a sample.

- **In scope:** FR-001 to FR-014.
- **Out of scope:** sessions, scheduled messages, transactions, private DNS zone creation, a Terraform azd provider or full Terraform port, producer and consumer integrations, live integration testing (spec section 7).

## 2. Constitution check

| Principle | How this work item complies | Before design | After design |
|---|---|---|---|
| I. Spec first | Every task maps to an AC or FR | Pass | Pass |
| II. Reusable, solution-agnostic | Generic names (`contentflow-input`, `contentflow-output`), no customer content; AC-18 search | Pass | Pass |
| III. Existing extension points | Connector in `contentflow/connectors`, executors in catalog, `${ENV_VAR}` settings, no-op base hooks | Pass | Pass |
| IV. Identity and secure defaults | Managed identity by default, `disableLocalAuth`, RBAC data roles, private endpoint in AILZ mode, no secret outputs | Pass | Pass |
| V. Optional components | `enableServiceBus` prompted by azd, nothing deployed when false, both modes, fail-fast, helper discovery | Pass | Pass |
| VI. Reliable messaging | Complete after hand-off, abandon on failure or end of crawl, dead-letter invalid input | Pass | Pass |
| VII. Repository test standard | pytest unit tests in `contentflow-lib/tests`; Bicep build/lint; Terraform fmt/validate | Pass | Pass |

### Complexity and deviations

| Deviation (SHOULD only) | Why it is needed | Simpler alternative rejected because | Decision |
|---|---|---|---|
| Settings delivered as Container Apps environment variables, not App Configuration keys | AILZ App Configuration keys depend on a post-provision hook that `azure.yaml` does not run | App Configuration keys would be missing in AILZ mode | DEC-20261110-mariofonteles-servicebus-env-settings |
| `main.json` is not regenerated | `azd` deploys `main.bicep`; `main.json` is already older than `main.bicep` upstream, and regenerating it would add unrelated drift | — | DEC-20261110-mariofonteles-servicebus-mainjson |

## 3. Research and decisions

| Unknown | Decision | Basis | Details |
|---|---|---|---|
| Terraform coverage | Standalone module `infra/terraform/modules/service-bus` | Requirement (owner decision) | Spec clarifications |
| AILZ private DNS zone | Use existing `privatelink.servicebus.windows.net`; helper discovers it; fail fast when missing | Requirement (owner decision) | Spec clarifications |
| azd prompt for an optional component | Bool parameter without default, mapped to `${ENABLE_SERVICE_BUS}` | Inference from the existing `deploymentMode` prompt and azd parameter behavior | Same pattern as `DEPLOYMENT_MODE` |
| Fail-fast in Bicep | Use `cond ? value : fail('...')` in an evaluated expression; the existing `!empty(x) ?? fail()` pattern never fails because `??` only replaces `null` | Documented (Bicep coalesce operator returns the first non-null value) | Applies to new checks only; existing checks are not changed |
| Namespace module | AVM `br/public:avm/res/service-bus/namespace:0.17.1` (latest tag on 2026-11-10) | Documented registry tag list | Verified by `az bicep build` |
| Private endpoint DNS registration | Private endpoint created by the AVM module without a DNS zone group, then the existing `modules/private-endpoint-dns-zone-group.bicep` registers it | Repository pattern (storage, cosmos, ACR) | Same workaround as other services |
| SKU | `basic` → Standard by default; `ailz-integrated` → Premium (private endpoints require Premium); explicit Standard in AILZ fails | Documented Service Bus private endpoint requirement | `SERVICE_BUS_SKU` optional override |
| Python SDK | `azure-servicebus>=7.15.0` (aio client) | PyPI latest on 2026-11-10 | Added to library dependencies |
| Settlement model | Peek-lock; complete after hand-off; abandon on failure or end of crawl; dead-letter unmappable messages | Requirement FR-003 | Service Bus moves to the dead-letter queue after the entity's max delivery count |
| Default batch | One message per batch (one execution per message), up to `max_results` per crawl | Inference; per-message isolation and retry | Configurable |
| Infra ownership | The Developer Agent implements the IaC: the change extends existing modules, which the Infra Agent's workflows (new projects from a technical architecture) do not cover | Execution orchestration rules for existing infrastructure files | DEC-20261110-mariofonteles-servicebus-infra-owner |

## 4. Design

### 4.1 Contracts (first)

| Contract | File | Change | Producers | Consumers | Backward compatible? |
|---|---|---|---|---|---|
| `InputExecutor.acknowledge_batch(batch, succeeded, error=None)` and `InputExecutor.end_crawl()` async hooks, no-op defaults | `contentflow-lib/contentflow/executors/input_executor.py` | new | source worker | input executors | Yes |
| Executor catalog entries `azure_service_bus_input` (category `input`) and `azure_service_bus_output` (category `output`) | `contentflow-lib/executor_catalog.yaml` | new | library | API, web, workers | Yes |
| App environment variables `SERVICE_BUS_FULLY_QUALIFIED_NAMESPACE`, `SERVICE_BUS_INPUT_QUEUE_NAME`, `SERVICE_BUS_OUTPUT_QUEUE_NAME` (only when enabled) | `infra/bicep/main.bicep`, `.env.template` | new | infrastructure | pipelines via `${ENV_VAR}` | Yes |
| azd parameters `ENABLE_SERVICE_BUS` (prompted), `SERVICE_BUS_SKU`, `SERVICE_BUS_INPUT_QUEUE`, `SERVICE_BUS_OUTPUT_QUEUE`, `EXISTING_SERVICE_BUS_PRIVATE_DNS_ZONE_ID` (rev. 2: queue inputs renamed so that azd outputs never overwrite them) | `infra/bicep/main.parameters.json` | new | operator | `main.bicep` | Yes |
| azd outputs `SERVICE_BUS_ENABLED`, `SERVICE_BUS_NAMESPACE_NAME`, `SERVICE_BUS_FULLY_QUALIFIED_NAMESPACE`, `SERVICE_BUS_INPUT_QUEUE_NAME`, `SERVICE_BUS_OUTPUT_QUEUE_NAME` (empty strings when disabled; names match the app environment variables so `azd env get-values` feeds local runs) | `infra/bicep/main.bicep` | new | infrastructure | operators, scripts | Yes |

### 4.2 Data model

No persisted entity changes. Message-to-content mapping (input executor):

| Content field | Value |
|---|---|
| `id.canonical_id` | `message_id`, or `sb-<sequence_number>` when absent |
| `id.unique_id` | same as `canonical_id` |
| `id.source_type` | `azure_service_bus`; `azure_blob` when a blob reference is mapped (rev. 2, so `azure_blob_content_retriever` can fetch the payload, AC-04) |
| `id.source_name` | `<namespace>/<queue>` or `<namespace>/<topic>/subscriptions/<subscription>`; the storage account name when a blob reference is mapped (rev. 2) |
| `id.container`, `id.path`, `id.filename` | from the blob reference when configured (else `None`) |
| `data[<body_field>]` (default `body`) | parsed JSON (dict/list) or text |
| `data["service_bus"]` | `message_id`, `sequence_number`, `correlation_id`, `subject`, `content_type`, `session_id`, `enqueued_time_utc` (ISO), `delivery_count`, `application_properties` (string keys and JSON-safe values), `entity`, and `blob_reference` (`account`, `container`, `path`) when present; `peeked: true` for in-process runs |

Blob reference (`blob_reference_field`, dot path inside the parsed body): a URL `https://<account>.blob.<suffix>/<container>/<path>` or an object with `container` and `path` (or `blob`) and an optional `account`/`storage_account`. Rev. 2: `allowed_blob_storage_account` is required whenever `blob_reference_field` is set (validated at init); a URL host must have the form `<account>.blob.<suffix>` and its account, like an explicit object account, must equal the allowed account (case-insensitive); an object without an account uses the allowed account. A missing or invalid reference, or any other mapping error, dead-letters the message with reason `InvalidMessage`. `data["service_bus"]` also records `source` (`<namespace>/<entity>`) so the origin is kept when the identifier points to the blob.

Delivery guarantee: at-least-once. A message whose completion fails after a successful hand-off (lock lost, connection error) is redelivered and processed again; settlement failures are logged with `message_id` and `sequence_number`. Consumers and downstream steps should be idempotent by message ID.

Output message (output executor): body is `make_safe_json(content.model_dump())` or the value at `content_field` (dot path in `content.data`) as JSON; `cloudevents` wraps it as `{"specversion": "1.0", "id": <message_id>, "source": <cloudevent_source>, "type": <cloudevent_type>, "subject": <subject or omitted>, "time": <UTC ISO>, "datacontenttype": "application/json", "data": <body>}` with content type `application/cloudevents+json`. `message_id_template` default `{id.unique_id}-{executor_id}`; templates resolve `{id.unique_id}`, `{id.canonical_id}`, `{executor_id}`, and dot paths in `data` and `summary_data`. Result: `summary_data["service_bus_output"] = {"entity", "message_id", "status": "sent", "sent_at"}`; on error `status: "error"` and `error`, then re-raise.

### 4.3 Approach

**Library (`contentflow-lib`).**

- `contentflow/connectors/azure_service_bus_connector.py` — `AzureServiceBusConnector(ConnectorBase)`, connector type `service_bus`. Settings: `fully_qualified_namespace` (required unless `connection_string`; `${ENV}` supported; strips `sb://`/`https://` and trailing `/`, appends `.servicebus.windows.net` when no dot), `credential_type` (`default_azure_credential` default, or `connection_string`), `connection_string`, `transport_type` (`amqp` default or `amqp_over_websocket`). `initialize()` builds `azure.servicebus.aio.ServiceBusClient` with `get_azure_credential_async()` (same as `AzureBlobConnector`) or `from_connection_string`. Methods: `get_receiver(queue_name=None, topic_name=None, subscription_name=None, prefetch_count=0)` (peek-lock), `send_message(entity_name, message)` with a cached sender per entity, `test_connection()`, `cleanup()` closing senders, client, and credential.
- `contentflow/executors/azure_service_bus_input.py` — `AzureServiceBusInputExecutor(InputExecutor)`. Settings: `fully_qualified_namespace`, `credential_type`, `connection_string`, `transport_type`, `queue_name` or (`topic_name` + `subscription_name`) (exactly one source, validated at init), `batch_size` (default 1), `max_results` (default 100, 0 = unlimited), `max_wait_time_seconds` (default 5), `polling_interval_seconds` (default 10), `parse_json_body` (default true), `require_json_body` (default false), `body_field` (default `body`), `blob_reference_field` (default null), `allowed_blob_storage_account` (default null), `dead_letter_invalid_messages` (default true). `crawl()` opens a receiver, loops receive up to `min(batch_size, remaining)`; maps messages; dead-letters invalid ones; keeps valid ones in a pending map keyed by the content `unique_id`; yields `(contents, True)`; stops when a receive returns nothing or `max_results` is reached; yields nothing when the source is empty. `acknowledge_batch` completes (success) or abandons (failure) the batch's pending messages. `end_crawl` abandons anything still pending and closes the receiver and connector. `process_input` peeks up to `batch_size` messages and returns contents with `peeked: true`, settling nothing.
- `contentflow/executors/azure_service_bus_output_executor.py` — `AzureServiceBusOutputExecutor(ParallelExecutor)` mirroring `AzureBlobOutputExecutor`. Settings: namespace and credential settings as above, `entity_name` (queue or topic, required), `message_format` (`json` default or `cloudevents`), `content_field`, `message_id_template`, `subject_template`, `correlation_id_field`, `session_id_template`, `application_properties` (object of static values), `application_property_fields` (comma-separated dot paths), `time_to_live_seconds`, `cloudevent_type` (default `contentflow.content.processed`), `cloudevent_source` (default `/contentflow/{executor_id}`), plus the parallel settings (`max_concurrent`, `timeout_secs`, `continue_on_error`). Rev. 2: the executor releases its connector (client, senders, credential) at the end of each `process_input` call and re-initializes it on the next call, because the processing worker runs each task in its own event loop.
- `InputExecutor` gains the two no-op hooks. Exports added to `connectors/__init__.py` and `executors/__init__.py`. Catalog entries follow the `azure_blob_input_discovery` and `azure_blob_output` structure (common settings, executor settings, `ui_metadata`). Dependency `azure-servicebus>=7.15.0` added to `pyproject.toml` and `requirements.txt`; `uv.lock` refreshed with `uv lock` when possible.

**Worker (`contentflow-worker`).** `InputSourceWorker._process_pipeline` and `_execute_input_executor`: keep the created executor available to the batch loop; after each `_create_processing_task`, call `await executor.acknowledge_batch(batch, True)` or `await executor.acknowledge_batch(batch, False, str(e))`; always call `await executor.end_crawl()` in a `finally` (also on stop requests and exceptions). Behavior for other input executors is unchanged (no-op hooks).

**Bicep (`infra/bicep`).**

- `main.bicep` parameters: `enableServiceBus bool` (no default, `@description` explains it is optional), `serviceBusSkuName string = ''` (`@allowed(['', 'Standard', 'Premium'])`), `serviceBusInputQueueName string = 'contentflow-input'`, `serviceBusOutputQueueName string = 'contentflow-output'`, `existingServiceBusPrivateDnsZoneId string = ''`. Variables: `serviceBusNamespaceName = 'sb-${resourceToken}'`; effective SKU = explicit value, else Premium in AILZ and Standard in basic; fail when AILZ and Standard; fail when AILZ, enabled, and no zone ID (message names `EXISTING_SERVICE_BUS_PRIVATE_DNS_ZONE_ID` and `infra/scripts/get-ailz-resources.sh --auto-set`). Fail expressions are placed in a parameter value of the Service Bus module (evaluated only when enabled).
- `modules/service-bus.bicep`: AVM namespace 0.17.1 with `skuObject`, `disableLocalAuth: true`, `minimumTlsVersion: '1.2'`, `publicNetworkAccess` (Enabled/Disabled), `networkRuleSets` for AILZ (default action Deny, trusted services allowed), two queues (lock duration `PT1M`, max delivery count 10, dead-lettering on expiration), role assignments `Azure Service Bus Data Sender` and `Azure Service Bus Data Receiver` for the identity principal IDs (and the deployer principal when provided), and a private endpoint `'${name}-pe'` on subresource `namespace` in the PE subnet without a DNS zone group. Outputs: `name`, `resourceId`, `fullyQualifiedNamespace` (`'${name}.servicebus.windows.net'`, or from the module output if available), queue names.
- `main.bicep`: conditional module `serviceBus` (`if (enableServiceBus)`), conditional `serviceBusDnsZoneGroup` (`if (enableServiceBus && isAILZIntegrated)`) using `modules/private-endpoint-dns-zone-group.bicep`, `serviceBusEnvironmentVariables` concatenated to the API and worker `environmentVariables`, and the outputs listed in 4.1.
- `main.parameters.json`: `enableServiceBus` → `${ENABLE_SERVICE_BUS}`, `serviceBusSkuName` → `${SERVICE_BUS_SKU=}`, queue names → `${SERVICE_BUS_INPUT_QUEUE=contentflow-input}` and `${SERVICE_BUS_OUTPUT_QUEUE=contentflow-output}` (rev. 2), `existingServiceBusPrivateDnsZoneId` → `${EXISTING_SERVICE_BUS_PRIVATE_DNS_ZONE_ID=}`. Rev. 2: the AILZ `networkRuleSets` set `defaultAction: 'Deny'` explicitly (parity with Terraform).
- `infra/scripts/get-ailz-resources.sh`: discover `privatelink.servicebus.windows.net` in the optional section and set `EXISTING_SERVICE_BUS_PRIVATE_DNS_ZONE_ID` with `--auto-set`.

**Terraform (`infra/terraform/modules/service-bus`).** `versions.tf` (Terraform >= 1.6, `azurerm` ~> 4.0), `variables.tf` (name, resource_group_name, location, deployment_mode with validation, sku nullable, premium_capacity, input/output queue names, max_delivery_count, lock_duration, data_role_principal_ids, private_endpoint_subnet_id, private_dns_zone_id, tags), `main.tf` (namespace with `local_auth_enabled = false`, public network access per mode, `minimum_tls_version = "1.2"`, queues, Data Sender and Data Receiver role assignments, private endpoint with DNS zone group in AILZ mode, lifecycle preconditions for AILZ prerequisites and Premium), `outputs.tf` (namespace ID and name, fully qualified namespace, queue names, `app_environment_variables` map). Rev. 2: `deployer_principal_id` (nullable) granted Data Sender and Data Receiver without a principal type (user or service principal, parity with Bicep); `infra/terraform/.gitignore` for `.terraform/`, lock files, and state; the module README notes that zone redundancy is managed by the platform in azurerm 4.x. Usage documented in `infra/README.md`.

**Documentation and sample.** `infra/README.md` section "Optional: Azure Service Bus connector" (prompt and presets, what is deployed per mode, AILZ prerequisite and helper, app settings, Terraform usage, producer requirements). `.env.template` variables. Root `README.md` feature bullet; `AGENTS.md` connector and executor lists. `contentflow-lib/samples/45-service-bus-connector/` with `README.md`, `service_bus_config.yaml` (input → pass-through → output, with a commented claim-check variant), and `service_bus_example.py`, following the `09-blob-input` and `44-conditional-routing` conventions.

### 4.4 Files to change

| Path | Change |
|---|---|
| `contentflow-lib/contentflow/connectors/azure_service_bus_connector.py` | new connector |
| `contentflow-lib/contentflow/connectors/__init__.py` | export |
| `contentflow-lib/contentflow/executors/input_executor.py` | no-op hooks |
| `contentflow-lib/contentflow/executors/azure_service_bus_input.py` | new input executor |
| `contentflow-lib/contentflow/executors/azure_service_bus_output_executor.py` | new output executor |
| `contentflow-lib/contentflow/executors/__init__.py` | exports |
| `contentflow-lib/executor_catalog.yaml` | two entries |
| `contentflow-lib/pyproject.toml`, `contentflow-lib/requirements.txt`, `contentflow-lib/uv.lock` | dependency |
| `contentflow-lib/tests/test_azure_service_bus_connector.py`, `test_azure_service_bus_input.py`, `test_azure_service_bus_output_executor.py` | unit tests |
| `contentflow-worker/app/worker/source_worker.py` | call hooks |
| `infra/bicep/modules/service-bus.bicep` | new module |
| `infra/bicep/main.bicep`, `infra/bicep/main.parameters.json` | parameters, modules, settings, outputs |
| `infra/scripts/get-ailz-resources.sh` | zone discovery |
| `infra/terraform/modules/service-bus/*.tf` | new module |
| `infra/README.md`, `README.md`, `AGENTS.md`, `.env.template` | documentation |
| `contentflow-lib/samples/45-service-bus-connector/*` | sample |

## 5. AC-to-test matrix

| Spec item | Test (name) | Level | File | Status |
|---|---|---|---|---|
| AC-01, FR-002 | `test_ac01_crawl_maps_message_to_content` | Unit | `contentflow-lib/tests/test_azure_service_bus_input.py` | Passed |
| AC-01, FR-003, SC-001 | `test_ac01_acknowledge_success_completes_messages`, `test_ac01_complete_failure_is_contained` (rev. 2) | Unit | same | Passed |
| AC-02, FR-003, SC-001 | `test_ac02_acknowledge_failure_abandons_messages`, `test_ac02_end_crawl_abandons_pending_messages` | Unit | same | Passed |
| AC-03, FR-003, FR-004 | `test_ac03_invalid_json_is_dead_lettered`, `test_ac03_disallowed_blob_account_is_dead_lettered`, `test_ac03_blob_reference_requires_allowed_account`, `test_ac03_blob_reference_validation_rules`, `test_ac03_mapping_error_is_dead_lettered` (rev. 2) | Unit | same | Passed |
| AC-04, FR-004 | `test_ac04_blob_reference_url_maps_identifier`, `test_ac04_blob_reference_object_maps_identifier` | Unit | same | Passed |
| AC-05 | `test_ac05_topic_subscription_receiver` | Unit | same | Passed |
| AC-06 | `test_ac06_empty_source_yields_nothing` | Unit | same | Passed |
| AC-07, FR-005 | `test_ac07_process_input_peeks_without_settling` | Unit | same | Passed |
| AC-08, FR-007 | `test_ac08_json_message`, `test_ac08_cloudevents_message`, `test_ac08_message_properties_and_summary`, `test_ac08_connector_released_after_run` (rev. 2) | Unit | `contentflow-lib/tests/test_azure_service_bus_output_executor.py` | Passed |
| AC-09 | `test_ac09_send_error_recorded_and_raised` | Unit | same | Passed |
| AC-10, FR-001, FR-008 | `test_ac10_namespace_normalization_and_env_substitution`, `test_ac10_credential_validation`, `test_ac10_catalog_entries_load` | Unit | `contentflow-lib/tests/test_azure_service_bus_connector.py` | Passed |
| AC-11, FR-009, SC-002 | Bicep build; review of `enableServiceBus` conditions and parameters file | Static (manual review) | `infra/bicep/main.bicep` | Passed |
| AC-12, AC-13, FR-010, FR-011, SC-003 | `az bicep build`, `az bicep lint` | Static | `infra/bicep/` | Passed |
| AC-14 | Review of fail expressions; deployment check deferred to the integration-test discussion | Manual (needs a subscription) | `infra/bicep/main.bicep` | Static review passed; deployment check deferred |
| AC-15, FR-012 | `bash -n infra/scripts/get-ailz-resources.sh`; review | Static | script | Passed |
| AC-16, FR-013 | `terraform fmt -check`, `terraform init -backend=false`, `terraform validate` | Static | `infra/terraform/modules/service-bus` | Passed |
| AC-17, FR-006, SC-004 | `test_ac17_input_executor_hooks_are_noop`; existing library tests; worker hooks by code review (no worker test suite) | Unit + review | `contentflow-lib/tests/`, `contentflow-worker/app/worker/source_worker.py` | Passed |
| AC-18, FR-014 | `git grep -n -i -E "<customer names>"` returns nothing | Static | repository | Passed |

## 6. Validation plan

| Level | Command | Expected |
|---|---|---|
| Targeted | `uv run --project contentflow-lib --extra dev pytest contentflow-lib/tests/test_azure_service_bus_connector.py contentflow-lib/tests/test_azure_service_bus_input.py contentflow-lib/tests/test_azure_service_bus_output_executor.py -q` | All pass |
| App suite | `uv run --project contentflow-lib --extra dev pytest contentflow-lib/tests -q` | All pass |
| Worker | `python -m py_compile contentflow-worker/app/worker/source_worker.py` | Exit 0 |
| Bicep | `az bicep build --file infra/bicep/main.bicep --stdout > $null`; `az bicep lint --file infra/bicep/main.bicep` | Build succeeds; no new errors |
| Terraform | `terraform -chdir=infra/terraform/modules/service-bus fmt -check`; `init -backend=false`; `validate` | Pass |
| Script | `bash -n infra/scripts/get-ailz-resources.sh` | Exit 0 |
| Catalog | load `contentflow-lib/executor_catalog.yaml` with `ExecutorRegistry.load_default_catalog()` | Both IDs present |
| Manual / environment | `azd up` in basic and AILZ modes, send/receive smoke test | Deferred to the integration-test discussion |

## 7. Tasks

See [tasks.md](tasks.md).

## 8. Decisions pending

| # | Decision | Options | Recommendation | Decided |
|---|---|---|---|---|
| 1 | Integration testing in an isolated subscription | A) azd up basic + AILZ smoke tests; B) none | A, after code review | — (owner, after implementation) |

## 9. Mutations requiring authorization

- Push of branch `feat/SPEC-20261110-mariofonteles-servicebus-connector` to `origin` (private repository owned by the requester): covered by the request to complete the implementation in the repository. No Azure resource is created or changed.

## 10. Spec Change Requests

None.

## 11. Risks

| Risk | Mitigation |
|---|---|
| azd does not prompt for a bool without default in an existing environment | Parameter also preset with `azd env set ENABLE_SERVICE_BUS true|false`; documented |
| AVM module parameter names differ from expectations | `az bicep build` restores the module and validates parameters |
| Lock expiry between receive and hand-off | Hand-off is a Cosmos write and a queue send; batch size 1 by default; lock duration `PT1M` on created queues |
| Premium cost in AILZ mode | Documented; SKU explicit; Premium required for private endpoints |
| `uv lock` fails offline | Keep `pyproject.toml` and `requirements.txt` as the install source used by Dockerfiles; record as follow-up |

## 12. Pre-implementation analysis and approval

- **Pre-review analysis ([analysis.md](analysis.md)):** 2026-11-10, fresh context, two rounds; round 2: CRITICAL 0, HIGH 0, MEDIUM 1 (spec clarified in R2), LOW 8 (fixed); coverage 18/18 AC, 14/14 FR, 4/4 SC. Pre-implementation analysis: 2026-11-10 — CRITICAL 0, HIGH 0, MEDIUM 1 (accepted), LOW 1; coverage 100%
- **Approval:** repository owner (mariofonteles), 2026-11-10, autonomous-execution instruction (yolo mode); nothing blocking

## 13. AC evidence (filled at verification)

| AC | Test | Command | Result |
|---|---|---|---|
| AC-01 | `test_ac01_crawl_maps_message_to_content`, `test_ac01_acknowledge_success_completes_messages`; worker: `InputSourceWorker._process_pipeline` calls `_acknowledge_batch` (`acknowledge_batch(batch, True)`) in `contentflow-worker/app/worker/source_worker.py` | `cd contentflow-lib; $env:PYTHONPATH='.'; .\.venv\Scripts\python -m pytest tests/test_azure_service_bus_connector.py tests/test_azure_service_bus_input.py tests/test_azure_service_bus_output_executor.py -q`; `python -m py_compile contentflow-worker/app/worker/source_worker.py` | passed (19 passed at run 1; 25 passed after the final fixes); py_compile exit 0 |
| AC-02 | `test_ac02_acknowledge_failure_abandons_messages`, `test_ac02_end_crawl_abandons_pending_messages`; worker: `_process_pipeline` (`acknowledge_batch(batch, False, str(e))` on task-creation failure; `_end_crawl` in `finally`) in `source_worker.py` | same as AC-01 | passed (19 passed at run 1; 25 passed after the final fixes); py_compile exit 0 |
| AC-03 | `test_ac03_invalid_json_is_dead_lettered`, `test_ac03_disallowed_blob_account_is_dead_lettered` | same as AC-01 | passed (19 passed at run 1; 25 passed after the final fixes) |
| AC-04 | `test_ac04_blob_reference_url_maps_identifier`, `test_ac04_blob_reference_object_maps_identifier` | same as AC-01 | passed (19 passed at run 1; 25 passed after the final fixes) |
| AC-05 | `test_ac05_topic_subscription_receiver` | same as AC-01 | passed (19 passed at run 1; 25 passed after the final fixes) |
| AC-06 | `test_ac06_empty_source_yields_nothing` | same as AC-01 | passed (19 passed at run 1; 25 passed after the final fixes) |
| AC-07 | `test_ac07_process_input_peeks_without_settling` | same as AC-01 | passed (19 passed at run 1; 25 passed after the final fixes) |
| AC-08 | `test_ac08_json_message`, `test_ac08_cloudevents_message`, `test_ac08_message_properties_and_summary` | same as AC-01 | passed (19 passed at run 1; 25 passed after the final fixes) |
| AC-09 | `test_ac09_send_error_recorded_and_raised` | same as AC-01 | passed (19 passed at run 1; 25 passed after the final fixes) |
| AC-10 | `test_ac10_namespace_normalization_and_env_substitution`, `test_ac10_credential_validation`, `test_ac10_catalog_entries_load` | same as AC-01 | passed (19 passed at run 1; 25 passed after the final fixes) |
| AC-17 | `test_ac17_input_executor_hooks_are_noop`; full library suite | same as AC-01; `cd contentflow-lib; $env:PYTHONPATH='.'; .\.venv\Scripts\python -m pytest tests -q` | passed (19 passed at run 1; 25 passed after the final fixes); full suite 48 passed, 1 failed: `test_csv_extractor.py::test_tsv_delimiter`, pre-existing (also fails on baseline commit 330a383, unrelated) |
| AC-11 | Static verification: `enableServiceBus` has no default and maps to `${ENABLE_SERVICE_BUS}`; `serviceBus` module `if (enableServiceBus)`; env vars and outputs empty when false. Deployment behavior to be confirmed in the integration-test session | `az bicep build --file infra/bicep/main.bicep --stdout > $null`; compiled ARM inspected (`serviceBus` condition `[parameters('enableServiceBus')]`); `main.parameters.json` parsed with `ConvertFrom-Json` | build exit 0; JSON valid |
| AC-12 | Static: basic mode creates Standard namespace with public network access, two queues, `disableLocalAuth`, TLS 1.2, Data Sender/Receiver roles for the identity (and deployer), no private endpoint, no DNS zone group, env vars on API and worker | `az bicep build --file infra/bicep/modules/service-bus.bicep --stdout > $null`; `az bicep build --file infra/bicep/main.bicep --stdout > $null`; `az bicep lint --file infra/bicep/main.bicep` | module build exit 0; main build exit 0; lint exit 0, no new warnings vs `upstream/main` (8 upstream warnings at final validation) |
| AC-13 | Static: ailz-integrated mode creates a Premium namespace, public network access Disabled, private endpoint `<name>-pe` on `namespace` in the PE subnet, and DNS zone group registered by `serviceBusDnsZoneGroup` in the existing zone | same as AC-12 | same as AC-12 |
| AC-14 | Static review of fail expressions: SKU not Premium in AILZ and a missing `EXISTING_SERVICE_BUS_PRIVATE_DNS_ZONE_ID` compile to `if(enableServiceBus, if(cond, fail('...'), value), value)`, evaluated only when enabled; the DNS check is referenced by the namespace module subnet input so it runs before deployment. Deployment check (error message at provisioning) to be confirmed in the integration-test session | `az bicep build --file infra/bicep/main.bicep --stdout` and inspection of variables `serviceBusValidatedSkuName`, `serviceBusPrivateDnsZoneId` | build exit 0 |
| AC-15 | `get-ailz-resources.sh` discovers `privatelink.servicebus.windows.net` into `EXISTING_SERVICE_BUS_PRIVATE_DNS_ZONE_ID` (also set by `--auto-set`) | `bash -n infra/scripts/get-ailz-resources.sh` (Git Bash; WSL bash has no distro); also on an LF-normalized copy | exit 0 (both) |
| AC-16 | Terraform module `infra/terraform/modules/service-bus` (azurerm ~> 4.0, resolved 4.81.0) | `terraform -chdir=infra/terraform/modules/service-bus fmt -check -recursive`; `init -backend=false -input=false`; `validate` | fmt exit 0; init exit 0; validate exit 0 ("configuration is valid"); `.terraform/` and lock file removed |
| AC-18 | Repository search for customer- or engagement-specific names and GUIDs in code, infrastructure, samples, and documentation | `git grep -n -i --untracked -E "<engagement terms>"` (the term list is kept outside the repository so the search itself does not record the names); `git grep -n -i --untracked -E "\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b" -- contentflow-lib/samples/45-service-bus-connector infra/README.md infra/terraform` | no matches (both exit 1); no upstream pre-existing hits |

**Final validation (T019, conductor, on the committed branch):** targeted tests 19 passed; library suite 48 passed, 1 failed (`tests/test_csv_extractor.py::test_tsv_delimiter`, pre-existing on baseline `330a383`); `ExecutorRegistry.load_default_catalog()` loads 39 executors including `azure_service_bus_input` and `azure_service_bus_output`; worker `py_compile` exit 0; `az bicep build` exit 0; `az bicep lint` 8 warnings, identical to `upstream/main` (none new); `bash -n` exit 0; Terraform `fmt -check`, `init -backend=false`, `validate` exit 0; engagement-term search over the tree and the branch history: no matches; `git status` clean. Environment checks (`azd up` in both modes, send/receive smoke tests) are deferred to the integration-test session.

**Revision 2 evidence (T020–T025, conductor rerun):** AC-04 now asserts `source_type == "azure_blob"`, `source_name == <account>`, container, path, and `data["service_bus"]["source"]` (`test_ac04_blob_reference_url_maps_identifier`, `test_ac04_blob_reference_object_maps_identifier`); AC-03 adds `test_ac03_blob_reference_requires_allowed_account`, `test_ac03_blob_reference_validation_rules`, `test_ac03_mapping_error_is_dead_lettered`; AC-01 adds `test_ac01_complete_failure_is_contained`; AC-08 adds `test_ac08_connector_released_after_run`. Library suite: 54 passed, 1 failed (pre-existing `test_tsv_delimiter`) after run 6 (`test_ac07_peek_skips_message_that_fails_mapping`); catalog 39 executors. Infrastructure: `az bicep build` exit 0; lint 8 warnings, all upstream; Terraform `fmt -check`, `init -backend=false`, `validate` exit 0; `.terraform.lock.hcl` ignored by `infra/terraform/.gitignore`. The worker acknowledgement path (FR-006) has no automated test because `contentflow-worker` has no test suite (constitution VII forbids introducing a new test type); it is verified by code review and is part of the integration-test session.

## 14. Completion notes

- **Memory entry:** `.github/.memory.md` milestone "Work item done" (2026-11-10)
- **Commits / PR:** `2826589` (library and worker), `38f1e28` (infrastructure), `28dfdd3` (documentation and sample), `3d9a68f` (plan revision 2), `27fce4f` (pre-review fixes), and the closing commit with the pre-review analysis; branch `feat/SPEC-20261110-mariofonteles-servicebus-connector`; PR not opened
- **Follow-ups:** T001a `uv.lock` refresh when PyPI is reachable; integration testing in an isolated subscription (`azd up` in basic and AI Landing Zone modes, send/receive and claim-check smoke tests, fail-fast messages, Terraform `plan`); owner confirmation of the inferred defaults at code review
