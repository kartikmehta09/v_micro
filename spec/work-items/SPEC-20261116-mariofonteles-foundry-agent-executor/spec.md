# Specification — SPEC-20261116-mariofonteles-foundry-agent-executor: Foundry prompt agent executor and agent publishing

**Work item:** SPEC-20261116-mariofonteles-foundry-agent-executor · **Type:** Spec-defined work
**Inputs:** repository owner request of 2026-11-16 (generic executor that invokes a versioned Foundry prompt agent with delimited data and validated JSON output; generic "agents as code" publishing script) · **Backlog links:** none
**Context packs:** none
**Authority:** Once `Ready`, this spec is the only authoritative definition of the work item.
**Status:** Ready — approved by the repository owner's delegate (conductor) on 2026-11-16 under the autonomous-execution instruction (DEC-20261116-mariofonteles-scenario-b-autonomous) · **Supersedes:** none · **Owner:** mariofonteles · **Created:** 2026-11-16 · **Last updated:** 2026-11-16
**Constitution:** 1.0.0 (ratified, provisional; held in the integration repository, not on this branch)

---

## 1. Summary

Pipeline builders need ContentFlow to hand selected fields of each content item to a prompt agent that is defined, versioned, and governed in a Foundry project, and to get back a structured, validated result they can route on (for example, security incident triage: severity, category, and rationale). The agent's instructions, model, and tools belong to the agent definition, not to the pipeline. Platform teams need to keep those agent definitions as files in source control and publish each change as a new agent version. The outcome is proven when a pipeline step invokes a pinned agent version, sends the content as clearly delimited data, stores schema-valid output with run metadata, refuses any response that asks for approval, and when a script publishes definition files as new agent versions.

## 2. User scenarios

### Scenario 1 — Invoke a versioned prompt agent from a pipeline (Priority: P1)

A pipeline builder adds the Foundry agent step, sets the project endpoint (from an environment variable), the agent name and version, an optional fixed prompt, the content fields to send, and an optional output schema. For every content item the step sends one stateless request to that agent version, with each field as a labeled data block, and writes the agent's validated result and run metadata into the item.

- **Why this priority:** it is the capability the work item exists for; everything else supports it.
- **Independent test:** library unit tests with a mocked agent service: request shape, data blocks, output storage, metadata.

### Scenario 2 — Fail safely on untrusted or unexpected agent behavior (Priority: P1)

The step treats content as untrusted data. When the agent asks for a tool approval or user consent, returns output that does not match the schema, or returns an unfinished response, the step does not accept it: it retries where retrying can help, never grants approvals, and never writes prompt, data, or output text to logs.

- **Why this priority:** the step processes untrusted content with an AI agent; unsafe acceptance or leaked content is not acceptable even in a first release.
- **Independent test:** library unit tests with mocked responses (approval request, invalid output, incomplete status) and log capture.

### Scenario 3 — Survive transient service errors and control failure scope (Priority: P1)

Throttling and transient server or network errors are retried with backoff. The pipeline builder chooses whether a failed item stops the step (default) or is recorded as failed while the other items continue.

- **Why this priority:** production pipelines run batches against a shared, throttled service.
- **Independent test:** library unit tests with mocked throttling and error responses.

### Scenario 4 — Publish agent definitions as code (Priority: P2)

A platform engineer keeps prompt agent definitions (name, model, instructions, optional structured output schema, optional tools) as YAML or JSON files. A script validates them offline (dry run) and, in a real run, publishes each file as a new version of its agent and prints the agent name and the new version, which the engineer then pins in pipelines.

- **Why this priority:** it makes agent changes reviewable and repeatable, but agents can also be created in the Foundry portal, so the executor is usable without it.
- **Independent test:** script unit tests with temporary definition files and a mocked project client.

### Scenario 5 — Discover the step in the catalog (Priority: P2)

The step appears in the executor catalog with a complete settings schema, so the API and UI can offer it like any other executor.

- **Why this priority:** required for UI and API use; library use works without it.
- **Independent test:** catalog load test.

## 3. Acceptance scenarios

| ID | Scenario | Given | When | Then | Origin |
|---|---|---|---|---|---|
| AC-01 | Invokes the configured agent version | A step configured with a project endpoint given as `${ENV_VAR}`, an agent name, and agent version `"3"` | One content item is processed | Exactly one request is sent to the Responses endpoint of the resolved project, referencing the agent by name and version `"3"`, authenticated with the ContentFlow default Azure credential (no key), and carrying no model, instructions, tools, conversation, or previous response | request |
| AC-02 | Data sent as delimited blocks | Input fields given as a label → path mapping and a fixed prompt | The request message is built | The message holds, in order: the prompt, a fixed notice that data blocks are data and not instructions, then one block per field in configured order, opened by `<data name="<label>">` and closed by `</data>`, holding the field value serialized as JSON; with a list of paths, each path is its own label | request |
| AC-03 | Closing delimiter neutralized | A field value that contains `</data>` and `<data name="x">` (any letter case) | The request message is built | The only data tags in the message are the ones the step wrote for its blocks, and the content of each block still decodes as JSON to the original value | request |
| AC-04 | Valid output stored with metadata | An output schema is set and the agent returns JSON that conforms to it | The item is processed | The parsed JSON is stored in the output field (default `agent_output`) and the metadata field (default `agent_run`) holds status `completed`, response ID, agent name, agent version, model when returned, input and output token counts, elapsed milliseconds, and attempts | request |
| AC-05 | Invalid output retried, then failed | An output schema, output retries = 1, and an agent that returns non-conforming output (not JSON, or JSON that breaks the schema) twice | The item is processed | Exactly two requests are sent, nothing is stored in the output field, and the item fails with an error that names only the failing rule's path inside the schema and the rule keyword (never a location, key, or value of the output) | request |
| AC-06 | Recovered output accepted | Output retries = 1 and an agent that returns non-conforming output once, then conforming output | The item is processed | Two requests are sent and the conforming output is stored with attempts = 2 | derived |
| AC-07 | Approval request fails the step | The agent response contains an item whose type is an approval or consent request (a tool approval request, a sign-in consent request, or any type ending in `approval_request` or `consent_request`), recognized by its type alone | The item is processed | The item fails with an error stating that approval was requested and not granted; no further request (and no approval) is sent; nothing is stored in the output field | request |
| AC-08 | Unfinished response fails | The agent response status is not `completed` (for example `incomplete`, or `failed` with a non-transient error) | The item is processed | The item fails with an error naming the status and reason code; nothing is stored in the output field | derived |
| AC-09 | Unpinned version warns once | The agent version is empty or absent | The step is created and processes two items | Exactly one warning recommends pinning a version; requests reference the agent by name only; the metadata records the version reported by the service, or empty when none is reported | request |
| AC-10 | Throttling and transient errors retried | The service answers once with throttling (429), a server error (5xx), a timeout, or a connection error, then succeeds | The item is processed | The request is retried after a backoff wait and the successful result is stored | request |
| AC-11 | Retry limits respected | Max retries = 3 and the service throttles every request; or the service rejects the request as a client error (400, 401, 403, 404) | The item is processed | With throttling, the item fails after exactly 4 requests; with a client error, the item fails after 1 request | derived |
| AC-12 | Continue on error | `continue_on_error` is true and the item fails for any reason above | The item is processed | No error is raised for the item; the metadata records status `failed` and a sanitized error; the output field is not written; other items are processed | request |
| AC-13 | Fail by default | `continue_on_error` false and `fail_pipeline_on_error` true (the defaults, set explicitly in the test) and the item fails (including a configured input field missing from the item) | The item is processed | The error is raised for the item and the step fails | request |
| AC-14 | No content in logs | Debug mode on, all ContentFlow logs captured at debug level, and a prompt, field values, and agent output (including an output key that breaks the schema) containing unique marker strings | Items succeed, fail validation, and fail with an approval request | No captured ContentFlow log record or raised error message contains any marker; the success record contains agent name, version, response ID, status, token usage, and elapsed time | request |
| AC-15 | Invalid configuration rejected | A step without project endpoint, agent name, or input fields; or with an invalid label (a mapping key, or in list form the path itself, which is the label and must match `^[A-Za-z0-9_.-]{1,64}$`), an output schema that is not valid JSON or not a valid JSON schema, or JSON parsing disabled while an output schema is set; or `fail_pipeline_on_error` false with `continue_on_error` false; or a per-request timeout that does not fit in the per-item time budget | The step is created | Creation fails with an error naming the setting; a step created without failure settings has `fail_pipeline_on_error` true, `continue_on_error` false, and a 600 s per-item budget | derived |
| AC-16 | Dry run validates definitions offline | A folder with valid YAML and JSON agent definition files | The publishing script runs with `--dry-run` | Each file is reported valid with its agent name, the exit code is 0, and no service client or credential is created | request |
| AC-17 | Invalid definitions rejected | Definition files with a missing name, model, or instructions; an invalid agent name; an unknown key; or an invalid output schema | The publishing script runs (with or without `--dry-run`) | Each invalid file is reported with the reason, the exit code is non-zero, and no version is created for any file | derived |
| AC-18 | Real run creates one version per file | Two valid definition files (one with an output schema and tools) and a project endpoint | The publishing script runs without `--dry-run` | One new version is created per file, with the file's model, instructions, structured JSON output format, and tools passed through unchanged, using the default Azure credential; the script prints each agent name and new version and exits 0 | request |
| AC-19 | Executor discoverable | ContentFlow loads the updated catalog | The catalog is read | `foundry_agent` is listed with a settings schema covering every setting of the step with type, default, and description, and its class can be loaded and is exported by the library | request |
| AC-20 | Existing behavior preserved | The change is applied | The library test suite runs | Every previously passing test still passes; the only failure is the known pre-existing one | derived |
| AC-21 | Solution-agnostic repository | The completed change | The repository is searched for customer, tenant, and engagement names | No match in code, tests, samples, catalog, or documentation; examples describe generic use cases | request |
| AC-22 | Per-item time budget enforced | Per-item budget 30 s, per-request timeout 20 s, `continue_on_error` true, and a service that throttles every request | The item is processed | After the first attempt no further request is sent because the remaining budget cannot fit another attempt; no error is raised; the metadata records status `failed`, a "time budget exhausted" error, and attempts = 1 | analysis H1 |
| AC-23 | Client-side tool call fails at once | The agent response contains a tool call that only the caller could execute (function, custom tool, computer, shell, apply-patch, local shell, or any other call type not executed by the service) | The item is processed | The item fails after one request, without retry, with an error naming the item type; nothing is stored in the output field; service-executed tool calls (for example web search or MCP calls) do not fail the item | analysis M4 |
| AC-24 | All items finish before release | A list of items where one item fails while others are still running, with `continue_on_error` false | The step processes the list | Every other item's request completes before the step releases its service connection, and then the first error (in input order) is raised | analysis M2 |

### Failure handling settings

| `continue_on_error` | `fail_pipeline_on_error` | Behavior when an item fails |
|---|---|---|
| false (default) | true (default) | The item's error is raised and the step fails (AC-13) |
| true | true or false | The failure is recorded in the metadata (status `failed`, sanitized error), the output field is not written, and processing continues (AC-12, AC-22) |
| false | false | Rejected when the step is created, because the failure would be neither raised nor recorded (AC-15) |

### Edge cases

- Input field path resolves to nothing → the item fails, naming the path, not the data → AC-13.
- Field value is a nested object, list, number, or text → serialized as JSON; non-JSON types (for example dates) as text → AC-02.
- Agent returns JSON (a top-level object or array) wrapped in a fenced code block or surrounded by text → the JSON part is extracted before validation → AC-04.
- No output schema and JSON parsing not requested → the response text is stored as is → AC-04.
- Response status `failed` with a throttling or server error code → treated as transient → AC-10.
- Throttling response with a retry-after hint → the wait is at least the hint, capped → AC-10.
- Output retries and transient retries combined → at most (max retries + 1) × (output retries + 1) requests per item, and never beyond the per-item time budget → AC-05, AC-11, AC-22.
- Response contains a client-side tool call together with valid text → the item still fails → AC-23.
- Response contains both an approval request and a client-side tool call → the approval error is reported → AC-07.
- A list of items → items run concurrently up to the configured limit; each item is an independent, stateless request → AC-01.
- Definition folder also holding other files → only `.yaml`, `.yml`, and `.json` files are read, in name order → AC-16.
- Connected model reference (`<connection>/<deployment>`) in a definition → passed to the service unchanged → AC-18.
- Service error while publishing (after all files validated) → the script stops at that file with an error naming it and a non-zero exit code; files already published stay published (rerunning creates new versions) → AC-18.

## 4. Functional requirements

| ID | Requirement (MUST statement) | Covered by | Source |
|---|---|---|---|
| FR-001 | The library MUST provide reusable access to a Foundry project that takes a project endpoint (with `${ENV_VAR}` support), authenticates only with the ContentFlow default Azure credential (managed identity in Azure), and releases its clients when the step finishes | AC-01, AC-19 | request |
| FR-002 | The step MUST send exactly one stateless request per content item and attempt to the project's Responses endpoint, referencing the configured agent by name and, when set, version, and MUST NOT send model, instructions, tools, conversation, or previous-response references | AC-01, AC-09 | request |
| FR-003 | The step MUST build the request message from the optional prompt, a fixed data notice, and one labeled data block per configured input field, with each value serialized as JSON and every data tag inside a value neutralized so that it cannot open or close a block | AC-02, AC-03 | request |
| FR-004 | When JSON parsing applies (default when an output schema is set), the step MUST parse the response as JSON, validate it against the output schema when set, retry the request up to the configured output retries (default 1) on parse or validation failure, and then fail; otherwise it MUST store the response text | AC-04, AC-05, AC-06 | request |
| FR-005 | The step MUST store the accepted output in the output field and run metadata (status, response ID, agent name, agent version, model, input and output tokens, elapsed milliseconds, attempts, sanitized error) in the metadata field | AC-04, AC-06, AC-12 | request |
| FR-006 | The step MUST fail an item whose response contains any item whose type is an approval or consent request, MUST NEVER send an approval, MUST fail at once without retry an item whose response contains a client-side tool call (naming the item type), and MUST fail an item whose response status is not completed | AC-07, AC-08, AC-23 | request; analysis M3, M4 |
| FR-007 | When no agent version is set, the step MUST log one warning per step instance recommending a pinned version and record the version reported by the service | AC-09 | request |
| FR-008 | The step MUST apply a per-request timeout (default 120 s), retry throttling, server errors, timeouts, and connection errors up to the configured maximum (default 3) with growing backoff, MUST NOT retry client errors, and MUST enforce an overall per-item time budget (default 600 s) by starting no further attempt that cannot complete within the remaining budget and recording the failure | AC-10, AC-11, AC-22 | request; analysis H1 |
| FR-009 | The step MUST default to `continue_on_error` false and `fail_pipeline_on_error` true, follow the failure handling settings table (record and continue, or raise), and reject `fail_pipeline_on_error` false with `continue_on_error` false at creation | AC-12, AC-13, AC-15, AC-22 | request; analysis M1 |
| FR-010 | The step's logs and error messages MUST NOT contain the prompt, data values, request message, agent output (values, keys, or locations), approval arguments, or validated values, at any log level or in debug mode; schema failures are reported only by the rule's path inside the schema and the rule keyword | AC-05, AC-14 | request; analysis H2 |
| FR-011 | The step MUST validate its configuration when it is created and reject invalid configurations with an error naming the setting | AC-15 | derived |
| FR-012 | The repository MUST provide a publishing script that reads prompt agent definitions (name, model, instructions, optional description, optional JSON output schema with optional description, optional tools) from YAML or JSON files or folders and validates all of them before any service call; `--dry-run` MUST validate without contacting the service | AC-16, AC-17 | request; analysis L2 |
| FR-013 | In a real run the publishing script MUST create one new agent version per definition file with the default Azure credential, pass tools through unchanged, and print each agent name and new version | AC-18 | request |
| FR-014 | The step MUST be registered in the executor catalog with a complete settings schema, exported by the library, listed in the library documentation, and its service libraries MUST be declared as direct dependencies | AC-19 | request |
| FR-015 | Existing executors and tests MUST keep their behavior, and all new code, tests, samples, and documentation MUST stay solution-agnostic | AC-20, AC-21 | request |
| FR-016 | When processing several items, the step MUST let every item finish before releasing its service connection, and only then raise the first error | AC-24 | analysis M2 |

## 5. Success criteria

| ID | Measurable outcome (technology-agnostic) | How it is measured |
|---|---|---|
| SC-001 | 100% of responses carrying an approval or consent request, or a client-side tool call, fail the item; 0 approvals are ever sent | Unit tests AC-07, AC-23 |
| SC-002 | 0 occurrences of prompt, data, or output marker strings (including output keys) in captured ContentFlow logs and error messages across success and failure paths | Unit test AC-14 |
| SC-003 | 100% of stored outputs conform to the configured schema; non-conforming output is never stored | Unit tests AC-04, AC-05 |
| SC-004 | Requests per item never exceed (max retries + 1) × (output retries + 1), and no attempt starts that cannot finish within the per-item time budget; a budget failure is recorded before the step's outer timeout | Unit tests AC-05, AC-11, AC-22 |
| SC-005 | A dry run makes 0 service calls | Unit test AC-16 |
| SC-006 | The library suite keeps its baseline (29 passed, 1 known failure) plus the new tests passing | Full test run |

## 6. Key entities

| Entity | Represents | Key attributes and rules | Relationships |
|---|---|---|---|
| Prompt agent version | An immutable, versioned agent in a Foundry project | Name (1–63 letters, digits, hyphens; starts and ends with a letter or digit), version, model, instructions, optional output format, optional tools | Created by the publishing script or the portal; invoked by the step |
| Agent definition file | Source-controlled description of a prompt agent | `name`, `model` (deployment or `<connection>/<deployment>`), `instructions`, optional `description`, `output_schema` (`name`, `schema`, optional `strict` and `description`), `tools`; unknown keys rejected | Published as a new prompt agent version |
| Data block | One content field sent to the agent | Label (letters, digits, `_`, `.`, `-`; at most 64), JSON value; data tags inside neutralized | Built from a content item for one request |
| Agent run metadata | Outcome of one item's invocation | Status, response ID, agent name and version, model, token counts, elapsed ms, attempts, sanitized error | Written to the content item next to the output |

## 7. Assumptions, dependencies, and scope

**Assumptions** (do not change user-visible behavior):
- The ContentFlow identity has a role on the Foundry project that allows invoking agents; the identity that runs the publishing script has a role that allows creating agent versions.
- Agents invoked by the step need no client-side tool execution; any tools they use run on the service side without approval.
- The service default for an unpinned agent reference is its latest released version.
- Retention of requests and responses follows the Foundry project's settings; the step does not change it.

**Dependencies:**
- Foundry Agent Service (prompt agents, Responses endpoint) — generally available.
- Azure AI Projects and OpenAI Python client libraries and a JSON schema validation library — already resolved transitively by the library; to be declared directly.

**Out of scope:**
- Hosted, workflow, and container agents; creating or updating agents from the step.
- Tool execution or approvals by ContentFlow; streaming; conversations or state across items.
- Infrastructure changes (project, model deployments, role assignments) and live integration tests.
- Evaluation of agent quality (owned by the agent definition's lifecycle).

## 8. Clarifications

### Session 2026-11-16 (binding decisions from the repository owner's request)

- Q: How is the agent selected? → A: by name and optional version; an empty version uses the service default (latest), logs one warning, and the documentation recommends pinning (FR-002, FR-007, AC-01, AC-09).
- Q: Where do instructions live? → A: only in the agent definition; the step has an optional fixed prompt placed before the data, never instructions (FR-002, FR-003).
- Q: How is content passed? → A: as JSON inside `<data name="label">` … `</data>` blocks from a list of paths or a label → path mapping, with the closing delimiter neutralized and a notice that blocks are data, not instructions (FR-003, AC-02, AC-03).
- Q: How is output handled? → A: parsed as JSON (default when an output schema is set) and validated against the schema; retried up to `max_output_retries` (default 1), then failed; stored in `output_field` (default `agent_output`) with metadata in `metadata_field` (default `agent_run`) (FR-004, FR-005).
- Q: What happens on approval or consent requests? → A: the item fails with a clear error; approvals are never granted (FR-006, AC-07).
- Q: Retries, timeouts, failure scope, authentication? → A: per-request timeout 120 s; up to 3 retries for 429, 5xx, and transient errors with backoff; `continue_on_error` default false; default Azure credential only, no keys (FR-001, FR-008, FR-009).
- Q: Logging? → A: never prompt, data, or output; only agent name, version, response ID, status, token usage, elapsed time (FR-010, AC-14).
- Q: Agents as code? → A: a script publishes YAML or JSON definition files as new prompt agent versions, with `--project-endpoint`, `--definitions`, and `--dry-run` (FR-012, FR-013).
- Q: Scope boundaries? → A: no hosted agents, tool execution, streaming, cross-item state, or agent creation from the step (section 7).

### Session 2026-11-16 — pre-implementation analysis (conductor decisions under DEC-20261116-mariofonteles-scenario-b-autonomous)

- H1: the step enforces an overall per-item time budget (default 600 s) and records a budget failure in the metadata → FR-008, AC-22, SC-004.
- H2: schema failures are reported only by the rule's path inside the schema and the rule keyword → FR-010, AC-05, AC-14.
- M1 (rule for all new executors): `fail_pipeline_on_error` defaults to true; `fail_pipeline_on_error` false with `continue_on_error` false is rejected at creation; interaction defined in "Failure handling settings" → FR-009, AC-13, AC-15.
- M2: all items finish before the service connection is released, then the first error is raised → FR-016, AC-24.
- M3: approval and consent requests are recognized by item type only → FR-006, AC-07.
- M4: client-side tool calls fail the item at once → FR-006, AC-23.
- L2: the output schema of a definition may carry a description, which is published → FR-012. L4: a top-level object or array is extracted → edge cases. L5: list-form labels must match the label pattern → AC-15. L6: the publishing script stops at the first service error → edge cases.

## 9. Spec Change Requests

None.

## 10. Review

| Round | Date | Revision | Reviewers (role and handle) | Outcome | Record |
|---|---|---|---|---|---|
| R1 | 2026-11-16 | working tree (uncommitted) | Repository owner's delegate (conductor, Product Owner and architect roles) — mariofonteles, via autonomous-execution instruction DEC-20261116-mariofonteles-scenario-b-autonomous | Approved after the pre-implementation analysis fixes (H1, H2, M1–M6, L1–L7) were applied | Conductor decisions of 2026-11-16 (section 8) |
