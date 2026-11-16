# Specification — SPEC-20261116-mariofonteles-servicebus-intake-checks: Service Bus intake content checks and optional duplicate detection

**Work item:** SPEC-20261116-mariofonteles-servicebus-intake-checks · **Type:** Spec-defined work
**Inputs:** repository owner request of 2026-11-16 (content checks in the Service Bus input executor; optional duplicate detection on the Service Bus queues in the Bicep and Terraform modules) · **Backlog links:** none
**Context packs:** none
**Authority:** Once `Ready`, this spec is the only authoritative definition of the work item.
**Status:** Ready (revision 2) — approved by the repository owner's delegate (conductor) on 2026-11-16 under the autonomous-execution instruction (DEC-20261116-mariofonteles-scenario-b-autonomous); revision 2 (SCR-SPEC-20261116-mariofonteles-servicebus-intake-checks-1, duplicate detection on by default) approved by the repository owner on 2026-11-16 · **Supersedes:** none (extends SPEC-20261110-mariofonteles-servicebus-connector without changing its acceptance scenarios) · **Owner:** mariofonteles · **Created:** 2026-11-16 · **Last updated:** 2026-11-16
**Constitution:** 1.0.0

---

## 1. Summary

The Service Bus input executor already isolates messages that cannot be mapped (body not JSON when JSON is required, invalid blob reference). It does not isolate messages that are well-formed but semantically incomplete, for example an incident event from an automation workflow that lacks its identifier or severity; such messages start executions that fail later, far from the cause. Pipeline builders need to declare, per pipeline, which fields a message must carry and, optionally, a JSON schema it must satisfy, so that a non-conforming message is moved to the dead-letter queue at intake with a specific reason that names what is wrong without exposing its content.

Operators also need to stop producers' retries from creating duplicate executions. Service Bus can discard a message whose message ID was already seen within a time window, but only when the queue is created with that option. The outcome is proven when (1) a message missing a required field or violating the schema is dead-lettered with reason `ContentValidationFailed` and a description that names only the failing locations, while valid messages and pipelines without the new settings behave exactly as before, and (2) the deployment can create the input and output queues with duplicate detection when the operator opts in, and is unchanged otherwise.

## 2. User scenarios

### Scenario 1 — Reject incomplete messages at intake (Priority: P1)

A pipeline builder lists the fields every message must carry (dotted paths into the JSON body, for example `incident.id` and `severity`). A message that lacks one of them, or carries it empty, is dead-lettered with reason `ContentValidationFailed` and a description that lists the missing paths. No execution is created for it.

- **Why this priority:** it is the smallest change that stops incomplete events from reaching the pipeline, and it needs no schema authoring.
- **Independent test:** library unit tests with mocked receiver and messages (missing, empty, present fields; dead-lettering on and off).

### Scenario 2 — Validate messages against a JSON schema (Priority: P2)

A pipeline builder provides a JSON schema (inline object or JSON text, which may come from an environment variable). A message that does not conform is dead-lettered with reason `ContentValidationFailed` and a description that lists the failing message locations and schema locations. An invalid schema is reported when the executor is created, not when the first message arrives.

- **Why this priority:** covers type, enumeration, and structure rules that a field list cannot express; builds on Scenario 1's settlement behavior.
- **Independent test:** library unit tests (conforming and non-conforming messages, invalid schema setting).

### Scenario 3 — Opt in to duplicate detection on the deployed queues (Priority: P2)

An operator who expects producers to resend messages sets an azd environment value before the queues are created. The deployment then creates the input and output queues with duplicate detection and the configured history window. Without the value, the deployment is exactly as before.

- **Why this priority:** prevents duplicate executions caused by producer retries; optional because it applies only at queue creation and affects throughput.
- **Independent test:** Bicep build and lint, inspection of the compiled template for the enabled and disabled cases.

### Scenario 4 — Same option in the Terraform module (Priority: P3)

A platform team that provisions the Service Bus resources with the ContentFlow Terraform module sets the same option through module variables.

- **Why this priority:** keeps the Terraform module equivalent to the Bicep deployment.
- **Independent test:** `terraform fmt -check` and `terraform validate` of the module; review of the queue arguments and the variable validation.

## 3. Acceptance scenarios

| ID | Scenario | Given | When | Then | Origin |
|---|---|---|---|---|---|
| AC-01 | Missing required field is isolated | An input executor with `required_fields: ["incident.id", "severity"]` and dead-lettering enabled (default) | It receives a JSON message without `incident.id` | The message is dead-lettered with reason `ContentValidationFailed` and a description that names `incident.id` and contains no field value or other message content; no content item is yielded and no execution is created for it | request |
| AC-02 | Empty required field is isolated | The same executor | It receives a message whose `severity` is `null`, an empty or whitespace-only string, an empty list, or an empty object | The message is dead-lettered with reason `ContentValidationFailed` and a description that names `severity` only | derived |
| AC-03 | Schema violation is isolated | An input executor with a `json_schema` that requires `severity` to be one of a fixed set of values | It receives a message whose `severity` is outside that set | The message is dead-lettered with reason `ContentValidationFailed` and a description that names the failing message location (`/severity`) and schema location (`#/properties/severity/enum`) and contains neither the received value nor the allowed values | request |
| AC-04 | Valid message is processed unchanged | An input executor with `required_fields` and `json_schema` | It receives a message that satisfies both | The yielded content item is identical to the one produced without the settings (same identifier, body, and metadata), and the message is completed only after the hand-off, as today | request |
| AC-05 | No settings, no change | An input executor without `required_fields` and `json_schema` | It receives any message, including one that would fail the checks of AC-01 | Mapping, settlement, and dead-letter reasons are exactly as before this work item; the existing Service Bus input tests pass unchanged | request |
| AC-06 | Abandon instead of dead-letter | An input executor with `required_fields` and `dead_letter_invalid_messages: false` | It receives a message missing a required field | The message is abandoned (not dead-lettered, not completed) and no execution is created for it | request |
| AC-07 | Invalid schema fails at initialization | An input executor configured with a `json_schema` that is not valid JSON text, not an object, not a valid JSON schema, or contains a `$ref` that cannot be resolved inside the schema itself (remote or missing reference) | The executor is created | Creation fails with an error that names the executor and the `json_schema` setting and does not contain the schema content; no message is received | request |
| AC-08 | Invalid field list fails at initialization | An input executor whose `required_fields` is not a list of non-empty dotted paths (or a comma-separated text of them) | The executor is created | Creation fails with an error that names the executor and the `required_fields` setting | derived |
| AC-09 | No content in descriptions or logs | A message that fails the checks and carries a distinctive value in the failing field and in other fields | It is rejected | Neither the dead-letter description nor any log record emitted by the executor contains that value or any other part of the message body | request |
| AC-10 | Description stays within Service Bus limits | A message that fails many checks at once (for example 50 missing fields) | It is rejected | The description lists at most 10 failures followed by the number of omitted failures, and is never longer than 4,096 characters | request |
| AC-11 | Non-JSON body with checks configured | An input executor with content checks and `require_json_body: false` | It receives a body that is not valid JSON | The message is dead-lettered with reason `ContentValidationFailed` and the description states that the body is not a JSON document; with `require_json_body: true` the existing reason `InvalidMessage` applies | derived |
| AC-12 | Inline test runs skip invalid messages | An input executor with content checks run in-process (API test run) | It peeks messages, one of which fails the checks | The failing message is not returned and no message is received or settled | derived |
| AC-13 | Settings are discoverable | ContentFlow starts with the updated catalog | A user opens the Service Bus input executor settings | `required_fields` and `json_schema` are listed with title, description, type, and default; `json_schema` accepts an object, JSON text, or a `${ENV_VAR}` reference holding JSON text | derived |
| AC-14 | Duplicate detection can be turned off | A deployment with `SERVICE_BUS_DUPLICATE_DETECTION=false` (Terraform: `requires_duplicate_detection = false`), with the Service Bus connector enabled | Provisioning runs | The input and output queues receive exactly the same properties as before this work item (no duplicate detection; the existing 10-minute window default), so a deployment whose queues were created without detection is unchanged; the template builds and lints without new warnings | request (SCR-…-1) |
| AC-15 | Duplicate detection on by default | A deployment without `SERVICE_BUS_DUPLICATE_DETECTION` (or with it set to `true`) and an optional `SERVICE_BUS_DUPLICATE_DETECTION_WINDOW` (default `PT10M`), with the connector enabled, in basic or AI Landing Zone integrated mode | Provisioning creates the queues | Both the input and the output queue are created with duplicate detection and the configured history window; the template builds and lints without new warnings | request (SCR-…-1) |
| AC-16 | azd inputs do not collide and do not prompt | The parameters file and the deployment outputs | The azd mapping is reviewed | `SERVICE_BUS_DUPLICATE_DETECTION` and `SERVICE_BUS_DUPLICATE_DETECTION_WINDOW` map to the two new parameters with defaults `true` and `PT10M`, azd does not prompt for them, and neither name equals any deployment output name | request (SCR-…-1) |
| AC-17 | Terraform parity | The Terraform Service Bus module with `requires_duplicate_detection` and `duplicate_detection_history_time_window` | It is formatted and validated, and its queue arguments are reviewed | `fmt -check` and `validate` pass; `requires_duplicate_detection` defaults to true; both queues use the two values when detection is enabled and keep the provider defaults when it is disabled; a window that is not an ISO 8601 duration between 20 seconds and 7 days is rejected by the variable validation | request (SCR-…-1) |
| AC-18 | Limitations are documented | The infrastructure guide, the connector sample guide, and the Terraform module guide | An operator reads the Service Bus sections | They state that duplicate detection is on by default and the accepted values of `SERVICE_BUS_DUPLICATE_DETECTION` (`true` or `false`), that duplicate detection can only be set when a queue is created (changing it on existing queues fails provisioning with error 40000, so deployments whose queues were created without it set the value to `false`, or recreate the queues or use new queue names; Terraform replaces the queue), that producers must set the message ID to a business key, that the Basic tier does not support it (the module deploys Standard or Premium), and that the window affects throughput; they also describe `required_fields`, `json_schema`, and the `ContentValidationFailed` reason | request (SCR-…-1) |
| AC-19 | Solution-agnostic repository | The completed change | The repository is searched | No customer-, tenant-, or engagement-specific names appear in code, infrastructure, samples, documentation, or this work item | request |

### Edge cases

- Required path traverses a value that is not an object (for example `incident` is a string) → the path is missing → AC-01.
- Required field holds `0` or `false` → present (only `null`, empty or whitespace-only strings, empty lists, and empty objects count as empty) → AC-02.
- Both settings configured and both fail → one dead-letter with every failure listed (required fields first, then schema failures), subject to AC-10 → AC-01, AC-03.
- Schema `required` keyword fails → the missing property is reported as its message location (`/incident/id`) with the schema location of the `required` keyword → AC-03.
- Schema failure under a key that the schema does not name in `properties` (for example a value reached through `additionalProperties` or `patternProperties`) → that key is replaced by `*` in the reported location, so no message key appears; location segments are escaped per RFC 6901 (`~0`, `~1`) → AC-09.
- Body that is not valid UTF-8 with content checks configured → rejected with the existing reason `InvalidMessage`, as today (FR-006) → AC-11.
- Message body is a JSON array or scalar and `required_fields` is set → every required path is missing → AC-01.
- `parse_json_body: false` → checks still run against the parsed JSON, and the content keeps the body as text, as today → AC-04.
- Content checks and a blob reference both configured → content checks run first; a message failing them is rejected with `ContentValidationFailed` → AC-01.
- Dead-lettering itself fails (lock lost) → the message is redelivered, as today → AC-01.
- `SERVICE_BUS_DUPLICATE_DETECTION_WINDOW` set while detection is disabled → ignored; the queues keep their existing properties → AC-14.
- Detection switched on (or back off) for queues that already exist with the other setting → provisioning fails with Bad Request, sub code 40000 ("The value for the 'requiresDuplicateDetection' property of an existing Queue(or Topic) can't be changed", Microsoft Learn, Service Bus Resource Manager exceptions); the guides explain how to revert the azd value or recreate the queues or use new queue names → AC-18. (Corrected by the conductor on 2026-11-16 after the pre-review; behavior of the deployment unchanged.)

## 4. Functional requirements

| ID | Requirement (MUST statement) | Covered by | Source |
|---|---|---|---|
| FR-001 | The input executor MUST accept an optional `required_fields` setting (list of dotted paths into the parsed JSON body, or comma-separated text) and treat a message as failing when any path does not exist or holds an empty value (`null`, empty or whitespace-only string, empty list, empty object); an invalid setting MUST fail executor creation | AC-01, AC-02, AC-08 | request |
| FR-002 | The input executor MUST accept an optional `json_schema` setting (object or JSON text, including through `${ENV_VAR}`), check it when the executor is created (invalid JSON, non-object, invalid schema, or a `$ref` not resolvable inside the schema itself fails creation, with an error that does not contain the schema content), and treat a message whose parsed body does not conform as failing | AC-03, AC-07 | request |
| FR-003 | The content checks MUST run after the body is parsed and before the content item is created (and before blob reference mapping); when checks are configured, a body that is not JSON MUST fail them unless `require_json_body` already rejects it | AC-04, AC-11 | request |
| FR-004 | A message that fails the content checks MUST be dead-lettered with reason `ContentValidationFailed` when `dead_letter_invalid_messages` is true, and abandoned otherwise; no content item or execution MUST be created for it | AC-01, AC-02, AC-03, AC-06 | request |
| FR-005 | The dead-letter description MUST list only failing locations built from the configured required paths, the property names the schema declares, and array indexes (any other location segment replaced by `*`, segments escaped per RFC 6901), plus schema locations — never field values, message keys, allowed values, or other message content — list at most 10 failures plus the count of omitted ones, and not exceed 4,096 characters; log records MUST follow the same rule | AC-09, AC-10 | request |
| FR-006 | Without the new settings, and for messages that pass the checks, mapping, content, settlement, and dead-letter reasons MUST be unchanged; a body that is not valid UTF-8 MUST keep the existing `InvalidMessage` handling whether or not checks are configured | AC-04, AC-05, AC-11 | request |
| FR-007 | In-process (peek) runs MUST skip messages that fail the content checks without receiving or settling any message | AC-12 | derived |
| FR-008 | The executor catalog MUST declare `required_fields` and `json_schema` in the `azure_service_bus_input` settings schema, and the library MUST declare its JSON schema validation dependency directly | AC-13 | derived |
| FR-009 | The Bicep deployment MUST expose parameters for duplicate detection (boolean, default true, per SCR-…-1) and its history window (ISO 8601 duration, default `PT10M`, 20 seconds to 7 days) and apply them to the input and output queues when detection is enabled, leaving the queue properties unchanged when it is turned off, in both deployment modes | AC-14, AC-15 | request (SCR-…-1) |
| FR-010 | The azd parameters file MUST map `SERVICE_BUS_DUPLICATE_DETECTION` (default `true`) and `SERVICE_BUS_DUPLICATE_DETECTION_WINDOW` (default `PT10M`) to those parameters, without a prompt and without colliding with any deployment output name | AC-16 | request (SCR-…-1) |
| FR-011 | The Terraform Service Bus module MUST expose `requires_duplicate_detection` (default true, per SCR-…-1) and `duplicate_detection_history_time_window` (default `PT10M`, validated as an ISO 8601 duration between 20 seconds and 7 days) and apply them to both queues, keeping the provider defaults when detection is turned off | AC-17 | request (SCR-…-1) |
| FR-012 | The infrastructure guide, the connector sample guide, and the Terraform module guide MUST document the content-check settings, the `ContentValidationFailed` reason, and the duplicate-detection option with its limitations, without customer-specific content | AC-18, AC-19 | request |

## 5. Success criteria

| ID | Measurable outcome (technology-agnostic) | How it is measured |
|---|---|---|
| SC-001 | 100% of messages that fail the configured checks are isolated at intake with the specific reason and start no execution | Unit tests AC-01, AC-02, AC-03, AC-06, AC-11 |
| SC-002 | 0 occurrences of message values in dead-letter descriptions or executor log records for rejected messages | Unit test AC-09 with a sentinel value |
| SC-003 | A deployment that does not opt in sends the same queue properties as before the change | Compiled template inspection (AC-14) |
| SC-004 | Existing library tests keep passing (the known upstream failure `test_tsv_delimiter` excepted) | Full library test run |
| SC-005 | Every dead-letter description produced by the checks is at most 4,096 characters | Unit test AC-10 |

## 6. Key entities

| Entity | Represents | Key attributes and rules | Relationships |
|---|---|---|---|
| Content-check configuration | The intake contract a pipeline builder declares for messages | Required field paths (dotted, object keys only); optional JSON schema (self-contained) | Part of the input executor settings; evaluated against each parsed message body |
| Content-check failure | One reason a message does not meet the contract | Message location (configured dotted path, or JSON pointer whose segments are schema-declared property names or array indexes, others masked as `*`) and, for schema failures, schema location; never a value or message key | Listed in the dead-letter description of the rejected message |
| Rejected message | A message isolated at intake | Reason `ContentValidationFailed` (or the existing `InvalidMessage`), bounded description | Stays in the entity's dead-letter queue (or is redelivered when abandoned) |
| Duplicate-detection option | Operator choice for the deployed queues | Enabled flag (default on, per SCR-…-1), history window (default 10 minutes, 20 seconds to 7 days) | Applied to the input and output queues at creation |

## 7. Assumptions, dependencies, and scope

**Assumptions** (do not change user-visible behavior):
- Schemas are self-contained: a `$ref` must resolve inside the schema itself (local JSON pointer or anchor); remote documents are never fetched, and other references are rejected at initialization (AC-07).
- The schema dialect is the one the schema declares, otherwise the latest dialect supported by the validation library; `format` is an annotation and is not asserted.
- Path traversal uses object keys only, the same convention as `blob_reference_field`.
- Producers that rely on duplicate detection send each logical event with a stable message ID; ContentFlow does not assign producer message IDs.

**Dependencies:**
- SPEC-20261110-mariofonteles-servicebus-connector (completed): the input executor, its settlement model, and the Service Bus Bicep and Terraform modules.
- JSON schema validation library for Python — already installed in the development environment (version 4.26.0) through another dependency; declared directly by this work item.
- Service Bus Standard or Premium tier (duplicate detection is not available in Basic).

**Out of scope:**
- Message sessions, partitioned queues, topics and subscriptions created by the deployment.
- Changing any existing default (dead-letter behavior, queue lock duration, delivery count, SKU selection).
- Duplicate detection performed by ContentFlow itself; content checks in the output executor.
- Migrating existing queues (deleting or recreating them) — documented as an operator action.
- Live deployment tests (to be run in the integration-test session).

## 8. Clarifications

### Session 2026-11-16

Resolved by the repository owner's binding design decisions (brief of 2026-11-16):

- Q: Which content checks? → A: `required_fields` (dotted paths that must exist and be non-empty) and `json_schema` (object or JSON text, validated with a JSON schema library; schema errors fail at initialization) (FR-001, FR-002).
- Q: When do checks run? → A: after JSON parsing and before the content item is created; valid messages behave exactly as today; without the settings nothing changes (FR-003, FR-006).
- Q: How is a failing message settled? → A: dead-lettered with reason `ContentValidationFailed` when `dead_letter_invalid_messages` is true, otherwise abandoned as today (FR-004).
- Q: What may the description contain? → A: only failing paths or schema paths, never field values or payload content, truncated to Service Bus limits (FR-005).
- Q: Is the validation library a direct dependency? → A: yes, declared in the library manifest (FR-008).
- Q: How is duplicate detection exposed? → A: Bicep `serviceBusRequiresDuplicateDetection` (default false) and `serviceBusDuplicateDetectionWindow` (default `PT10M`, 20 seconds to 7 days) applied to the input and output queues; azd `SERVICE_BUS_DUPLICATE_DETECTION` and `SERVICE_BUS_DUPLICATE_DETECTION_WINDOW`, not colliding with output names; Terraform `requires_duplicate_detection` and `duplicate_detection_history_time_window`; disabled by default leaves the deployment unchanged (FR-009 to FR-011). **Superseded on 2026-11-16 by SCR-…-1: on by default; turning it off leaves the queues as before.**
- Q: What must the documentation state? → A: creation-time-only setting, message ID as business key, no Basic tier support, window affects throughput (FR-012).
- Q: Out of scope? → A: sessions, partitioned queues, changing existing defaults (section 7).

Drafting decisions (within the brief; to be confirmed at review):

- Q: Should the disabled case pass explicit `false` or omit the properties? → A: omit them. The Azure Verified Module used by the Service Bus module (namespace 0.17.1) always sends `requiresDuplicateDetection` (default `false`) and `duplicateDetectionHistoryTimeWindow` (default `PT10M`) for every queue, so omitting them sends the same values as today and as an explicit `false`; omitting also keeps a window value set without the flag from changing existing queues (AC-14).
- Q: Description limits? → A: at most 10 failures plus an omitted count, and at most 4,096 characters. The documented quota is 32 KB per message property and 64 KB for the whole header; 4,096 characters leaves headroom for the other headers (AC-10).
- Q: How are schema failures described without values? → A: message location as a JSON pointer plus schema location; the validator's own error messages are never used because they embed values (AC-03, AC-09).
- Q: What counts as empty? → A: `null`, empty or whitespace-only strings, empty lists, empty objects; `0` and `false` are present (AC-02).
- Q: Non-JSON body with checks configured? → A: fails the checks with `ContentValidationFailed`, unless `require_json_body` already rejects it with `InvalidMessage` (AC-11).
- Q: Where is the window range enforced? → A: by the Terraform variable validation; in Bicep by the parameter description and by the Service Bus resource provider at deployment, because Bicep has no duration parsing (AC-15, AC-17; plan decision D-04).
- Q: New azd outputs? → A: none; outputs stay unchanged, which also rules out any input/output name collision (AC-16).

The drafting decisions above were accepted by the conductor on 2026-11-16 (plan decisions D-01 to D-08).

Resolved by the pre-implementation analysis (conductor decisions, 2026-11-16):

- Q: Can a reported location reveal message keys (F-02)? → A: no. Location segments are kept only when they are property names declared under the schema's `properties` or array indexes; any other segment is replaced by `*`; segments are escaped per RFC 6901 (FR-005, AC-09 test with the sentinel placed in a key).
- Q: What happens with a `$ref` that cannot be resolved inside the schema (F-03)? → A: executor creation fails with an error naming `json_schema`, without its content (FR-002, AC-07).
- Q: Does a body that is not valid UTF-8 change handling when checks are configured (F-04)? → A: no; it keeps the existing `InvalidMessage` handling (FR-006, edge case, AC-11 test).
- Q: Which values does `SERVICE_BUS_DUPLICATE_DETECTION` accept (F-06)? → A: `true` or `false`, documented (AC-18).

## 9. Spec Change Requests

| ID | Date | Change | Reason | Decision owner | Status |
|---|---|---|---|---|---|
| SCR-SPEC-20261116-mariofonteles-servicebus-intake-checks-1 | 2026-11-16 | Duplicate detection is **on by default** in the provisioning step (Bicep, azd defaults, Terraform), with the 10-minute window default; operators can still turn it off. AC-14 to AC-18, FR-009 to FR-011 and the key entity updated | Repository owner request: the incident-triage pattern needs it, and no deployment of the connector exists yet, so no existing queue is affected; deployments whose queues were created without it must set `SERVICE_BUS_DUPLICATE_DETECTION=false` (or `requires_duplicate_detection = false`) to avoid the creation-time error 40000 | Repository owner (mariofonteles) | Accepted 2026-11-16 |

## 10. Review

| Round | Date | Revision | Reviewers (role and handle) | Outcome | Record |
|---|---|---|---|---|---|
| R1 | 2026-11-16 | working tree (uncommitted), after the pre-implementation analysis fixes F-02 to F-06 | Repository owner's delegate (conductor, Product Owner and architect roles) for mariofonteles, under DEC-20261116-mariofonteles-scenario-b-autonomous | Approved for planning and implementation; drafting decisions D-01 to D-08 accepted; F-07 and F-10 accepted as is; confirmation at code review | Conductor decision of 2026-11-16 (no separate review file; only the three work item files are written) |
| R2 | 2026-11-16 | revision 2 (SCR-…-1: duplicate detection on by default) | Repository owner (mariofonteles) | Approved: the owner requested the change in the delivery session | Owner instruction of 2026-11-16 |
