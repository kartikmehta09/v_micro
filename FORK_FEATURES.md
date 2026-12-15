# Additional features in this copy

This repository is a private copy of [Azure/contentflow](https://github.com/Azure/contentflow), at upstream **v0.2.0** (`f98c1cf`) since 2026-12-14. It adds generic, customer-neutral capabilities for **event-driven pipelines that call Microsoft Foundry agents and Azure APIs**. Each feature is built on its own branch from v0.2.0 so that it can be offered upstream on its own; `main` integrates all of them.

Where v0.2.0 reworked something this copy had built earlier, the upstream version is used and ours was removed (see [Superseded by v0.2.0](#superseded-by-v020)). Start here, then follow the links to each feature's docs and sample.

## Summary

| # | Feature | What it adds | Main files | Docs and samples |
|---|---|---|---|---|
| 1 | Azure Service Bus connector | Trigger vault pipelines from queue or topic messages, with content checks; publish results to a queue or topic; optional namespace and queues in Bicep and Terraform | `azure_service_bus_input`, `azure_service_bus_output`, `connectors/azure_service_bus_connector.py`, `infra/bicep/modules/service-bus.bicep`, `infra/terraform/modules/service-bus/` | [Input](docs/executors/input.md#azure-service-bus-input-azure_service_bus_input), [output](docs/executors/output.md#azure-service-bus-output-azure_service_bus_output), [deployment](docs/03-deployment-guide.md#service-bus-connector-optional), [sample 45](contentflow-lib/samples/45-service-bus-connector/README.md) |
| 2 | Built-in idempotent intake | Each message (or business key) is processed once per pipeline, without pipeline steps | `InputExecutor.idempotency_key`, `contentflow-worker/app/idempotency.py`, source and processing workers, Cosmos DB container `content_idempotency` | [Worker and vaults](docs/10-worker-and-vaults.md#idempotent-intake-and-input-executor-hooks) |
| 3 | Foundry prompt agent step and agents as code | Call a versioned Foundry prompt agent with delimited data and a validated JSON output; publish agent definitions from source control | `foundry_agent`, `connectors/foundry_project_connector.py`, `infra/scripts/publish_foundry_agents.py` | [AI analysis](docs/executors/ai-analysis.md), [sample 46](contentflow-lib/samples/46-foundry-agent/README.md) |
| 4 | HTTP request step | Call Microsoft Graph, Log Analytics, ARM or Entra-protected Logic Apps with the ContentFlow managed identity; `http_output` is the same step as a delivery step that fails the run on error | `http_request`, `http_output` | [Transformation](docs/executors/transformation.md), [output](docs/executors/output.md) |
| 5 | Template renderer | Build query text, request bodies and notifications from item fields in a sandboxed Jinja2 template, with HTML escaping; the `defang` filter is in this copy only | `template_renderer`, `utils/defang.py` | [Transformation](docs/executors/transformation.md#template-renderer-template_renderer) |
| 6 | Executor icons | The new executors have icons of their own in the designer | `contentflow-web/src/components/icons/` | — |
| 7 | Event-triage sample and test-message script | A composed reference pipeline and a script that sends a test message | `contentflow-lib/samples/47-event-triage/`, `infra/scripts/send_service_bus_message.py` | [Sample 47](contentflow-lib/samples/47-event-triage/README.md) |

All new executors are registered in `contentflow-lib/executor_catalog.yaml` (43 executors), so they appear in the API and the designer.

## 1. Azure Service Bus connector

- **`azure_service_bus_input`** receives from a queue or topic subscription in peek-lock mode and starts one vault execution per batch. Messages are **completed only after the processing task is queued**, abandoned when the hand-off fails, and dead-lettered (`InvalidMessage`) when they can't be mapped. A message can carry a blob reference (claim check) for large payloads; `allowed_blob_storage_account` limits which account producers can point to.
- **Content checks:** `required_fields` and `json_schema` on the input step. A message that breaks the contract is dead-lettered with reason `ContentValidationFailed` and a description that names only the failing locations, never message content.
- **`azure_service_bus_output`** sends one message per item as plain JSON or a CloudEvents envelope, with a deterministic message ID and optional subject, correlation, session, application properties and time to live.
- **Worker hooks:** `InputExecutor.acknowledge_batch()` and `end_crawl()` let queue-based inputs settle messages only after the hand-off (no-op for the other inputs).
- **Infrastructure (optional, off by default):** `azd env set ENABLE_SERVICE_BUS true` deploys a namespace with input and output queues, the Data Sender and Data Receiver roles for the ContentFlow identity, and the `SERVICE_BUS_*` app settings. Basic mode: Standard SKU, public endpoint. Private mode: Premium, public access disabled, a private endpoint, and `privatelink.servicebus.windows.net` among the private DNS zones (created, or reused with `existingPrivateDnsZonesResourceGroupId`). The same in Bicep and Terraform. Settings: `SERVICE_BUS_SKU`, `SERVICE_BUS_INPUT_QUEUE`, `SERVICE_BUS_OUTPUT_QUEUE`, `SERVICE_BUS_DUPLICATE_DETECTION` (on, 10-minute window), `SERVICE_BUS_DUPLICATE_DETECTION_WINDOW`.
- Authentication: Microsoft Entra ID by default (managed identity); a connection string is optional.

## 2. Built-in idempotent intake

- An input returns an idempotency key per item (`InputExecutor.idempotency_key`, `None` by default). The Service Bus input returns the message ID, or the values of `idempotency_key_fields` (paths in the JSON body, for example `id, last_modified`), which also catches the same event sent again with a new message ID.
- Before it queues a task, the source worker claims each key in the Cosmos DB container `content_idempotency` (hashed document ID, a lease of `idempotency_lease_seconds`, ETag-safe release and takeover). A duplicate starts no execution, is settled with its batch, and the vault lists a completed execution that skipped it.
- The processing worker completes the claims when the run completes (kept for `idempotency_retention_seconds`, 7 days by default) and releases them when it ends otherwise, so the event can be sent again. Inputs that return no key never touch the container.
- **Existing deployments must provision** (`azd provision` or `azd up`) so the container exists.

## 3. Foundry prompt agent step and agents as code

- **`foundry_agent`** calls a Foundry prompt agent by `agent_name` and pinned `agent_version`. Fields listed in `input_fields` go as delimited data blocks (untrusted content never goes into instructions). The reply is validated against `output_schema`, with retries for transient errors and invalid output. The result goes to `output_field`; run metadata to `metadata_field`.
- **`infra/scripts/publish_foundry_agents.py`** publishes agent definitions (name, model, instructions, strict output schema, optional tools) as new agent versions, with an offline `--dry-run`. Pin the printed version in the pipeline.
- Models: a deployment name (`gpt-6.1-sol`, the ContentFlow default) or `<connection>/<deployment>` for a connected model, for example one behind an AI gateway (API Management).

## 4. HTTP request step

- **`http_request`** calls one fixed address per step for every item. The body comes from `body_mapping` (item fields) and `body_static`; query parameters from `query_mapping`.
- Authentication: a Microsoft Entra token of the ContentFlow managed identity (`token_scope`), or none.
- Reliability: retries for connection errors, 429 and 5xx with `Retry-After`; follows 202 + `Location` long-running operations, limited to the request host plus `allowed_hosts`; per-item time budget.
- Safety: the address and secret headers come from settings (whole `${ENV_VAR}` values), never from item content; errors are short fixed messages.
- The result record (`status`, `http_status`, `body`, `error`, `elapsed_ms`) goes to `output_field`, so later steps and agents see missing or failed evidence explicitly.
- **`http_output`** is the same step under Output, with defaults that fail the run when the call fails.

## 5. Template renderer

- **`template_renderer`** renders a sandboxed Jinja2 template from item fields into `output_field` (dotted paths allowed), as `text` or escaped `html`.
- Use it to build Graph `$filter` values and KQL text (escape quotes and backslashes in the template), to merge evidence into one block, to apply deterministic rules after an agent, and to render notifications.
- **This copy only:** the `defang` filter and `defang_values` make URLs, domains, IPv4 addresses and email addresses readable but not clickable (DEC-20261116-mariofonteles-defang in the Agent Wally repository).

## 6. Executor icons

The new executors don't borrow upstream icons. Each feature brings its own file in `contentflow-web/src/components/icons/`, drawn on Lucide's grid and created with `lucide-react`:

| Icon name | Executor | Glyph |
|---|---|---|
| `service-bus-input` | `azure_service_bus_input` | Two queued messages, arrow down (receive) |
| `service-bus-output` | `azure_service_bus_output` | Two queued messages, arrow up (send) |
| `foundry-agent` | `foundry_agent` | Agent head with a spark antenna |
| `http-request` | `http_request` | Globe with request and response arrows |
| `http-output` | `http_output` | Globe, arrow up (deliver) |

## 7. Event-triage sample and test-message script

[Sample 47](contentflow-lib/samples/47-event-triage/README.md) composes the features:

1. `azure_service_bus_input` receives an event (content checks, dead-lettering, `idempotency_key_fields: [id, last_modified]`).
2. A **classifier** `foundry_agent` returns the event category.
3. One **conditional edge** from the classifier routes each event to every evidence branch whose condition it meets; a baseline branch without a condition always runs. Each branch builds its query with `template_renderer` and calls Graph or Log Analytics with `http_request`.
4. `fan_in_aggregator` joins the branches; a template step builds one evidence block.
5. An **assessment** `foundry_agent` returns a structured result; a template step applies a deterministic guard.
6. `azure_service_bus_output` publishes the result (correlation ID = event ID; message ID = the input message ID).

Publish it like any v0.2.0 pipeline: save as an Author, approve the revision with a different Approver identity, then create a vault. `infra/scripts/send_service_bus_message.py --queue <queue> --file event.json [--message-id ...] [--dry-run]` sends a test message with Microsoft Entra authentication (the identity needs Azure Service Bus Data Sender).

## Superseded by v0.2.0

Removed from this copy on 2026-12-14 (DEC-20261214-mariofonteles-v020-merge). The old code is on the `backup/v010-*` branches.

| What this copy had | What v0.2.0 provides | What to change in existing pipelines |
|---|---|---|
| Conditions on connections (`conditional` = first match, `conditional_parallel` = every match, `condition: default`, the designer's condition dialog) | Conditional edges: `to: [{target, condition}]`; each item goes to **every** matching target; `{target, default: true}` gets the items that match none; the designer shows conditions as dashed, labelled connections (edit them in the YAML view) | `type: conditional_parallel` becomes `type: conditional` (or omit the type). `condition: default` becomes `default: true`. A pipeline that relied on first match needs mutually exclusive conditions |
| Not-routed batches and the fan-in fixes | Every conditional target receives a list (possibly empty), so joins fire; start pipelines with lists (the API and worker do) | None for vault and API runs |
| Designer fixes for YAML-only pipelines | The designer builds the canvas from YAML | None |
| Worker run-once, retry count and retried-run error fixes | Visibility heartbeat, terminal-status check, attempts from the dequeue count (`MAX_TASK_RETRIES`), `error` cleared on completion | None |
| Deploy from a clean clone: constraints file, remote builds, PowerShell hook, `.dockerignore`, `AI_MODEL_DEPLOYMENTS` | agent-framework 1.26.0, `remoteBuild: true`, Python hooks for Windows and POSIX, one configurable model (`AI_MODEL_NAME`, default `gpt-6.1-sol`) | Use `AI_MODEL_NAME`, `AI_MODEL_VERSION`, `AI_MODEL_DEPLOYMENT_NAME` instead of `AI_MODEL_DEPLOYMENTS` |
| Executor error rules in `CustomExecutor.md` | `fail_pipeline_on_error` defaults to `true` in the base executor; failure semantics in [docs/08](docs/08-custom-executors.md) | None |
| `cosmos_db_dedup` step | Built-in idempotent intake (feature 2) | Remove the claim and complete steps; set `idempotency_key_fields` on the Service Bus input |
| `infra/scripts/publish_pipeline.py` | The API flow with Entra tokens and approval ([docs/09](docs/09-api-reference.md#create--approve--execute--poll--fetch-the-result-curl)) or the designer's YAML view | Save, approve, then create the vault |

## Upstream contribution

The public fork [mariofonteles/contentflow-servicebus-foundryagent-http-connectors](https://github.com/mariofonteles/contentflow-servicebus-foundryagent-http-connectors) offers the generic features to Azure/contentflow as one pull request per feature, without this repository's process files. Its `main` is v0.2.0 and each branch starts from it; the first four merge in any order:

| Branch | Features of this copy |
|---|---|
| `feature/service-bus-connector` | Service Bus connector and infrastructure (1), built-in idempotent intake (2), `send_service_bus_message.py`, sample 45, its icons |
| `feature/foundry-agent` | Foundry prompt agent step, `publish_foundry_agents.py`, sample 46, its icon (3) |
| `feature/http-request` | HTTP request step and `http_output`, the catalog-defaults test, its icons (4) |
| `feature/template-renderer` | Template renderer without `defang` (5) |
| `feature/event-triage-sample` | Sample 47 and the executor counts (7); stacked on the four branches above |
| `fix/windows-deployment` | Not a feature: two upstream v0.2.0 defects that stop `azd up` from Windows (the Entra hook can't run `az.cmd`; without `.gitattributes` the web image gets a CRLF entrypoint script and never becomes healthy) |
| `fix/dockerignore-venv` | Not a feature: keeps `contentflow-lib/.venv` (created by the library tests) out of the remote build context |

Only the `defang` filter stays in this copy: it is specific to security notifications, and nothing in the shared features uses it.

**Live test (2026-12-15).** This `main` was deployed from Windows to a test subscription: Bicep in basic mode with Service Bus (vault runs end to end, queue duplicate detection, duplicates settled by the idempotent intake, dead-lettering, sample 47 with the published agents) and Terraform in private mode without a hub (Premium namespace with a private endpoint and DNS record; a second plan shows no change). The test found the Terraform private-mode defect fixed on `feature/service-bus-connector` and the two upstream fixes above.

## Engineering conventions

- **Specifications:** each feature has a spec, plan, tasks and acceptance evidence in `spec/work-items/<ID>/`; `spec/constitution.md` holds the project principles.
- **Project memory:** `.github/.memory.md` records decisions, open items and milestones for the squad.
- **Tests:** each feature has unit tests in `contentflow-lib/tests/` and, for the worker, `contentflow-worker/tests/` (run with the library environment and `PYTHONPATH=.`).

## Getting started for the team

1. Deploy with `azd up`. Bicep is the default; to use Terraform, change the `infra` section of `azure.yaml` (see [the deployment guide](docs/03-deployment-guide.md)). Set `ENABLE_SERVICE_BUS=true` to deploy the queues.
2. Run the tests: from `contentflow-lib`, `uv run pytest tests -q`; from `contentflow-worker`, the same with the library on `PYTHONPATH`.
3. Try sample 47: publish the agents with `publish_foundry_agents.py`, save and approve the pipeline, create a vault, send `sample-event.json` with `send_service_bus_message.py`, and open the pipeline in the designer.

## Known limitations

| Limitation | Effect | Workaround |
|---|---|---|
| A run that ends `failed` is not retried, and the source Service Bus message is already completed | No result message for that event | Alert on failed executions; or let a failing step continue and publish an "unavailable" result (sample 47 README) |
| The designer can't edit conditions | Conditions are shown, not edited, on the canvas | Edit them in the builder's YAML view |
| `http_request` calls one fixed address per step | No per-item paths; query text needs a template helper step | Build filters and KQL in `template_renderer`; use a relay Logic App for per-message addresses |
| `contentflow-lib/uv.lock` lags the new dependencies | `uv sync` doesn't install `azure-servicebus` (the other new dependencies are already in the lock through other packages) | Run `uv lock` in `contentflow-lib` from a network that reaches the PyPI file host; the images install from `requirements.txt` |
| Basic mode where Azure Policy turns public network access off on Cosmos DB, Storage or Key Vault (for example the MCAPS governance initiative) | The API and worker can't reach their data | Use private mode, or a resource-group exemption for those policies in test subscriptions |
| Upstream v0.2.0 can't be deployed from Windows as is | `azd up` stops in the Entra hook, and the web app never becomes healthy | Fixed in this `main` (`fix/windows-deployment`); after pulling it, check out `contentflow-web/docker/15-contentflow-config.envsh` again so it has LF line endings |
| Foundry service-side tools that get an error fail the whole agent response (HTTP 400) | `foundry_agent` fails the item | Prefer deterministic evidence in the pipeline |

Open items with full detail are in `.github/.memory.md`.