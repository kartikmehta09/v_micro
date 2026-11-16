# Specification — SPEC-20261110-mariofonteles-servicebus-connector: Azure Service Bus connector

**Work item:** SPEC-20261110-mariofonteles-servicebus-connector · **Type:** Spec-defined work
**Inputs:** repository owner request of 2026-11-10 (optional, use-case-agnostic Service Bus connector integrated with Bicep and Terraform, optional in the standard deployment, working in basic and AI Landing Zone integrated modes) · **Backlog links:** none
**Context packs:** none
**Authority:** Once `Ready`, this spec is the only authoritative definition of the work item.
**Status:** Ready · **Supersedes:** none · **Owner:** mariofonteles · **Created:** 2026-11-10 · **Last updated:** 2026-11-10
**Constitution:** 1.0.0

---

## 1. Summary

Pipeline builders need ContentFlow to consume work from, and publish results to, Azure Service Bus so that external systems can trigger content processing through durable messaging and receive outcomes asynchronously. Operators need the Service Bus resources to be an optional part of the standard ContentFlow deployment that works the same way in the basic and AI Landing Zone integrated modes. The outcome is proven when a message sent to a queue produces one ContentFlow execution, a pipeline publishes its results to a queue or topic, and the namespace is deployed only when the operator enables it.

## 2. User scenarios

### Scenario 1 — Trigger pipelines from Service Bus (Priority: P1)

A pipeline builder adds the Service Bus input executor to a pipeline attached to an enabled vault, pointing it at a queue or a topic subscription. An external producer sends a JSON message, optionally containing a reference to a payload already stored in Blob Storage. The worker turns each received message into an execution, and the message is settled only after the execution is safely queued.

- **Why this priority:** it is the core integration that lets other systems drive ContentFlow.
- **Independent test:** library unit tests of message mapping and acknowledgement, plus a send-and-observe check in a deployed environment.

### Scenario 2 — Publish pipeline results to Service Bus (Priority: P1)

A pipeline builder adds the Service Bus output executor at the end of a pipeline. Each processed content item is sent as a message (plain JSON or a CloudEvents envelope) to a queue or topic, so downstream consumers can act on the result.

- **Why this priority:** it closes the loop for asynchronous, decoupled integrations.
- **Independent test:** library unit tests of message construction and error handling.

### Scenario 3 — Deploy Service Bus as an optional component (Priority: P1)

During `azd up`, the operator is asked whether to deploy the Service Bus connector resources (or sets the azd environment value beforehand). When enabled, ContentFlow deploys the namespace, the default input and output queues, the role assignments, and the connection settings for the API and worker, using public endpoints in basic mode and a private endpoint with the AI Landing Zone private DNS zone in AI Landing Zone integrated mode. When disabled, the deployment is unchanged.

- **Why this priority:** without it the connector cannot be used in the standard deployment, including AI Landing Zone environments.
- **Independent test:** Bicep build and lint of both modes; review of the conditional resources and outputs.

### Scenario 4 — Provision the same resources with Terraform (Priority: P2)

A platform team that manages infrastructure with Terraform uses a ContentFlow Service Bus module that produces the same resources and outputs as the Bicep deployment for both modes.

- **Why this priority:** supports Terraform-based landing zones; the azd deployment remains Bicep.
- **Independent test:** `terraform fmt -check` and `terraform validate` of the module.

## 3. Acceptance scenarios

| ID | Scenario | Given | When | Then | Origin |
|---|---|---|---|---|---|
| AC-01 | Message triggers an execution | An enabled vault whose pipeline starts with the Service Bus input executor configured for a queue | A producer sends a JSON message | One processing task per received batch (default one message per batch) is queued with content holding the parsed body and the message metadata, and the message is completed only after the task is queued | request |
| AC-02 | Failed hand-off is retried | The input executor received a message | Creating or queuing the processing task fails, or the crawl ends before the batch is handed off | The message is abandoned, not completed, so Service Bus redelivers it and dead-letters it after its maximum delivery count | derived |
| AC-03 | Invalid messages are isolated | Messages that cannot be mapped (body not JSON while JSON is required, missing or disallowed blob reference) | The input executor receives them | Each is dead-lettered with a reason and description and no execution is created for it | derived |
| AC-04 | Claim-check payload | A message whose body contains a blob reference (URL or container/path object) for an allowed storage account | The input executor maps it | The content identifier carries the container, path, and file name so the existing blob content retriever can fetch the payload | request |
| AC-05 | Topic subscription source | The input executor is configured with a topic and subscription | Messages arrive on the subscription | They are processed exactly as queue messages | derived |
| AC-06 | Idle source creates no records | The queue or subscription is empty | The input executor polls | No execution record is created | derived |
| AC-07 | Inline test runs never consume messages | The pipeline is run in-process (API test run) | The input executor processes input | Messages are peeked, not received or settled | derived |
| AC-08 | Publish results | A pipeline with the Service Bus output executor configured for a queue or topic | A content item reaches the executor | One message is sent with JSON (default) or CloudEvents format, a deterministic message ID, optional subject, correlation ID, application properties, and time to live, and the send result is recorded in the content summary data | request |
| AC-09 | Publish failure is visible | The send fails (for example authorization or size) | The output executor processes the item | The error is recorded in the content summary data and raised, following the same error semantics as the blob output executor | derived |
| AC-10 | Executors are discoverable | ContentFlow starts with the updated catalog | A user opens the executor catalog | Both executors are listed with their settings schema, and namespace and entity settings accept `${ENV_VAR}` values | derived |
| AC-11 | Optional deployment prompt | A new azd environment without the Service Bus setting | The operator runs `azd up` | azd asks whether to deploy the Service Bus connector; answering no leaves the deployment unchanged; the choice can be preset with an azd environment value | request |
| AC-12 | Basic mode deployment | Basic mode with Service Bus enabled | Provisioning runs | A Standard namespace (public endpoint, local authentication disabled), the input and output queues, Data Sender and Data Receiver roles for the ContentFlow identity (and the deploying principal when known), API and worker connection settings, and azd outputs are created | request |
| AC-13 | AI Landing Zone mode deployment | AI Landing Zone integrated mode with Service Bus enabled and the Service Bus private DNS zone ID set | Provisioning runs | A Premium namespace with public network access disabled, a private endpoint in the landing zone private endpoint subnet registered in the existing private DNS zone, the queues, roles, connection settings, and outputs are created | request |
| AC-14 | Missing AILZ prerequisite fails fast | AI Landing Zone integrated mode with Service Bus enabled but no Service Bus private DNS zone ID | Provisioning runs | The deployment stops with a message naming the missing value and how to provide it | request |
| AC-15 | AILZ helper discovers the zone | An AI Landing Zone resource group that contains `privatelink.servicebus.windows.net` | The operator runs the AILZ helper script | The zone ID is written to the generated file and, with `--auto-set`, to the azd environment | request |
| AC-16 | Terraform parity | The Terraform module with mode, names, principals, and (for AI Landing Zone mode) subnet and DNS zone inputs | It is validated and planned | It defines the same namespace, queues, roles, private endpoint behavior, and outputs as the Bicep module, and rejects an AI Landing Zone configuration without its prerequisites | request |
| AC-17 | Existing behavior preserved | Pipelines using existing input executors | The source worker runs them | Their behavior is unchanged | derived |
| AC-18 | Solution-agnostic repository | The completed change | The repository is searched | No customer- or engagement-specific names appear in code, infrastructure, samples, or documentation | request |

### Edge cases

- Message without a message ID → a stable identifier is derived from its sequence number → AC-01.
- Message body is not JSON and JSON parsing is optional → the body is kept as text → AC-01.
- Producer sets a CloudEvents structured body → it is kept as received; the event data remains addressable by pipeline field paths → AC-01.
- Worker stops while messages are pending → pending messages are abandoned → AC-02.
- Blob reference to an account other than the allowed one → dead-lettered → AC-03.
- Output content larger than the namespace message size → send error recorded → AC-09.
- AI Landing Zone mode with Standard SKU requested → deployment stops (private endpoints need Premium) → AC-14.

## 4. Functional requirements

| ID | Requirement (MUST statement) | Covered by | Source |
|---|---|---|---|
| FR-001 | The library MUST provide a reusable Service Bus connector that authenticates with the ContentFlow Azure credential (managed identity) by default, optionally with a connection string, accepts a fully qualified namespace or a namespace name, supports AMQP or AMQP over WebSockets, and releases its clients on cleanup | AC-01, AC-08, AC-10 | request |
| FR-002 | The library MUST provide an input executor that receives messages from a queue or a topic subscription in peek-lock mode, in batches of a configurable size (default one message), up to a configurable maximum per crawl, and maps each message to a content item with the parsed body and message metadata | AC-01, AC-05, AC-06 | request |
| FR-003 | The input executor MUST complete messages only after the source worker confirms the processing task was queued, abandon them when the hand-off fails or the crawl ends without confirmation, and dead-letter messages it cannot map, with a reason | AC-02, AC-03 | derived |
| FR-004 | The input executor MUST map an optional blob reference from the message body to the content identifier (container, path, file name) and reject references outside a configured allowed storage account | AC-03, AC-04 | request |
| FR-005 | The input executor MUST peek, never receive or settle, when run in-process outside the source worker | AC-07 | derived |
| FR-006 | The input executor base class MUST offer optional acknowledgement and end-of-crawl hooks with no-op defaults, and the source worker MUST call them for every yielded batch and at the end of every crawl, including errors and stop requests | AC-01, AC-02, AC-17 | derived |
| FR-007 | The library MUST provide an output executor that sends one message per content item to a queue or topic with JSON or CloudEvents format, a deterministic templated message ID, optional subject, correlation, session, application properties, and time to live, and records the result in summary data | AC-08, AC-09 | request |
| FR-008 | Both executors MUST be registered in the executor catalog and exported by the library, with settings schemas following the catalog conventions | AC-10 | derived |
| FR-009 | The Bicep deployment MUST expose an `enableServiceBus` parameter that azd prompts for when the azd environment does not set it, and deploy no Service Bus resource or setting when it is false | AC-11 | request |
| FR-010 | When enabled, the Bicep deployment MUST deploy the namespace with an Azure Verified Module, the input and output queues (configurable names), local authentication disabled, Data Sender and Data Receiver roles for the ContentFlow identity and the deploying principal when known, the namespace and queue settings as API and worker environment variables, and azd outputs | AC-12, AC-13 | request |
| FR-011 | In AI Landing Zone integrated mode the namespace MUST use Premium, disable public network access, and use a private endpoint in the landing zone private endpoint subnet registered in the existing Service Bus private DNS zone; a missing zone ID or a non-Premium SKU MUST stop the deployment with an actionable message | AC-13, AC-14 | request |
| FR-012 | The AILZ helper script MUST discover the Service Bus private DNS zone and set its azd environment value | AC-15 | request |
| FR-013 | The repository MUST include a Terraform module equivalent to the Bicep Service Bus deployment for both modes | AC-16 | request |
| FR-014 | Documentation and a sample MUST describe the connector, the deployment option, the settings, and both modes, without customer-specific content | AC-11, AC-18 | request |

## 5. Success criteria

| ID | Measurable outcome (technology-agnostic) | How it is measured |
|---|---|---|
| SC-001 | No message is settled as complete unless its work was handed off; every failed hand-off is recoverable from the source | Unit tests of acknowledgement paths |
| SC-002 | A deployment with the option disabled contains no new resource or app setting; its Service Bus outputs are only the disabled flag and empty values | Template review of conditional resources and settings; Bicep build |
| SC-003 | The option works in both deployment modes from the same parameters | Bicep build and lint; Terraform validate |
| SC-004 | Existing library tests keep passing | `pytest` of `contentflow-lib/tests` |

## 6. Key entities

| Entity | Represents | Key attributes and rules | Relationships |
|---|---|---|---|
| Input message | A unit of work sent by an external producer | JSON body (or text), message ID, correlation ID, subject, application properties, delivery count; optional blob reference | Becomes one content item; settled by the input executor |
| Blob reference | Pointer to a payload already stored in Blob Storage | URL or `{container, path}` object; storage account must match the allowed account | Read by the existing blob content retriever |
| Output message | A processed content result | JSON content or selected field, or a CloudEvents envelope; deterministic message ID | Produced by the output executor |
| Service Bus deployment option | Operator choice for the optional component | Enabled flag, SKU, queue names, AILZ private DNS zone ID | Controls Bicep and Terraform resources and app settings |

## 7. Assumptions, dependencies, and scope

**Assumptions** (do not change user-visible behavior):
- The worker's existing vault scheduling, distributed lock, execution records, and Storage Queue hand-off remain the execution path; Service Bus is an input source and an output destination.
- External producers have network access and Data Sender rights to the namespace; in AI Landing Zone mode they reach it privately.
- Service Bus lock duration, maximum delivery count, and dead-lettering are configured on the entity; defaults are deployed for the created queues.

**Dependencies:**
- `azure-servicebus` Python SDK — available on PyPI.
- Azure Verified Module `avm/res/service-bus/namespace` — available in the public registry.
- `privatelink.servicebus.windows.net` private DNS zone in the AI Landing Zone — provided by the landing zone owner.

**Out of scope:**
- Message sessions and ordered processing; scheduled messages; transactions.
- Creating private DNS zones in AI Landing Zone mode (the landing zone owns them).
- Porting the rest of ContentFlow infrastructure to Terraform or adding a Terraform azd provider.
- Producer-side integrations and downstream consumers; customer-specific tools.
- Integration testing against a live subscription (to be agreed separately).

## 8. Clarifications

### Session 2026-11-10

- Q: How should Terraform be covered when ContentFlow has no Terraform today? → A: a standalone, reusable Terraform module for the Service Bus resources, equivalent to the Bicep module; azd keeps using Bicep (decided by the repository owner under the autonomous-execution instruction; applied to FR-013, AC-16).
- Q: In AI Landing Zone mode, who provides the Service Bus private DNS zone? → A: the landing zone; ContentFlow uses the existing zone, the helper script discovers it, and deployment fails fast when it is missing (decided by the repository owner under the autonomous-execution instruction; applied to FR-011, FR-012, AC-14, AC-15).
- Q: How do the API and worker receive the Service Bus settings in AI Landing Zone mode, where App Configuration keys depend on a post-provision hook? → A: as Container Apps environment variables set by Bicep in both modes, referenced from pipelines with `${ENV_VAR}` (derived from the repository, applied to FR-010).
- Q: Bicep outputs cannot be conditional; what may a disabled deployment output? → A: `SERVICE_BUS_ENABLED=false` and empty Service Bus values, with no resource or app setting (found by the pre-review analysis; decided by the repository owner under the autonomous-execution instruction; applied to SC-002 in review round R2).

## 9. Spec Change Requests

None.

## 10. Review

| Round | Date | Revision | Reviewers (role and handle) | Outcome | Record |
|---|---|---|---|---|---|
| R1 | 2026-11-10 | working tree (uncommitted) | Repository owner (Product Owner and architect roles) — mariofonteles, via autonomous-execution instruction | Approved for implementation; confirmation at code review | [review.md](review.md) |
| R2 | 2026-11-10 | commit 27fce4f + SC-002 wording | Repository owner — mariofonteles, via autonomous-execution instruction | SC-002 clarified (outputs); no behavior change; confirmation at code review | [review.md](review.md) |
