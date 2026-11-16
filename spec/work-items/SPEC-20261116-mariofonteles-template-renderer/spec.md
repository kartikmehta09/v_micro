# Specification — SPEC-20261116-mariofonteles-template-renderer: Template renderer executor

**Work item:** SPEC-20261116-mariofonteles-template-renderer · **Type:** Spec-defined work
**Inputs:** repository owner request of 2026-11-16 (generic executor that renders a text or HTML document from content fields in a sandbox, escaping by default, with an optional defang filter for indicators of compromise) · **Backlog links:** none
**Context packs:** none
**Authority:** Once `Ready`, this spec is the only authoritative definition of the work item.
**Status:** Ready — approved by the repository owner's delegate (conductor) on 2026-11-16 under the autonomous-execution instruction (DEC-20261116-mariofonteles-scenario-b-autonomous) · **Supersedes:** none · **Owner:** mariofonteles · **Created:** 2026-11-16 · **Last updated:** 2026-11-16
**Constitution:** 1.0.0 (read from the integration repository; this branch does not carry `spec/constitution.md`)

---

## 1. Summary

Pipeline builders need to turn processed content into a human-readable document, for example the body of a notification email for a security incident, without writing code. The new `template_renderer` executor renders a text or HTML template against the fields of each content item and writes the result back into the item. Content values are untrusted: in HTML output they are escaped by default, templates run in a restricted (sandboxed) environment, and an optional defang filter rewrites URLs, domain names, IPv4 addresses, and email addresses so that indicators of compromise in a notification are readable but not clickable. The outcome is proven when a pipeline renders a notification body from content fields, markup in values cannot inject HTML, indicators are defanged when asked, and misconfigured or failing templates are reported without leaking content values.

## 2. User scenarios

### Scenario 1 — Render a notification body from content fields (Priority: P1)

A pipeline builder adds the template renderer after the steps that produce the incident fields (title, severity, description, affected user) and writes an inline template. Each content item gets the rendered HTML (default) or plain text in a configurable output field, ready for a downstream step to send or store.

- **Why this priority:** it is the minimal viable slice; without it no document is produced.
- **Independent test:** unit tests render inline templates against synthetic content items and inspect the output field.

### Scenario 2 — Neutralize indicators of compromise (Priority: P1)

The notification quotes suspicious URLs, domains, IP addresses, and sender addresses. The builder applies the `defang` filter to selected expressions, or turns on automatic defanging of every expression, so readers and mail clients do not turn indicators into live links.

- **Why this priority:** security notifications that contain live malicious links are a risk to their readers.
- **Independent test:** unit tests of the filter on example indicators and of the automatic option.

### Scenario 3 — Contain template and data misuse (Priority: P1)

Content values come from untrusted sources and templates are written by many builders. Rendering must not expose interpreter internals, change the content item beyond the output field, or write content values to logs or error messages.

- **Why this priority:** the executor processes untrusted data; a breakout or a leak is a security defect.
- **Independent test:** unit tests with hostile template expressions and sentinel values checked against logs and error fields.

### Scenario 4 — Keep templates in files (Priority: P2)

A builder keeps longer templates as files in one approved folder (for example mounted into the container) and references them by relative name instead of inlining them in the pipeline definition.

- **Why this priority:** convenience for long templates; inline templates already cover the use case.
- **Independent test:** unit tests with a temporary template folder, including path-traversal attempts.

### Scenario 5 — Discover and configure the executor (Priority: P1)

The builder finds the template renderer in the executor catalog with all its settings described, and existing pipelines keep working unchanged.

- **Why this priority:** the API, UI, and workers only use executors registered in the catalog.
- **Independent test:** catalog load and instance creation through the registry; the existing library test suite.

## 3. Acceptance scenarios

Synthetic values only: `example.com`, `example.net`, `example.org` domains and documentation IPv4 ranges (`192.0.2.0/24`, `198.51.100.0/24`).

| ID | Scenario | Given | When | Then | Origin |
|---|---|---|---|---|---|
| AC-01 | Render from content fields | An inline template `<h1>{{ title }}</h1><p>Ref {{ content_id }}</p>` with default settings, and an item with `title` = `Suspicious sign-in` and identifier `item-1` | The item is processed | Field `rendered` holds `<h1>Suspicious sign-in</h1><p>Ref item-1</p>` and the other fields of the item are unchanged | request |
| AC-02 | HTML escapes markup in values | Output format `html` (default) and a value `<script>alert(1)</script>`, a value `" onmouseover="x`, and a value `R&D <b>` | The template prints them, including inside an attribute (`<a title="{{ v }}">`) | The output contains `&lt;script&gt;alert(1)&lt;/script&gt;`, `&#34; onmouseover=&#34;x`, and `R&amp;D &lt;b&gt;`; no raw `<script`, unescaped quote, or raw `&` from a value appears | request |
| AC-03 | Text output is not escaped | Output format `text` and the same values as AC-02 | The template prints them | The output contains the values exactly as given | request |
| AC-04 | Defang an http URL | The `defang` filter | It is applied to `http://malware.example.com/payload` | The result is `hxxp[://]malware[.]example[.]com/payload` | request |
| AC-05 | Defang an https URL with path and query | The `defang` filter | It is applied to `https://login.example.org/auth/reset.php?next=account.html&id=7` | The result is `hxxps[://]login[.]example[.]org/auth/reset[.]php?next=account[.]html&id=7` | request |
| AC-06 | Defang a bare domain | The `defang` filter | It is applied to `Contacted portal.example.net today` | The result is `Contacted portal[.]example[.]net today` | request |
| AC-07 | Defang an IPv4 address | The `defang` filter | It is applied to `Source 192.0.2.10.` | The result is `Source 192[.]0[.]2[.]10.` (the sentence period is kept) | request |
| AC-08 | Defang an email address | The `defang` filter | It is applied to `Sender analyst.one@example.com` | The result is `Sender analyst[.]one[@]example[.]com` | request |
| AC-09 | Ordinary sentences stay readable | The `defang` filter | It is applied to `The user signed in. Then the session ended. Version 2.1 applies.` | The text is unchanged | request |
| AC-10 | Defanging is idempotent | Text already defanged (the results of AC-04 to AC-08) | The `defang` filter is applied again | The text is unchanged | request |
| AC-11 | Automatic defanging of every expression | `defang_values` true, output format `html`, a template with the literal link `https://portal.example.com` and expressions `{{ ip }}` = `198.51.100.7`, `{{ link }}` = `http://bad.example.net/x`, `{{ note }}` = `<b>evil.example.org</b>` | The item is processed | The output contains `198[.]51[.]100[.]7`, `hxxp[://]bad[.]example[.]net/x`, and `&lt;b&gt;evil[.]example[.]org&lt;/b&gt;` (defanged and escaped), and the literal `https://portal.example.com` of the template is unchanged | request |
| AC-12 | Render failure stops the pipeline by default | Default settings (`strict_undefined` true, `continue_on_error` false, `fail_pipeline_on_error` true) and a template that references a field the item does not have | The item is processed | The item's processing log records a failure whose message names the error kind and template line but no content value, the output field is not written, and the pipeline stops with that error | request |
| AC-13 | Lenient mode renders missing variables empty | `strict_undefined` false and the template `[{{ missing }}]` | The item is processed | The output is `[]` | request |
| AC-14 | Unsafe attribute access is blocked | A template `{{ title.__class__.__mro__ }}` (strict mode) or `{{ title.__class__ }}` (lenient mode) | The item is processed | Strict: the item fails as in AC-12 with a security error kind; lenient: the expression renders empty. In no case does the output contain interpreter type information | request |
| AC-15 | Templates cannot modify the item | A template `{{ tags.append('x') }}{{ meta.update({'k': 1}) }}` and an item with `tags` = `[]` and `meta` = `{}` | The item is processed | Rendering fails with a security error kind and `tags` and `meta` are unchanged | derived |
| AC-16 | Syntax errors fail at initialization | A template with an unclosed block (`{% if x %}no end`) | The executor is created | Creation fails with a message naming the problem and the template line; no item is processed | request |
| AC-17 | Render a template file | `template_base_dir` set to a folder containing `alerts/incident.html` and `template_file` = `alerts/incident.html` | An item is processed | The output equals the file template rendered against the item | derived |
| AC-18 | Template path traversal is rejected | `template_file` = `../outside.html`, `alerts/../../outside.html`, or an absolute path | The executor is created | Creation fails with a message that the template must be inside the template folder; no file outside the folder is read | request |
| AC-19 | Continue on error | `continue_on_error` true and a template that fails at render time (as in AC-12) | The item is processed | The output field is null, field `<output_field>_error` holds a message with the error kind and template line but no content value, and the item continues down the pipeline | request |
| AC-20 | Condition not met passes the item unchanged | A `condition` that the item does not satisfy | The item reaches the executor | The item is passed downstream unchanged and no output field is written | request |
| AC-21 | Executor is registered and discoverable | The updated catalog | The default catalog is loaded and an instance is created by type `template_renderer` with an inline template | The entry parses, lists every setting of the executor with type, default, and description, and the instance renders as in AC-01 | request |
| AC-22 | Invalid configuration is rejected | Settings with neither `template` nor `template_file`; with both; with `output_format` other than `html`/`text`; with `template_file` but no `template_base_dir`; with an `output_field` that is not a writable dot path (empty, leading or trailing dot, empty segment); or with `fail_pipeline_on_error` false and `continue_on_error` false | The executor is created | Creation fails with a message naming the setting to fix | derived (conductor decision 11 for the last case) |
| AC-23 | Existing behavior preserved | The completed change | The existing library tests run | They give the same results as the baseline (only the known pre-existing failure remains) | derived |
| AC-24 | Solution-agnostic repository | The completed change | The repository is searched for customer, tenant, and engagement names | No match in code, catalog, tests, samples, or documentation | derived (constitution II) |
| AC-25 | No content values in logs or errors | Debug mode on, an item containing a sentinel value, one successful render and one failing render whose underlying error would quote the sentinel | Both items are processed | The sentinel and the rendered output appear nowhere in the captured log text (including tracebacks), processing-log errors, or error fields | request |
| AC-26 | Error-field write failure is contained | `continue_on_error` true, `output_field` = `email.body`, an item whose `email` field is text containing a sentinel, and a template that fails at render time | The item is processed | The item fails as in AC-12 with a message naming only the error kind; the sentinel appears nowhere in the captured log text or processing-log errors | derived (analysis F02) |
| AC-27 | Internationalized and look-alike domains are defanged | The `defang` filter | It is applied to `exаmple.com` (Cyrillic `а`), `bücher.example`, and `xn--bcher-kva.example` | The results are `exаmple[.]com`, `bücher[.]example`, and `xn--bcher-kva[.]example` | derived (analysis F04) |
| AC-28 | Template extensions are disabled | A template using an extension tag (`{% do items.append(1) %}`) | The executor is created | Creation fails as in AC-16 (unknown tag) | derived (analysis F06) |
| AC-29 | Inline templates cannot include other templates | An inline template `{% include 'other.html' %}` | The item is processed | The item fails as in AC-12 and no file is read | derived (analysis F06) |
| AC-30 | Executor-specific settings from environment variables | `template`, `template_base_dir`, `template_file`, `output_field`, and `output_format` given as `${NAME}` values and the variables set | The executor is created and an item is processed | The variables' values are used | derived (analysis F07) |

### Edge cases

- Template literal text is never defanged or escaped; only expression output is → AC-11.
- A value explicitly marked safe in the template (`|safe`) is not escaped; with automatic defanging it is still defanged → AC-11 (design note in the plan).
- Non-text values (numbers, booleans, lists) are converted to text before defanging; numbers such as `3.14` or `1.2.3` are unchanged → AC-09.
- Five-part dotted numbers (`1.2.3.4.5`) and out-of-range octets (`999.1.1.1`) are not IPv4 addresses and are unchanged → AC-07, AC-09.
- File names with a letter-only extension (`report.pdf`) have the shape of a domain and are defanged; this over-match is accepted as safe → AC-06.
- URL schemes other than http/https keep their scheme; their host is defanged by the domain rule → AC-06.
- IPv6 addresses are not defanged (out of scope).
- Full-width and ideographic dots, an `@` in the user part of a URL (the scheme and every dot of `http://user@host/` are defanged, the `@` is not), and quoted or IP-literal email addresses (`"a b"@example.com`, `user@[192.0.2.1]`) are left as is → FR-005. (Added by the conductor on 2026-11-16 after the defang re-check.)
- A domain or email directly followed by `://` is not a domain (a sentence period glued to a URL, `here.https://host/`): the URL rule rewrites the scheme → AC-10. (Added by the conductor on 2026-11-16 after the defang re-check.)
- Output field with dot notation (`email.body`) creates intermediate objects; a path that crosses an existing non-object value fails like a render error, also when writing the error field → AC-26.
- Escaping makes values safe in HTML text and quoted attribute values only; it does not make values safe as `javascript:` or `data:` URLs in `href`/`src`, nor inside script or style blocks (documented in the catalog and README) → FR-013.
- Internationalized and look-alike domains (any script, or `xn--` labels) are defanged → AC-27.
- A render that exceeds the per-item timeout fails the item like a render error → AC-12.
- A content field named `content_id` is shadowed by the item identifier in the template context → AC-01.
- Top-level content keys that are not valid template names (for example `file-name`) cannot be referenced directly; nested keys are reachable with subscript syntax → AC-01.
- Leading and trailing whitespace of an inline template is trimmed (existing setting behavior) → AC-01.
- Inline templates cannot include other templates; file templates may include or extend files of the same folder only → AC-17, AC-18, AC-29.

## 4. Functional requirements

| ID | Requirement (MUST statement) | Covered by | Source |
|---|---|---|---|
| FR-001 | The executor MUST render the configured template with the item's fields and `content_id` (the item's canonical identifier) as variables and write the result to `output_field` (default `rendered`, dot notation allowed), leaving other fields unchanged | AC-01, AC-17 | request |
| FR-002 | With `output_format` `html` (default) every expression output MUST be HTML-escaped; with `text` it MUST NOT be escaped | AC-02, AC-03, AC-11 | request |
| FR-003 | The template MUST come from exactly one source: the inline `template` setting or `template_file` resolved inside `template_base_dir`; paths that resolve outside that folder MUST be rejected at creation | AC-17, AC-18, AC-22 | request |
| FR-004 | The executor MUST validate its configuration (including that the output field and its error field are writable dot paths) and compile the template when it is created, and fail with an actionable message on a syntax error, an unknown tag, or an invalid setting | AC-16, AC-22, AC-28 | request |
| FR-005 | A `defang` filter MUST change exactly these token shapes and leave all other text unchanged: (a) `http`/`https` URLs — scheme to `hxxp`/`hxxps`, `://` to `[://]`, every `.` to `[.]`; (b) email addresses (a local part, `@`, and a domain-shaped token) — `@` to `[@]`, every `.` to `[.]`; (c) IPv4 addresses (four dot-separated numbers from 0 to 255) — every `.` to `[.]`; (d) domain-shaped tokens (two or more dot-separated labels of letters, digits, or hyphens in any script, whose last label is letters only or an `xn--` label) — every `.` to `[.]`. As a documented consequence of (d), file-name-like tokens such as `report.pdf` are defanged (accepted over-match). The filter MUST be idempotent | AC-04 to AC-10, AC-27 | request; analysis F03, F04 |
| FR-006 | When `defang_values` is true, the output of every `{{ }}` expression — including non-text values and values marked safe — MUST be defanged before escaping; template literal text MUST NOT be changed; the `defang` filter is available whether or not `defang_values` is set | AC-11 | request; analysis F16 |
| FR-007 | With `strict_undefined` true (default) a missing variable MUST fail the render; with false it MUST render as empty text | AC-12, AC-13 | request |
| FR-008 | Templates MUST run in a restricted environment that blocks access to unsafe attributes, blocks modification of the item's data, loads no template outside the allowed source, and enables no extensions | AC-14, AC-15, AC-18, AC-28, AC-29 | request |
| FR-009 | A render failure MUST mark the item as failed in its processing log without writing the output field and, with the default settings, stop the pipeline; with `continue_on_error` true it MUST set the output field to null and write `<output_field>_error`; a failure while writing those fields MUST fail the item like a render failure; failure messages MUST contain only the error kind and template line | AC-12, AC-14, AC-19, AC-26 | request; analysis F02 |
| FR-010 | The executor MUST honor the common executor settings (`enabled`, `condition`, `fail_pipeline_on_error`, `debug_mode`) like existing executors, default `fail_pipeline_on_error` to true and `continue_on_error` to false, and reject `fail_pipeline_on_error` false together with `continue_on_error` false at creation | AC-12, AC-20, AC-22 | derived; conductor decision 11 |
| FR-011 | The executor MUST be registered in the executor catalog with a complete settings schema; its executor-specific string settings (`template`, `template_file`, `template_base_dir`, `output_field`, `output_format`) MUST accept `${ENV_VAR}` values | AC-21, AC-30 | request; analysis F07 |
| FR-012 | The executor MUST NOT write rendered output or content values to logs (including tracebacks), processing logs, or error fields | AC-19, AC-25, AC-26 | request |
| FR-013 | The library documentation and the catalog description MUST list the executor and state where escaping makes values safe (HTML text and quoted attribute values; not `javascript:` or `data:` URLs in `href`/`src`, nor inside script or style blocks); all code, tests, and documentation MUST stay solution-agnostic | AC-21, AC-24 | request; analysis F09 |
| FR-014 | Existing executors and pipelines MUST keep their behavior | AC-23 | derived |

## 5. Success criteria

| ID | Measurable outcome (technology-agnostic) | How it is measured |
|---|---|---|
| SC-001 | Every acceptance scenario AC-01 to AC-22 and AC-25 to AC-30 has a passing automated test | Targeted unit test run |
| SC-002 | Zero occurrences of sentinel content values or rendered output in captured logs, processing-log errors, and error fields | AC-25 test |
| SC-003 | The defang filter is idempotent and leaves ordinary prose unchanged on 100% of the specified examples | AC-09 and AC-10 tests |
| SC-004 | The existing library suite gives the baseline result (29 passed, 1 known pre-existing failure) plus the new tests passing | Full library test run |

## 6. Key entities

| Entity | Represents | Key attributes and rules | Relationships |
|---|---|---|---|
| Template | The document layout written by a pipeline builder (trusted configuration) | Inline text or a file inside one approved folder; compiled once per executor; output format html or text | Rendered once per content item |
| Template context | The variables visible to the template | The item's fields plus `content_id`; read-only for the template | Built from one content item |
| Rendered document | The result written into the item | Text in `output_field`, or null plus `<output_field>_error` when `continue_on_error` is true | Stored in the content item |
| Indicator of compromise | A URL, domain name, IPv4 address, or email address in a value | Defanged form is readable, not clickable, and stable under repeated defanging | Produced by the `defang` filter |

## 7. Assumptions, dependencies, and scope

**Assumptions** (do not change user-visible behavior beyond what the ACs state):
- Template authors are trusted pipeline builders; content values are untrusted. Templates hold no secrets.
- A template file is read once when the executor is created; changing the file requires recreating the executor (pipeline run).
- The executor's per-item timeout and concurrency follow the existing parallel executor defaults; no separate performance target.
- `${ENV_VAR}` substitution applies to whole string values, as for every executor.

**Dependencies:**
- The template engine already present in the library environment as a transitive dependency, declared directly by this work item.

**Out of scope:**
- Markdown conversion; sending emails; loading templates from Blob Storage or any remote location.
- Defanging IPv6 addresses or schemes other than http/https.
- Custom filters beyond `defang`; template inheritance across folders.
- Customer- or engagement-specific templates or samples.

## 8. Clarifications

### Session 2026-11-16 (binding decisions from the repository owner's request, recorded as resolved)

- Q: Which settings does the executor expose? → A: `template` (inline, required unless `template_file` is set), `template_file` (relative path under `template_base_dir`; escaping paths rejected), `output_field` (default `rendered`), `output_format` (`html` default with escaping, or `text`), `strict_undefined` (default true), `defang_values` (default false, defangs every expression output); the context is the item's fields plus `content_id`. Applied to FR-001 to FR-003, FR-006, FR-007.
- Q: Which engine and restrictions? → A: the sandboxed environment of the Jinja2 template engine, escaping per output format, no loaders beyond the inline template or the single allowed folder, no extensions. Applied to FR-002, FR-008.
- Q: What exactly does `defang` change? → A: `http`/`https` → `hxxp`/`hxxps`, `://` → `[://]`, `.` → `[.]` inside URLs, domain names, and IPv4 addresses, `@` → `[@]` in email addresses; only tokens shaped like those indicators change; already defanged text is unchanged. Escaping and defanging are independent: escaping prevents markup injection, defanging prevents clickable links. Applied to FR-005, FR-006.
- Q: How are errors handled? → A: syntax errors fail at creation; render errors fail the item unless `continue_on_error` is true, in which case the output is null and an error message without data values is written. Applied to FR-004, FR-009.
- Q: What may be logged? → A: never the rendered output or context values. Applied to FR-012.
- Q: Dependency and documentation? → A: declare the template engine directly in the library dependencies; add one line where the library lists executors. Applied to FR-011, FR-013 (details in the plan).
- Q: What is out of scope? → A: Markdown conversion, sending emails, loading templates from Blob Storage. Applied to section 7.

### Derived during specification (for confirmation at review)

- Dots in the local part of an email address are also defanged (`analyst[.]one[@]example[.]com`); otherwise a second pass would treat the local part as a domain and break idempotency. Applied to AC-08, AC-10.
- Templates cannot modify the item's data (AC-15), so the item changes only in the output field. Applied to FR-008.
- `template_base_dir` is a separate setting, required when `template_file` is set. Applied to FR-003, AC-22.
- `continue_on_error` defaults to false for this executor so that render errors are visible by default (the request's "raise unless true"). Applied to AC-12, FR-009.
- The error field is `<output_field>_error`. Applied to AC-19.

These derived decisions were accepted by the conductor on 2026-11-16.

### Session 2026-11-16 — pre-implementation analysis (conductor decisions)

- Sandbox variant: the immutable sandbox (blocks mutation of the item's data) is approved. Applied to FR-008, AC-15.
- F02: output and error field paths are validated at creation; a failure while writing the error field fails the item with a sanitized message; log checks include tracebacks. Applied to FR-004, FR-009, FR-012, AC-22, AC-25, AC-26.
- F03, F04: FR-005 defines the exact token shapes; labels are Unicode-aware so internationalized and look-alike domains are defanged. Applied to FR-005, AC-27.
- F06: extensions disabled and inline includes impossible are tested. Applied to FR-008, AC-28, AC-29.
- F07: `${ENV_VAR}` support is scoped to the executor-specific string settings. Applied to FR-011, AC-30.
- F08: the name search for AC-24 is run by the conductor with a term list kept outside the repository.
- F09: safe and unsafe escaping contexts are documented. Applied to FR-013.
- F16: FR-006 clarified (values marked safe and non-text values are defanged too).
- Decision 11 (all new executors): `continue_on_error` defaults to false and `fail_pipeline_on_error` to true; `fail_pipeline_on_error` false with `continue_on_error` false is rejected at creation. Applied to FR-010, AC-12, AC-22.
- F05 and F10–F15 are design-level and recorded in the plan.

## 9. Spec Change Requests

None.

## 10. Review

| Round | Date | Revision | Reviewers (role and handle) | Outcome | Record |
|---|---|---|---|---|---|
| R1 | 2026-11-16 | working tree (uncommitted), after the pre-implementation analysis fixes | Repository owner's delegate (conductor), under DEC-20261116-mariofonteles-scenario-b-autonomous | Approved; derived decisions accepted; analysis findings F02–F16 and decision 11 applied (AC-26 to AC-30 added; AC-12, AC-22, AC-25, FR-004 to FR-006, FR-008 to FR-013 revised) | Section 8; [plan.md](plan.md) section 13 |
