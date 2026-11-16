# Specification — SPEC-20261116-mariofonteles-http-request-executor: HTTP request executor

**Work item:** SPEC-20261116-mariofonteles-http-request-executor · **Type:** Spec-defined work
**Inputs:** repository owner request of 2026-11-16 (generic executor that calls an HTTP endpoint per content item — typically an Azure Logic App Request trigger or an Azure REST API — with Microsoft Entra authentication and the asynchronous 202-and-poll pattern, writing the result into the content item; binding design decisions recorded in section 8) · **Backlog links:** none
**Context packs:** none
**Authority:** Once `Ready`, this spec is the only authoritative definition of the work item.
**Status:** Ready — approved by the repository owner's delegate (conductor) on 2026-11-16 under the autonomous-execution instruction (DEC-20261116-mariofonteles-scenario-b-autonomous) · **Supersedes:** none · **Owner:** mariofonteles · **Created:** 2026-11-16 · **Last updated:** 2026-11-16
**Constitution:** 1.0.0

---

## 1. Summary

Pipeline builders need a pipeline step that hands each content item to an external HTTP endpoint — for example a workflow that performs security incident triage, an Azure Logic App, or an Azure management operation — and records what the endpoint answered, so downstream steps can act on it. The endpoint is called with the ContentFlow identity (no secrets in pipeline definitions), long-running operations that answer "accepted, poll here" are followed to completion, and failures produce a clear per-item result instead of silently breaking the pipeline. The outcome is proven when a configured step sends a request built from the item's data, stores the final response in the item, and never leaks credentials or calls a host it was not allowed to call.

## 2. User scenarios

### Scenario 1 — Call an endpoint per item and store the response (Priority: P1)

A pipeline builder adds the HTTP request step, sets the endpoint address (usually from an environment variable), the method, the Entra token scope, and which item fields form the request body. For every item, the step calls the endpoint with a bearer token for the ContentFlow identity and writes the outcome (status, HTTP status, body, error, elapsed time) to a configurable item field.

- **Why this priority:** it is the minimal useful slice: synchronous endpoints already work end to end.
- **Independent test:** unit tests against a local test endpoint with a fake identity.

### Scenario 2 — Follow long-running operations (Priority: P1)

The endpoint answers 202 Accepted with a status address (Location). The step polls that address with the same authentication (or without authorization when the address carries a shared access signature), waits as the endpoint asks (Retry-After) or at a configured interval, and stores the final answer, or a failed result when the operation takes longer than the configured limit. Status addresses on hosts that are not explicitly allowed are never called.

- **Why this priority:** Logic App asynchronous responses and Azure management operations use this pattern; without it the result is lost.
- **Independent test:** unit tests with a local endpoint that answers 202 before the final answer, with a simulated clock.

### Scenario 3 — Survive transient failures and control error propagation (Priority: P2)

Throttling (429), server errors (5xx), and network errors are retried with backoff. When the call finally fails, the step records a failed result and lets the pipeline continue (default), or raises so that the pipeline's existing error settings decide whether the run stops.

- **Why this priority:** production endpoints throttle and fail transiently; the default must not lose the rest of a batch.
- **Independent test:** unit tests with scripted failure sequences.

### Scenario 4 — Discover and configure the step safely (Priority: P2)

The step appears in the executor catalog with all its settings and defaults. Invalid configurations are rejected when the pipeline is built, with a message that names the setting but not its value.

- **Why this priority:** discoverability and safe defaults for pipeline builders.
- **Independent test:** catalog load test and configuration validation tests.

## 3. Acceptance scenarios

| ID | Scenario | Given | When | Then | Origin |
|---|---|---|---|---|---|
| AC-01 | Managed identity token | Authentication `managed_identity` (default) with token scope S | An item is processed | The request carries `Authorization: Bearer <token>` where the token was requested for exactly scope S | request |
| AC-02 | No authentication, static headers | Authentication `none` and static headers, one of them given as `${ENV_VAR}` | An item is processed | No token is requested, no `Authorization` header is sent, and the static headers are sent with the environment value resolved | derived |
| AC-03 | Body from mapping and static values | A body mapping (body key → item field path) and static body values, one given as `${ENV_VAR}` | An item that lacks one mapped field is processed | The JSON body contains the mapped values and the static values (environment value resolved), and the key whose field is missing is omitted | request |
| AC-04 | Missing fields sent as null | The same configuration with "include missing as null" enabled | The same item is processed | The key whose field is missing is sent with a null value | derived |
| AC-05 | Query parameters from item fields | A query mapping (parameter → item field path) and an address that already has query parameters | An item is processed | The mapped values are added as encoded query parameters, the existing ones are kept, and missing fields are omitted | derived |
| AC-06 | Successful JSON response stored | The endpoint answers 200 with a JSON body | An item is processed | The output field holds `status: succeeded`, `http_status: 200`, the parsed body, `error: null`, and a non-negative integer `elapsed_ms` | request |
| AC-07 | Non-JSON response stored as text | The endpoint answers 2xx with a non-JSON body (or an empty body) | An item is processed | The result is `succeeded` and the body is the response text (null when empty) | derived |
| AC-08 | Response path extraction | A response path `a.b` and a JSON response containing it | An item is processed | The result body is the value at `a.b`, not the whole response | derived |
| AC-09 | 202 polled until completion | The endpoint answers 202 with a Location on an allowed host, without a `sig` query parameter, and `Retry-After: 2`; the status address answers 202 with `Retry-After: 1`, then 200 with JSON | An item is processed | The status address is requested with GET and the same authentication, the step waits 2 then 1 seconds between calls, and the result is `succeeded` with the final status and body | request |
| AC-10 | Default poll interval | The same flow without `Retry-After` and a poll interval of P seconds | An item is processed | The step waits P seconds before each poll | derived |
| AC-11 | Polling timeout | The status address keeps answering 202 | The polling time limit elapses | Polling stops and the result is `failed` with `http_status: 202` and an error stating that polling timed out | request |
| AC-12 | Status address outside the allowed hosts | The endpoint answers 202 with a Location whose host is not in the allowed hosts | An item is processed | No request is sent to that host and the result is `failed` with an error naming the disallowed host | request |
| AC-13 | 202 without polling | Asynchronous polling disabled, or an initial 202 answer (to the configured address) without a Location | An item is processed | The result is `succeeded` with `http_status: 202` and no status address is called | derived |
| AC-14 | Redirects are not followed | The endpoint answers with a 3xx redirect | An item is processed | No request is sent to the redirect target and the result is `failed` with the 3xx status | derived |
| AC-15 | Throttling and server errors retried | The endpoint answers 429 with `Retry-After: 3`, then 503, then 200 (max retries 3, backoff 1 s, factor 2) | An item is processed | Three requests are sent, the step waits 3 s then 2 s, and the result is `succeeded` with the 200 body | request |
| AC-16 | Network errors retried | Attempts fail with a connection error, a response payload error, or a request timeout | An item is processed | The request is retried with backoff; it succeeds when a later attempt succeeds, and when every attempt fails the result is `failed` after 1 + max retries attempts with an error that names only the error type; other client-side errors are not retried | derived |
| AC-17 | Client errors not retried | The endpoint answers 400, 401, 403, or 404 | An item is processed | Exactly one request is sent and the result is `failed` with that status and the response body | derived |
| AC-18 | Final failure, continue on error | "Continue on error" enabled (default) and a batch where one item's call finally fails | The batch is processed | The failing item holds a `failed` result, the other items are processed normally, and no error is raised | request |
| AC-19 | Final failure, stop on error | "Continue on error" disabled (which requires "fail pipeline on error" enabled, AC-22) | An item's call finally fails | The step writes the `failed` result and raises an error for the item, and the batch fails with that error once the other items have finished (AC-23) | request |
| AC-20 | Condition not met | A step condition that the item does not satisfy | The item reaches the step | The item passes on unchanged and no request is sent | request |
| AC-21 | No secrets in logs or results | Debug logging on; a token, a secret header value, body values, and an address with a secret path segment and query string | Items succeed and fail | Log records written by this step record only the executor id, method, host, status or error type, attempt, wait, and elapsed time (inherited base-class lines with the content id, item counts, and durations are allowed); neither ContentFlow logs nor result errors contain the token, header values, request or response bodies, or the address path or query | request |
| AC-22 | Invalid configuration rejected | One of: missing address; `http` address for a non-loopback host; unsupported method or authentication type; managed identity without a token scope ending in `/.default`; any configured value that still contains `${` after resolution (only whole values are resolved); a body key present in both the mapping and the static values; a static `Authorization` header together with managed identity; an allowed-hosts entry with a scheme, port, or path; a configured address that contains credentials; "continue on error" disabled while "fail pipeline on error" is disabled | The pipeline creates the step | Creation fails with a message that names the setting (or variable) but not its value | derived |
| AC-23 | Resources released | A batch that succeeds, and a batch in which one item raises (AC-19) while another item is still in flight | The batch ends | Every item finishes before the identity credential and the HTTP connections opened for the batch are closed; both are always closed; in the failing batch the first error is raised after closing | request |
| AC-24 | Discoverable executor | ContentFlow starts with the updated catalog | The catalog is loaded | Executor `http_request` is listed and loadable, and its settings schema declares every setting of this spec with its default | request |
| AC-25 | Existing behavior preserved | Existing pipelines and executors | The library test suite runs | Results are unchanged from the baseline | derived |
| AC-26 | Solution-agnostic repository | The completed change and a list of customer or engagement names kept outside the repository | The conductor searches the whole worktree case-insensitively for the listed names | No match appears in code, catalog, tests, or documentation | derived |
| AC-27 | Signed status address polled without authorization | Authentication `managed_identity` (or `none` with a static `Authorization` header), and the endpoint answers 202 with a Location on an allowed host whose query contains a `sig` parameter | The step polls the Location | 202 with a Location containing `sig` is polled without an Authorization header: no bearer token and no static `Authorization` header is sent on that poll request, the other static headers are sent, and the result follows the poll answer | amendment (conductor decision, 2026-11-16) |
| AC-28 | Per-item time budget | Settings whose retries, waits, and polling could outlast the per-item timeout | An item's work reaches the step's own time budget, which is kept below the per-item timeout | The step stops waiting, retrying, or polling, and the item holds a `failed` result with an error stating that the time budget was exceeded, before the per-item timeout can cancel it | analysis resolution M2 (conductor decision, 2026-11-16) |

### Edge cases

- Response path not found, or response not JSON while a response path is set → `failed` with an error naming the path → AC-08.
- Relative Location → resolved against the address that returned it, then checked against the allowed hosts; a scheme-relative Location (`//other-host/...`) resolves to another host and is rejected without a request → AC-09, AC-12.
- Location that cannot be parsed, or that contains credentials → `failed` with the error `invalid Location`, no request → AC-12.
- Location with an encoded signature (for example `%2B` in `sig`) → requested with its query exactly as received, without re-encoding → AC-27.
- Status address answers 202 with a new Location → the new Location is checked and polled → AC-09, AC-12.
- Status address answers 202 without a Location → polling continues on the previous Location (the "202 without Location is succeeded" rule applies only to the initial answer) → AC-09, AC-13.
- The authorization rule is decided for each poll request from that request's Location: a signed Location (`sig` parameter name, case-insensitive) is polled without authorization, and a later unsigned one gets the token again → AC-09, AC-27.
- The initial request URL itself contains `sig` → the rule does not apply (it covers poll requests only); the original authentication is used → AC-01, AC-27.
- `Retry-After` given as an HTTP date → converted to seconds with the wall clock → AC-09, AC-15.
- `Retry-After` unparsable, zero, negative, or in the past → ignored; the backoff (retries) or the poll interval (polling) applies; no wait is shorter than 1 second unless a deadline cuts it → AC-10, AC-15.
- `Retry-After` longer than the remaining polling time → polling ends as timed out without waiting past the limit → AC-11.
- Server errors while polling (for example 503 with `Retry-After: 60`) → retried with the same policy, but each retry wait is capped to the polling time left and retrying stops once the polling deadline passes → the result is the polling timeout → AC-11, AC-15.
- Location with `http` scheme for a non-loopback allowed host → `failed` without calling it → AC-12.
- Token acquisition fails → `failed` with an error naming only the error type → AC-16, AC-21.
- Any other unexpected error while processing an item → `failed` with an error naming only the error type → AC-18, AC-21.
- Retries exhausted on 5xx → `failed` with the last status and body → AC-15, AC-18.
- Item without the mapped data → mapped values are missing (omitted or null) and the call proceeds; a mapped field whose value is null counts as missing → AC-03, AC-04.

## 4. Functional requirements

| ID | Requirement (MUST statement) | Covered by | Source |
|---|---|---|---|
| FR-001 | The library MUST provide an executor `http_request` that calls one configured HTTP endpoint per content item, processing items concurrently up to the configured maximum | AC-06, AC-18, AC-24 | request |
| FR-002 | The executor MUST take the address only from its settings (`${ENV_VAR}` supported), require `https` unless the host is a loopback host, and support the methods POST (default), GET, PUT, PATCH, and DELETE | AC-06, AC-22 | request |
| FR-003 | The executor MUST authenticate with a Microsoft Entra token for the configured scope obtained from the default Azure credential (`managed_identity`, default) and sent as a bearer token, or send no authorization (`none`) | AC-01, AC-02, AC-22 | request |
| FR-004 | The executor MUST send configured static headers, resolving `${ENV_VAR}` values | AC-02, AC-21 | request |
| FR-005 | The executor MUST build a JSON body from the body mapping (item field paths) merged with static body values (`${ENV_VAR}` resolved), omitting missing fields unless "include missing as null" is enabled | AC-03, AC-04, AC-22 | request |
| FR-006 | The executor MUST add query parameters from the query mapping, keeping the address's existing parameters and omitting missing fields | AC-05 | request |
| FR-007 | The executor MUST write to the output field (default `http_response`) a result with `status` (`succeeded` for 2xx other than a 202 being polled, otherwise `failed`), `http_status`, `body` (parsed JSON, text, or the value at the response path), `error` (short, without secrets), and `elapsed_ms` | AC-06, AC-07, AC-08, AC-13 | request |
| FR-008 | When asynchronous polling is enabled (default) and the initial answer is 202 with a Location, the executor MUST poll with GET and the same authentication (except as stated in FR-017), honoring a valid `Retry-After` or else the poll interval, until a non-202 answer or the polling time limit; a poll answer of 202 without a Location MUST keep polling the previous Location | AC-09, AC-10, AC-11, AC-13 | request |
| FR-009 | The executor MUST call status addresses only when their scheme is `https` (or `http` on a loopback host) and their host is allowed (the configured address's host plus `allowed_hosts`, which holds bare host names only), MUST fail without a request for any other or unparsable Location, and MUST NOT follow redirects at all | AC-12, AC-14, AC-22 | request |
| FR-010 | The executor MUST retry connection errors, response payload errors, request timeouts, 429, and 5xx up to the configured maximum with exponential backoff, honoring a valid `Retry-After` (at least 1 s, capped at 60 s), MUST NOT retry other answers or errors, and while polling MUST cap each retry wait to the polling time left and stop retrying once the polling deadline passes | AC-11, AC-15, AC-16, AC-17 | request |
| FR-011 | On final failure the executor MUST write the failed result and continue (default), or write it and raise when "continue on error" is disabled, which requires "fail pipeline on error" enabled; the inherited condition setting MUST keep its existing meaning | AC-18, AC-19, AC-20, AC-22 | request |
| FR-012 | The executor MUST NOT write tokens, header values, request or response bodies, or the address path or query to logs, and MUST NOT write tokens, header values, or addresses to results or error messages; unexpected errors MUST be reported by error type only | AC-21 | request |
| FR-013 | The executor MUST reject invalid configurations when it is created, naming the setting but not its value, including any value that still contains `${` after whole-value resolution | AC-22 | derived |
| FR-014 | The executor MUST let every item of a batch finish before releasing its identity credential and HTTP connections, MUST always release them, and MUST raise the first item error only after releasing them | AC-23 | request |
| FR-015 | The executor MUST be registered in the executor catalog with a complete settings schema, exported by the library, documented in its docstring, and listed in the library's executor overview, without customer-specific content | AC-24, AC-26 | request |
| FR-016 | Existing executors and pipelines MUST keep their behavior | AC-25 | derived |
| FR-017 | When a Location URL contains a `sig` query parameter, the executor MUST send the poll request to it without the bearer token and without any other `Authorization` header, with its query exactly as received; poll requests to other Location URLs MUST use the same authentication as the original request | AC-27, AC-09 | amendment (conductor decision, 2026-11-16) |
| FR-018 | The executor MUST enforce a total time budget per item, kept below the per-item timeout, and end with a failed result when the budget is exhausted | AC-28 | analysis resolution M2 (conductor decision, 2026-11-16) |

## 5. Success criteria

| ID | Measurable outcome (technology-agnostic) | How it is measured |
|---|---|---|
| SC-001 | With "continue on error" enabled, 100% of processed items that meet the condition end with a result whose status is `succeeded` or `failed` | Unit tests of every success and failure path |
| SC-002 | Zero occurrences of the token, header values, body values, or the address path or query in captured logs and result errors | Unit test with synthetic secret values |
| SC-003 | Zero requests to hosts outside the allowed hosts, including redirect targets | Unit tests that count the requests received |
| SC-004 | Polling never waits beyond the polling time limit plus one request timeout, and no item outlasts its time budget | Unit tests with a simulated clock |
| SC-005 | The existing library tests keep their baseline result (29 passed, 1 known upstream failure) | Library test suite |

## 6. Key entities

| Entity | Represents | Key attributes and rules | Relationships |
|---|---|---|---|
| HTTP request result | The outcome of the call for one item | `status` (`succeeded`/`failed`), `http_status` (integer, or null when no answer was received), `body` (JSON value, text, extracted value, or null), `error` (short message or null, never secrets), `elapsed_ms` (integer, whole call including retries and polling) | Stored in the item's data under the output field |
| Request configuration | How the step calls the endpoint | Address, method, headers, authentication and scope, body and query mappings, static body, timeouts, polling, allowed hosts, retries, output field, response path, error behavior | One per pipeline step; validated at creation |
| Allowed hosts | Hosts the step may call for status addresses | Host names, case-insensitive, compared without port; the configured address's host is always allowed | Checked for every Location before it is called |

## 7. Assumptions, dependencies, and scope

**Assumptions** (do not change user-visible behavior):
- The ContentFlow identity has been granted access to the target (for example a role on the Logic App or the Azure scope, or an application role on the target API); granting it is an operator task outside ContentFlow.
- For a Logic App Request trigger called with a token, the configured address is the trigger address without shared access signature parameters (Logic Apps reject calls that combine both schemes).
- Endpoints accept JSON request bodies; status addresses are absolute or relative URLs.
- Environment variables referenced by settings are available to the processes that create and run pipelines.

**Dependencies:**
- Existing library dependencies only (the HTTP client and Azure identity libraries already used by the library).
- Upstream base classes for per-item concurrency, condition evaluation, and settings resolution.

**Out of scope:**
- Addresses built from item content (the address comes only from settings).
- Authentication other than the default Azure credential (no client secrets, API key flows, or delegated user flows).
- Multipart uploads, response streaming, and response size limits.
- Status polling through headers other than Location (for example operation-status headers) and status-body inspection.
- Following redirects; wildcard host patterns; nested body keys built from dotted body key names.
- A sample pipeline (recently added executors do not ship one).
- Live tests against Azure endpoints (to be agreed separately).

## 8. Clarifications

### Session 2026-11-16 (binding decisions of the request)

- Q: Base behavior? → A: per-item processing with configurable concurrency (`max_concurrent`), inheriting `condition` and `fail_pipeline_on_error` (applied to FR-001, FR-011, AC-20).
- Q: Which address and methods? → A: `url` from settings only (required), `${ENV_VAR}` supported, `https` required unless the host is localhost; `method` POST (default), GET, PUT, PATCH, DELETE (FR-002, AC-22).
- Q: Headers? → A: `headers` static dictionary, values may use `${ENV_VAR}`, never logged (FR-004, FR-012, AC-02, AC-21).
- Q: Authentication? → A: `auth_type` `none` or `managed_identity` (default) with `token_scope` required for `managed_identity` (for example `https://management.azure.com/.default` or an application ID URI + `/.default`); token from the asynchronous default Azure credential (FR-003, AC-01).
- Q: Request body and query? → A: `body_mapping` (body key → item field path) builds a JSON body; missing source paths omitted unless `include_missing_as_null` is true; `body_static` merged into the body with `${ENV_VAR}` support; optional `query_mapping`, like `body_mapping`, for query parameters (FR-005, FR-006, AC-03–AC-05).
- Q: Timeouts and asynchronous operations? → A: `timeout_seconds` per request (default 30); `async_polling` (default true): on 202 with Location, poll GET Location with the same authentication honoring `Retry-After`, else `poll_interval_seconds` (default 5), until a non-202 answer or `polling_timeout_seconds` (default 300) (FR-008, AC-09–AC-11).
- Q: Which hosts may be called? → A: `allowed_hosts` (default: the address's host only); a Location on another host gives a failed result without calling it; no automatic redirects outside the allowed hosts (FR-009, AC-12, AC-14).
- Q: Retries? → A: `max_retries` (default 3), `retry_backoff_seconds` (default 1, factor 2) for network errors, 429, and 5xx, honoring `Retry-After` (FR-010, AC-15, AC-16).
- Q: Output? → A: `output_field` (default `http_response`) holds `{status, http_status, body, error, elapsed_ms}`; optional `response_path` extracts a value from a JSON response; 2xx (other than 202 while polling) is succeeded, anything else failed (FR-007, AC-06–AC-08).
- Q: Error behavior? → A: `continue_on_error` (default true) writes a failed result instead of raising (FR-011, AC-18, AC-19).
- Q: Security and resources? → A: never log tokens, header values, or bodies; log method, host, status, elapsed time; close the credential and the HTTP session (FR-012, FR-014, AC-21, AC-23).
- Q: Documentation and samples? → A: executor docstring, catalog entry, one-line addition to the library's executor overview; no sample, because recently added executors ship none (FR-015).

### Amendment 2026-11-16 (conductor decision at review R1)

- Q: Logic Apps reject calls that combine a shared access signature and a bearer token; how are signed status addresses polled? → A: when the Location URL returned with a 202 contains a `sig` query parameter, the poll request MUST NOT include the bearer token (and no other `Authorization` header); otherwise polling uses the same authentication as the original request (applied to FR-008, FR-017, AC-27).

### Derived defaults (accepted as written by the conductor at review R1, 2026-11-16; they refine, not change, the binding decisions)

- Redirects are never followed (stricter than "not outside the allowed hosts"); a 3xx answer is a failed result (AC-14).
- "Localhost" means the loopback hosts `localhost`, `127.0.0.1`, and `::1` (AC-22).
- The configured address's host is always allowed in addition to `allowed_hosts`; a Location also needs `https` unless its host is loopback (AC-12).
- Client errors other than 429 are not retried; polling requests use the same retry policy (AC-15, AC-17).
- `Retry-After` replaces the computed backoff for that wait; retry waits are capped at 60 seconds; polling waits never pass the polling limit (AC-11, AC-15).
- A missing response path, or a non-JSON response when a response path is set, gives a failed result (AC-08).
- A body key present in both `body_mapping` and `body_static` is a configuration error, and so is a static `Authorization` header with `managed_identity` (AC-22).
- With `continue_on_error` false, the failed result is written before the error is raised (AC-19).

### Analysis resolutions 2026-11-16 (conductor decisions after the pre-implementation analysis; delegation DEC-20261116-mariofonteles-scenario-b-autonomous)

- H1: while polling, each retry wait is capped to the polling time left and retrying stops once the polling deadline passes (FR-010, AC-11).
- M2: each item has its own total time budget, kept below the per-item timeout, and ends with a failed result when it is exhausted (FR-018, AC-28).
- M3: every item of a batch finishes before the credential and connections are released; the first error is raised afterwards (FR-014, AC-23).
- M4: an unparsable Location gives the failed result `invalid Location`; unexpected errors are reported by type only; error messages never contain addresses (FR-009, FR-012).
- M5: "202 without a Location is succeeded" applies only to the initial answer; during polling, a 202 without a Location keeps polling the previous Location (FR-008, AC-13).
- M6: a `Retry-After` is honored only when it parses to at least 1 second; unparsable, zero, negative, or past values fall back to the backoff or the poll interval (FR-010).
- M9: only whole-value `${ENV_VAR}` settings are resolved; any configured value that still contains `${` after resolution is rejected at creation, naming the setting (FR-013, AC-22).
- L6: only connection, response payload, and timeout errors are retried among client-side errors (FR-010, AC-16).
- L8: `allowed_hosts` entries are bare host names; entries with a scheme, port, or path are rejected at creation (FR-009, AC-22).
- New-executor rule: `continue_on_error: false` together with `fail_pipeline_on_error: false` is rejected at creation, because the error would otherwise be swallowed by the base class (FR-011, AC-22).
- M1 and M8 refine how AC-21 and AC-26 are verified (inherited base-class log lines allowed; name search run by the conductor with a list kept outside the repository).

### Conductor decision 2026-11-16 (before Run B; delegation DEC-20261116-mariofonteles-scenario-b-autonomous)

- D-05 note: the default configuration must not log the worst-case warning. The executor's default `timeout_secs` (the per-item limit inherited from the parallel executor) is **720** seconds, in the executor and in the catalog entry, so that the default worst case (about 630 s: 4 requests of 30 s and 3 retry waits of 60 s, then 300 s of polling and one more 30 s request) fits the item time budget (715 s) (FR-018, AC-28). The warning is still logged when a configuration's worst case exceeds the budget.

### Conductor-accepted derived behavior 2026-11-16 (fix run after the pre-review of Run B; delegation DEC-20261116-mariofonteles-scenario-b-autonomous)

- L4: a configured `url` that contains credentials (user information) is rejected at creation, naming the setting (FR-013, AC-22). A Location that contains credentials gives the failed result `invalid Location`, without a request (FR-009, AC-12). Both keep an `Authorization` header from being created by the HTTP client behind the executor's back (FR-003, FR-017).
- L4: a mapped field whose value is null counts as missing: it is omitted from the body or query, or sent as null when "include missing as null" is enabled (FR-005, FR-006, AC-03, AC-04).
- Pre-review fixes (refinements of existing requirements, no new behavior): getting the token is bounded by the request timeout and by the item time budget, a token call that ends the budget gives the time-budget result and no request is sent without time left (FR-018, AC-28); a credential that cannot be created gives every item `token acquisition failed (<Type>)` and the HTTP connections are always released (FR-003, FR-014, AC-23); an over-long or out-of-range `Retry-After` is invalid and the backoff or poll interval applies (FR-010); hosts are compared in their ASCII (IDNA) form on both sides (FR-009, AC-12).

## 9. Spec Change Requests

None.

## 10. Review

| Round | Date | Revision | Reviewers (role and handle) | Outcome | Record |
|---|---|---|---|---|---|
| R1 | 2026-11-16 | working tree | Conductor as the repository owner's delegate (Product Owner role) — mariofonteles; delegation DEC-20261116-mariofonteles-scenario-b-autonomous | Approved with amendment: FR-017 and AC-27 (signed Location polled without authorization), accepted under the delegation (no separate open item); derived defaults accepted | This section and section 8 |
| R2 | 2026-11-16 | approved revision pinned by the conductor's commit of `spec.md`, `plan.md`, and `tasks.md` on `feature/http-request` | Conductor as delegate — DEC-20261116-mariofonteles-scenario-b-autonomous | Pre-implementation analysis (no CRITICAL) resolved: FR-008–FR-014 refined, FR-018 and AC-28 added, AC-13, AC-16, AC-19, AC-21–AC-23, AC-26 refined; status `Ready` | Section 8 "Analysis resolutions" |
