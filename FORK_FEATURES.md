# Additional features created in this fork

This repository is a private copy of [Azure/contentflow](https://github.com/Azure/contentflow) (upstream `main` at `df1d90a`). It adds generic, customer-neutral capabilities for **event-driven pipelines that call Microsoft Foundry agents and Azure APIs**. Each feature is built on its own branch from the upstream base so that it can be offered upstream on its own; `main` integrates all of them.

Start here, then follow the links to each feature's README, sample, and specification in `spec/work-items/`.

## Summary

| # | Feature | What it adds | Main files | Docs and samples |
|---|---|---|---|---|
| 1 | Azure Service Bus connector | Trigger pipelines from queue or topic messages; publish results to a queue or topic | `azure_service_bus_input`, `azure_service_bus_output`, `connectors/azure_service_bus_connector.py`, worker settlement hooks, `infra/bicep/modules/service-bus.bicep`, `infra/terraform/modules/service-bus/` | [Sample 45](contentflow-lib/samples/45-service-bus-connector/README.md), [infra README](infra/README.md#optional-azure-service-bus-connector) |
| 2 | Service Bus content checks and duplicate detection | Dead-letter messages that break the input contract; drop producer retries at the queue | `azure_service_bus_input` (`required_fields`, `json_schema`), Bicep and Terraform options | [Sample 45](contentflow-lib/samples/45-service-bus-connector/README.md#content-checks-optional) |
| 3 | Foundry prompt agent step and agents as code | Call a versioned Foundry prompt agent with delimited data and a validated JSON output; publish agent definitions from source control | `foundry_agent`, `connectors/foundry_project_connector.py`, `infra/scripts/publish_foundry_agents.py` | [Sample 46](contentflow-lib/samples/46-foundry-agent/README.md) |
| 4 | HTTP request step | Call Azure REST APIs (Microsoft Graph, Log Analytics, ARM) or Entra-protected Logic Apps with the ContentFlow managed identity, with retries and 202-and-poll; `http_output` lists the same step under Output as a delivery step that fails the run on error | `http_request`, `http_output` | Executor docstring; [Sample 47](contentflow-lib/samples/47-event-triage/README.md) |
| 5 | Cosmos DB dedup step | Run an external side effect once per business key (claim with a lease, then complete) | `cosmos_db_dedup`, Cosmos NoSQL connector write support | Executor docstring; Sample 47 |
| 6 | Template renderer | Build query text, request bodies, and notifications from item fields in a sandboxed Jinja2 template, with HTML escaping and a defang filter | `template_renderer`, `utils/defang.py` | Executor docstring; Sample 47 |
| 7 | Designer fixes | The Pipeline Builder opens pipelines saved without a canvas (for example created by a script) in a layered layout and fitted to the canvas; the dedup step shows as a normal step, not a loop; the new executors have icons of their own | `contentflow-web/src/components/PipelineBuilder.tsx`, `pipelineYamlConverter.ts`, `contentflow-web/src/components/icons/executorIcons.ts`, `executor_catalog.yaml` | `spec/work-items/SPEC-20261117-mariofonteles-designer-yaml-load/`, `spec/work-items/SPEC-20261202-mariofonteles-executor-icons/` |
| 8 | Deploy from a clean clone | Images build without manual dependency fixes; `azd deploy` works on Windows, Linux, and macOS; model deployments are configurable | `contentflow-lib/constraints-agent-framework.txt`, Dockerfiles, `.dockerignore`, `azure.yaml`, `infra/scripts/post-deploy-api.ps1`, `infra/bicep/modules/ai-foundry.bicep` | [infra README](infra/README.md) |
| 9 | Fan-in fixes | `fan_in_aggregator` accepts a single item, a flat list, and branches that send different shapes | `executors/fan_in_aggregator.py` | — |
| 10 | Event-triage sample and helper scripts | A composed reference pipeline (classifier agent, conditional evidence branches, assessment agent, deterministic guard, Service Bus output) and scripts to publish a pipeline and send a test message without the web UI | `contentflow-lib/samples/47-event-triage/`, `infra/scripts/publish_pipeline.py`, `infra/scripts/send_service_bus_message.py` | [Sample 47](contentflow-lib/samples/47-event-triage/README.md) |
| 11 | Conditions on connections | Route each item to the branches whose condition it meets, with the condition written once on the connection (first match or every match, plus a default); joins after conditional branches still fire; the designer shows and edits the conditions | `pipeline/_routing.py`, `pipeline/pipeline_factory.py`, `executors/base.py`, `contentflow-worker/app/worker/processing_worker.py`, `contentflow-web/src/components/EdgeConditionDialog.tsx`, `pipelineYamlConverter.ts` | [Sample 44](contentflow-lib/samples/44-conditional-routing/README.md), [guide](contentflow-lib/samples/PARALLEL_WORKFLOWS_GUIDE.md), Sample 47 |
| 12 | Retried runs | A run that the worker retries after a failure no longer keeps the failed attempt's error and completion time, so a successful retry reads `completed` without an error | `contentflow-worker/app/worker/processing_worker.py` | — |

All new executors are registered in `contentflow-lib/executor_catalog.yaml`, so they appear in the API and the designer.

## 1. Azure Service Bus connector

- **`azure_service_bus_input`** receives messages from a queue or a topic subscription in peek-lock mode and starts one pipeline execution per batch. Messages are **completed only after the processing task is queued**, abandoned when the hand-off fails, and dead-lettered when they cannot be mapped. A message can carry a blob reference (claim check) so the Azure Blob content retriever fetches large payloads; `allowed_blob_storage_account` limits which account producers can point to.
- **`azure_service_bus_output`** sends one message per item as plain JSON or a CloudEvents envelope, with a deterministic message ID and optional `subject_template`, `correlation_id_field`, `session_id_template`, application properties, and time to live.
- **Worker hooks:** `InputExecutor.acknowledge_batch()` and `end_crawl()` let queue-based inputs settle messages only after the hand-off (no-op for the other inputs).
- **Infrastructure (optional, off by default):** `azd env set ENABLE_SERVICE_BUS true` deploys a namespace with input and output queues and the Data Sender and Data Receiver roles for the ContentFlow identity. Standard SKU in basic mode; Premium with a private endpoint in AI Landing Zone mode (uses the landing zone's private DNS zone). A standalone Terraform module mirrors it. Settings: `SERVICE_BUS_SKU`, `SERVICE_BUS_INPUT_QUEUE`, `SERVICE_BUS_OUTPUT_QUEUE`, `SERVICE_BUS_DUPLICATE_DETECTION`, `SERVICE_BUS_DUPLICATE_DETECTION_WINDOW`, `EXISTING_SERVICE_BUS_PRIVATE_DNS_ZONE_ID`.
- Authentication: Microsoft Entra ID by default (managed identity); a connection string is optional.

## 2. Service Bus content checks and duplicate detection

- `required_fields` and `json_schema` on the input step check each message; a message that does not meet the contract is dead-lettered with reason `ContentValidationFailed` and a description that names only the failing locations, never message content.
- The queues are created with duplicate detection on by default (10-minute window), so a producer retry with the same `MessageId` is discarded by Service Bus. The setting is fixed when a queue is created.

## 3. Foundry prompt agent step and agents as code

- **`foundry_agent`** calls a Foundry prompt agent by `agent_name` and pinned `agent_version`. Item fields listed in `input_fields` are passed as delimited data blocks (untrusted content never goes into instructions). The reply is parsed as JSON and validated against `output_schema`, with retries for transient errors and for invalid output (`max_output_retries`). The result goes to `output_field`; run metadata to `metadata_field`.
- **`infra/scripts/publish_foundry_agents.py`** publishes agent definitions (YAML or JSON: name, model, instructions, strict output schema, optional service-side tools) as new agent versions, with an offline `--dry-run`. Pin the printed version in the pipeline.
- Model references can be a deployment name or `<connection>/<deployment>` for a connected model, for example one exposed through an AI gateway (API Management).

## 4. HTTP request step

- **`http_request`** calls one fixed address per step for every item. The body comes from `body_mapping` (item fields) and `body_static`; query parameters from `query_mapping`.
- Authentication: a Microsoft Entra token of the ContentFlow managed identity (`auth_type: managed_identity`, `token_scope`), or none.
- Reliability: retries for connection errors, 429 and 5xx with backoff and `Retry-After`; follows 202 + `Location` long-running operations, with status addresses limited to the request host plus `allowed_hosts` (signed Logic Apps status URLs are polled without a token); per-item time budget.
- Safety: the address and secret headers come from settings (whole `${ENV_VAR}` values), never from item content; errors are short fixed messages without addresses, tokens, or bodies.
- The result record (`status`, `http_status`, `body`, `error`, `elapsed_ms`) goes to `output_field`, so later steps and agents see missing or failed evidence explicitly.
- **`http_output`** is the same executor listed under Output in the designer, for the delivery step at the end of a pipeline (for example a Logic App that sends a notification or starts an action). Its defaults fail the run when the call fails (`fail_pipeline_on_error: true`, `continue_on_error: false`), so a lost delivery is never reported as success; a catalog test keeps both entries' settings identical apart from those defaults.

## 5. Cosmos DB dedup step

- **`cosmos_db_dedup`** with `operation: claim` records a claim with a lease before a side effect; `operation: complete` turns it into a permanent completion marker after the side effect succeeds. Duplicates are dropped or marked (`on_duplicate`).
- Lease rule: `lease_seconds` must exceed the time between claim and complete, and stay below the worker's 300-second queue visibility timeout together with the receive-to-claim delay.

## 6. Template renderer

- **`template_renderer`** renders a sandboxed Jinja2 template from item fields into `output_field` (dotted paths allowed), as `text` or escaped `html`.
- Use it to build Graph `$filter` values and KQL text (escape quotes and backslashes in the template), to merge evidence into one block, to apply deterministic rules after an agent (for example "never High confidence when evidence is missing"), and to render notifications.
- The `defang` filter makes URLs, domains, IPv4 addresses, and email addresses readable but not clickable.

## 7. Designer fixes

- Pipelines created through the API with YAML only (no saved canvas) open in the Pipeline Builder: the canvas is built from `edges` or `execution_sequence`. Steps without a saved position get a deterministic layered layout (a row per depth from the start; parallel and conditional branches side by side, with room for condition labels); `execution_sequence` pipelines stay a single column. A pipeline opened from the list, a link or a template is fitted to the canvas once it loads (never enlarged above 100%), and the canvas zooms out far enough to fit large pipelines.
- `cosmos_db_dedup` is catalogued as a utility step; only loop executors use the `control_flow` category (enforced by a test). Its catalog `version` is 1.1, because the API copies a catalog entry into Cosmos DB only when the version changes: bump the version whenever an entry changes, or existing deployments keep the old definition.
- **Executor icons.** The new executors no longer borrow upstream icons (`download`, `cloud-upload`, `brain`, `globe`). `contentflow-web/src/components/icons/executorIcons.ts` draws five icons on Lucide's grid and creates them with `lucide-react`, so they render like the library icons; catalog entries name them like any other icon (`ui_metadata.icon`):

  | Icon name | Executor | Glyph |
  |---|---|---|
  | `service-bus-input` | `azure_service_bus_input` | Two queued messages, arrow down (receive) |
  | `service-bus-output` | `azure_service_bus_output` | Two queued messages, arrow up (send) |
  | `foundry-agent` | `foundry_agent` | Agent head with a spark antenna |
  | `http-request` | `http_request` | Globe with request and response arrows |
  | `http-output` | `http_output` | Globe, arrow up (deliver) |

  `shield-check` (`cosmos_db_dedup`) was missing from the icon map, so the step showed a gear; it now shows its shield. The five entries moved to `version: "1.1"` so that existing deployments refresh them.

## 8. Deploy from a clean clone

- `contentflow-lib/constraints-agent-framework.txt` pins the `agent-framework` packages to the versions in `uv.lock`; both Dockerfiles install with it. Without it, pip cannot resolve `agent-framework==1.0.0` from a clean cache (an upstream issue).
- `azure.yaml` builds all three images remotely in Azure Container Registry and runs the API post-deploy hook with PowerShell on Windows and `sh` elsewhere, so `azd up` works without Docker Desktop or Git Bash.
- The root `.dockerignore` keeps virtual environments, caches, `node_modules`, and local `.env` files out of the build context at any depth, so remote builds upload only the sources (about 28 MB instead of about 0.9 GB with a local `.venv`) and work on Linux and macOS, where azd's packer cannot archive a virtual environment's symlinks.
- The Foundry model deployments are a parameter, so a region without quota for the defaults (`gpt-4.1-mini`, `gpt-4.1`) can use other models: `azd env set AI_MODEL_DEPLOYMENTS '<JSON array>'` (azd 1.23.4 or later; unset or `[]` keeps the defaults). See the infra README for an example.
- In AI Landing Zone mode the container registry has public access disabled; if a remote build cannot reach it, set `remoteBuild: false` and build from a machine with Docker and network access to the registry.

## 9. Fan-in fixes

`fan_in_aggregator` raised `NotImplementedError` when its input was a single item or a flat list (for example a join of two branches that each sent one item), and failed with `cannot handle message of type list` when one branch sent a single item and another a list. It now merges all of these by item ID. Lists of lists (a join of list-shaped branches, as in vault runs) behave as before. It also ignores the "not routed" batches sent by conditional connections (section 11).

## 10. Event-triage sample and helper scripts

[Sample 47](contentflow-lib/samples/47-event-triage/README.md) composes the features into a reference pattern:

1. `azure_service_bus_input` receives an event (content checks, dead-lettering).
2. `cosmos_db_dedup` claims the event.
3. A **classifier** `foundry_agent` returns the event category from a fixed list (or unknown).
4. Evidence branches run in parallel, selected by **conditions on the classifier's connections** (category and the entity the branch looks up, written once per branch); a baseline branch always runs. Each branch builds its query with `template_renderer` and calls Graph or Log Analytics with `http_request`.
5. `fan_in_aggregator` joins the branches; a template step builds one evidence block.
6. An **assessment** `foundry_agent` returns a structured result; a template step applies a deterministic guard.
7. `azure_service_bus_output` publishes the result (correlation ID = event ID; message ID = the dedup key hash, so it always fits the 128-character limit) for downstream consumers, and `cosmos_db_dedup` completes the claim.

Agents in the sample have no tools: evidence collection is deterministic and lives in the pipeline. Add an event type by adding one branch.

Helper scripts (standard library plus the library's Azure SDKs):

- `infra/scripts/publish_pipeline.py --file pipeline.yaml --api-url <API host> [--vault <name>] [--dry-run]` validates a pipeline YAML (a single `pipeline:` mapping) offline, creates or updates it by name through the ContentFlow API, and optionally creates a vault bound to it. The API host is the value azd prints as `API_ENDPOINT` (or `CONTENTFLOW_API_URL`); an optional bearer token for a gateway in front of the API comes from `CONTENTFLOW_API_TOKEN` and is never printed.
- `infra/scripts/send_service_bus_message.py --namespace <namespace> --queue <queue> --file event.json [--message-id ...] [--correlation-id ...] [--session-id ...] [--count N] [--dry-run]` sends a test message with Microsoft Entra authentication (the identity needs Azure Service Bus Data Sender).

The sample reads every address from environment variables (`${ENV_VAR}` as a whole value; for Log Analytics, `LOG_ANALYTICS_QUERY_URL` holds the full query address, because `http_request` rejects placeholders embedded in a longer URL).

## 11. Conditions on connections

Upstream documented conditions on edges but never built them. They now work:

```yaml
edges:
  - from: classify
    to:
      - target: baseline              # no condition: every item
      - target: identity_branch
        condition: "data.category == 'identity' and data.user is_not_empty"
      - target: endpoint_branch
        condition: "data.category in ['endpoint', 'malware']"
      - target: manual_review
        condition: default            # items that matched no conditional target
    type: conditional_parallel        # every match; `conditional` = first match in YAML order
```

- **Per item:** each item of a batch is evaluated on its own, with the same condition language as the step `condition` (`==`, `!=`, `>`, `in`, `contains`, `starts_with`, `regex_match`, `is_empty`, `is_not_empty`, `and` / `or`; fields `data.*`, `id.*`, `summary_data.*`). A missing field makes `==`, `in` and `is_not_empty` false; an ordering comparison (`>`, `<`) on a missing or non-numeric field fails the run with a sanitized error.
- **Branches:** the condition is written once on the connection; every later step of the branch only sees the routed items. Branches start at the same time, as after a `parallel` edge. Step conditions still work and can be combined.
- **Joins:** a branch that receives no items gets an empty "not routed" batch, which every step passes on without processing (no calls, no side effects; a `subpipeline` step passes it on without running its inner pipeline), so a `fan_in_aggregator` join after conditional branches still fires and merges only the routed items. An item with no match and no default does not continue.
- **Validation at build time:** a missing `target`, an invalid condition or regular expression, two defaults, a first-match target without a condition, a duplicate target, conditions on a join edge, or a second conditional edge from the same step raise a clear error when the pipeline is built.
- **How it is built:** the factory inserts an internal routing step after the source; it is not reported in execution events or results. A conditional connection can start at the input step: the processing worker, which removes the already-run input step, keeps it as a pass-through step in that case.
- **Designer:** conditional connections are drawn in the primary colour, animated like the others, and labelled with their condition (or `default`); hovering a connection shows its full condition. Double-click a connection, or select it and press **Edit condition**, to set the condition, mark the default route, and choose First match or Every match for the source. Saving the dialog on an ordinary connection adds it to the source's routing; **Remove from conditional routing** makes it ordinary again. Ordinary connections from the same step stay separate edges. Saving writes the conditional edge to the YAML.
- [Sample 44](contentflow-lib/samples/44-conditional-routing/README.md) runs offline and shows both modes, a default, and a join; [`PARALLEL_WORKFLOWS_GUIDE.md`](contentflow-lib/samples/PARALLEL_WORKFLOWS_GUIDE.md) documents the syntax.

## 12. Retried runs

When the processing worker delivers a task again after a failure (for example while a new revision starts), the execution record kept the error and completion time of the failed attempt, so a retry that succeeded showed `completed` with an error. The record is now reset when the execution starts running again and has no error when it completes; a run that fails keeps its error. This is an upstream bug, fixed on its own branch (`fix/retry-error-field`) from the upstream base.

## Upstream contribution

The public fork [mariofonteles/contentflow-servicebus-foundryagent-http-connectors](https://github.com/mariofonteles/contentflow-servicebus-foundryagent-http-connectors) offers most of these features to Azure/contentflow as one pull request per feature, without this repository's process files. Each branch starts from the upstream base `df1d90a`, and the first seven merge in any order:

| Branch | Features of this copy |
|---|---|
| `fix/agent-framework-constraints` | The constraints file and Dockerfile flags (8) |
| `docs/executor-error-rules` | The executor error rules in `CustomExecutor.md` |
| `feature/conditional-edges` | Conditions on connections (11), fan-in fixes (9), designer fixes for YAML-only pipelines and conditions (7), `publish_pipeline.py` |
| `feature/service-bus-connector` | Service Bus connector and content checks (1, 2), `send_service_bus_message.py`, its icons, and **built-in idempotent intake**: the worker claims each message's key (message ID, or `idempotency_key_fields`) in a `content_idempotency` Cosmos DB container and keeps a running task's queue message invisible, so each message is processed once per pipeline without dedup steps |
| `feature/foundry-agent` | Foundry prompt agent step, `publish_foundry_agents.py`, sample 46, its icon (3) |
| `feature/http-request` | HTTP request step and `http_output` entry, its icons (4) |
| `feature/template-renderer` | Template renderer without `defang` (6) |
| `feature/event-triage-sample` | Sample 47 (10), using `idempotency_key_fields` instead of dedup steps; stacked on the five feature branches it uses |

These stay in this copy only:

| Feature | Why it is not in the contribution |
|---|---|
| `cosmos_db_dedup` (5) | Two steps that each pipeline must place cover what should be engine behavior. Upstream gets built-in idempotent intake in the Service Bus PR instead; this copy and Agent Wally keep the step until that design is ported here |
| The `defang` filter (6) | Specific to security notifications; nothing in the shared features uses it |
| Deployment workarounds (8): remote builds, the PowerShell hook, `.dockerignore`, configurable model deployments | Needed by one workstation and one sandbox region; the constraints file (a reproducible upstream build failure) is in the contribution |
| Retried runs (12) | An upstream bug outside the contribution's scope: its own PR from `fix/retry-error-field` |

## Engineering conventions added

- **Specifications:** each feature has a spec, plan, tasks, and acceptance evidence in `spec/work-items/<ID>/`; `spec/constitution.md` (1.1.0) holds the project principles.
- **Executor error rules** (`contentflow-lib/CustomExecutor.md`): new executors default `fail_pipeline_on_error` to true, reject `fail_pipeline_on_error: false` with `continue_on_error: false`, and raise sanitized errors without the original exception attached.
- **Project memory:** `.github/.memory.md` records decisions, open items, and milestones for the squad.
- **Tests:** each feature has unit tests in `contentflow-lib/tests/` (run with the library environment and `PYTHONPATH=.`).

## Getting started for the team

1. Clone and deploy: `azd up` (basic mode). Set `ENABLE_SERVICE_BUS=true` to deploy the queues; set the model deployments if the defaults have no quota in your region (infra README).
2. Run the library tests: from `contentflow-lib`, `uv run pytest tests -q` (or the local `.venv` with `PYTHONPATH=.`). Known upstream failure: `tests/test_csv_extractor.py::test_tsv_delimiter`.
3. Try sample 47: publish the agents with `publish_foundry_agents.py`, publish the pipeline and a vault with `publish_pipeline.py`, send `sample-event.json` with `send_service_bus_message.py`, and open the pipeline in the designer.

## Known limitations

| Limitation | Effect | Workaround |
|---|---|---|
| First match follows the order of the targets in the YAML | The designer cannot reorder a source's connections | Reorder the targets in the YAML view |
| Conditions on join edges and `wait_strategy: first` are not supported | A join always waits for every incoming branch | Route before the branches, not at the join |
| The processing worker does not retry a run that ends `failed`, and the source message is already settled | A failed run is lost silently | Alert on failed executions; or let a failing step continue and publish an "unavailable" result so consumers always get a message (sample 47 README explains the trade-off) |
| The worker's queue visibility timeout is 300 s and is not extended, and the tasks of one poll (up to `QUEUE_MAX_MESSAGES`, 32) run one after another | A run that ends more than 300 s after the poll is dispatched again | Run workers with `QUEUE_MAX_MESSAGES=1` and keep runs well under 300 s; `cosmos_db_dedup` protects side effects (fixed on the public fork's `feature/service-bus-connector`: renewal while running and a completed-execution check; not yet ported here) |
| `retry_count` is never incremented | A task whose run raises is redelivered without limit | Watch for repeated failed executions (fix: SPEC-20261202-mariofonteles-worker-task-reliability, retry part) |
| `http_request` calls one fixed address per step | No per-item paths or callback addresses from messages; query text needs a template helper step | Build filters and KQL in `template_renderer`; use a relay Logic App for per-message addresses |
| `contentflow-lib/uv.lock` lags the new dependency floors | `uv sync` may resolve older versions | Refresh the lock from a network that reaches the PyPI file host; refresh the constraints file with it |
| Basic mode needs public network access on Cosmos DB and Storage | Where Azure Policy forces it off, the API and worker cannot reach their data | Use the AI Landing Zone (private) mode or a policy exemption |
| Foundry service-side tools that get an error fail the whole agent response (HTTP 400) | `foundry_agent` fails the item | Prefer deterministic evidence in the pipeline; point any tool at endpoints that answer 2xx with an error field |

Open items with full detail are in `.github/.memory.md`, section 4.
