# Azure Service Bus Connector Sample

This sample shows how a pipeline receives messages from an Azure Service Bus queue and publishes its results to another queue.

## Features

- **Service Bus input** (`azure_service_bus_input`): receives messages from a queue or a topic subscription and maps each one to a content item
- **Service Bus output** (`azure_service_bus_output`): sends one message per content item as JSON or a CloudEvents envelope
- **Entra ID authentication**: uses the ContentFlow Azure credential, no connection string
- **Safe settlement**: in a vault, messages are completed only after the processing task is queued

## Prerequisites

- A Service Bus namespace with local (shared key) authentication disabled, and an input and an output queue. The ContentFlow deployment creates them when `ENABLE_SERVICE_BUS=true` (see [infra/README.md](../../../infra/README.md#optional-azure-service-bus-connector)); the default queue names are `contentflow-input` and `contentflow-output`.
- The identity you sign in with (Azure CLI, Visual Studio Code, or environment credentials) has **Azure Service Bus Data Sender** and **Azure Service Bus Data Receiver** on the namespace.
- Network access to the namespace (private connectivity when the namespace uses a private endpoint).
- Python dependencies of `contentflow-lib` installed (includes `azure-servicebus`).

Set these variables in `samples/.env` (or the environment):

```bash
SERVICE_BUS_FULLY_QUALIFIED_NAMESPACE=<namespace>.servicebus.windows.net
SERVICE_BUS_INPUT_QUEUE_NAME=contentflow-input     # optional, default shown
SERVICE_BUS_OUTPUT_QUEUE_NAME=contentflow-output   # optional, default shown
```

## Configuration

See `service_bus_config.yaml` for the pipeline: `receive` (Service Bus input) → `process` (pass through) → `publish` (Service Bus output). Settings accept `${ENV_VAR}` values.

## Usage

```bash
cd contentflow-lib
python samples/45-service-bus-connector/service_bus_example.py
```

The script sends one test message to the input queue, runs the pipeline, writes `output/service_bus_result.json`, and peeks the output queue for the published message.

When the pipeline runs in-process like this, the input executor only **peeks** messages. They stay in the input queue; purge the queue when you are done, or attach the pipeline to a vault to consume them.

## Input message format

The body is JSON (or text). The executor maps the message to a content item:

| Content field | Value |
|---|---|
| `id.canonical_id`, `id.unique_id` | Message ID (or `sb-<sequence number>` when absent) |
| `id.source_type` | `azure_service_bus` |
| `data["body"]` | Parsed JSON body, or text (field name set by `body_field`) |
| `data["service_bus"]` | Message ID, sequence number, correlation ID, subject, content type, session ID, enqueued time, delivery count, application properties, entity |

Example body:

```json
{ "event": "sample.created", "data": { "title": "Service Bus sample", "priority": "normal" } }
```

To send a large payload, store it in Blob Storage and send a reference. Set `blob_reference_field` to the dot path of the reference and, optionally, `allowed_blob_storage_account`:

```yaml
- id: receive
  type: azure_service_bus_input
  settings:
    fully_qualified_namespace: "${SERVICE_BUS_FULLY_QUALIFIED_NAMESPACE}"
    queue_name: "${SERVICE_BUS_INPUT_QUEUE_NAME}"
    blob_reference_field: "document.blob"
    allowed_blob_storage_account: "${AZURE_STORAGE_ACCOUNT_NAME}"
```

```json
{ "document": { "blob": { "container": "content", "path": "inbox/report.pdf" } } }
```

The reference can also be a blob URL. It maps to the content identifier (container, path, file name), so a blob content retriever executor later in the pipeline can fetch the file (see sample `09-blob-input`).

## Output message format

| Setting | Behavior |
|---|---|
| `message_format: json` (default) | The message body is the content item, or the value at `content_field` |
| `message_format: cloudevents` | The body is a CloudEvents 1.0 envelope (`specversion`, `id`, `source`, `type`, `subject`, `time`, `datacontenttype`, `data`); content type `application/cloudevents+json` |

The message ID defaults to `{id.unique_id}-{executor_id}`, so retries of the same item produce the same ID. `subject_template`, `correlation_id_field`, `application_properties`, `application_property_fields`, and `time_to_live_seconds` are optional. The result is recorded in the content `summary_data["service_bus_output"]` (`entity`, `message_id`, `status`, `sent_at`); a send failure is recorded with `status: "error"` and raised.

## Settlement behavior (vault runs)

When the pipeline is the input of an enabled vault, the source worker receives messages in peek-lock mode:

| Situation | Result |
|---|---|
| Processing task queued | Message completed |
| Creating or queuing the task fails, or the crawl ends before hand-off | Message abandoned; Service Bus redelivers it and dead-letters it after the queue's maximum delivery count |
| Message cannot be mapped (invalid JSON when required, missing or disallowed blob reference) | Message dead-lettered with reason `InvalidMessage` |

Use `batch_size: 1` (the default) so each message becomes its own execution.

## Key Concepts

1. **Peek-lock receive**: a message is locked while ContentFlow hands it off, never deleted before the work is queued
2. **Claim check**: large payloads stay in Blob Storage; the message carries a reference
3. **Deterministic message IDs**: duplicate output messages can be detected by consumers
4. **Dead-letter queues**: monitor them for invalid or repeatedly failing messages
