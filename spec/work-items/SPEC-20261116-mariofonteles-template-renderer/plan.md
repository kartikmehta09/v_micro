# Plan — SPEC-20261116-mariofonteles-template-renderer: Template renderer executor

**Spec:** [spec.md](spec.md) (status Ready, 2026-11-16) · **Feature:** none
**Engineer:** mariofonteles · **Agent:** FAF-Execution-Conductor (implementation by FAF-Developer-Agent)
**Branch / worktree:** feature/template-renderer · `C:\Users\mfontelesjr\Documents\projects\contentflow-wt\template-renderer` (based on upstream `df1d90a`)
**Status:** Approved (2026-11-16, same instruction; pre-implementation analysis: no CRITICAL after fixes)
**Created:** 2026-11-16 · **Last updated:** 2026-11-16 · **Revision:** 2 — analysis findings F02–F16 and conductor decision 11 applied

---

## 1. Objective and scope

Add a generic `template_renderer` executor to `contentflow-lib` that renders an inline or file template in a Jinja2 immutable sandbox against each content item, escapes HTML by default, offers a `defang` filter and an automatic `defang_values` mode, and writes the result into the item. Includes the catalog entry, a direct Jinja2 dependency, unit tests, and one documentation line.

- **In scope:** FR-001 to FR-014.
- **Out of scope:** Markdown conversion, sending emails, remote templates (Blob Storage), IPv6 defanging, extra filters, samples (spec section 7).

## 2. Technical context

| Item | Value |
|---|---|
| Language / runtime | Python ≥ 3.12 (`contentflow-lib/pyproject.toml`); test venv `C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv` |
| Template engine | Jinja2 3.1.6 (locked and installed); MarkupSafe 3.0.3 locked in `uv.lock`, 3.0.4 installed in the test venv. Jinja2 is already a transitive dependency (`uv.lock`: `openai-chatkit` → `jinja2`) |
| Base class | `ParallelExecutor` (`contentflow/executors/parallel_executor.py`): per-item `process_content_item` under `asyncio.wait_for(timeout_secs)`, executor log entry; on exception it logs `str(e)` with `exc_info=True`, appends `errors=[str(e)]`, and re-raises when `fail_pipeline_on_error`, else returns the item unchanged |
| Common settings | `BaseExecutor` (`base.py`): `enabled`, `condition` (non-matching items pass through unchanged in `handle_content`), `fail_pipeline_on_error` (read with default `False`), `debug_mode`; `get_setting` strips strings and resolves whole-value `${ENV_VAR}` |
| Catalog | `contentflow-lib/executor_catalog.yaml`, loaded by `ExecutorRegistry.load_default_catalog()`; `ExecutorConfig.validate_settings` applies schema defaults and passes extra keys through; option lists are enforced only for required settings, so the executor validates `output_format` itself |
| Tests | pytest 9.2, pytest-asyncio 1.4 (`asyncio_mode = "auto"`); style of `tests/test_cosmos_db_lookup_executor.py` (helpers, `@pytest.mark.asyncio`, `unittest.mock`) |
| Baseline | `tests`: 29 passed, 1 failed (`tests/test_csv_extractor.py::test_tsv_delimiter`, pre-existing upstream) |

## 3. Constitution check (1.0.0)

| Principle | How this work item complies | Before design | After design |
|---|---|---|---|
| I. Spec first | Every task maps to an AC, FR, or SC (tasks.md coverage table) | Pass | Pass |
| II. Reusable, solution-agnostic | Generic executor and descriptions, synthetic examples (`example.com`, documentation IP ranges); AC-24 search by the conductor | Pass | Pass |
| III. Existing extension points | New `ParallelExecutor` subclass registered in `executor_catalog.yaml` with a complete `settings_schema`; executor-specific string settings resolved through `get_setting` (`${ENV_VAR}`, AC-30); no change to shared base classes | Pass | Pass |
| IV. Identity-based access and secure defaults | No Azure resource or secret; escaping on by default; immutable sandbox; no extensions; rendered output and context values never logged or returned in errors, tracebacks included (AC-25, AC-26). Managed identity and private endpoint rules: N/A (no Azure resource) | Pass | Pass |
| V. Optional components | N/A — no infrastructure; the executor is opt-in by being added to a pipeline | N/A | N/A |
| VI. Reliable messaging semantics | N/A — not an input source | N/A | N/A |
| VII. Repository test standard | pytest unit tests in `contentflow-lib/tests/` with `pytest-asyncio`, `unittest.mock`, and the built-in `tmp_path`, `caplog`, `monkeypatch` fixtures; no new framework | Pass | Pass |

### Complexity and deviations

None.

## 4. Research and decisions

| # | Topic | Decision | Basis |
|---|---|---|---|
| D1 | Sandbox class | `jinja2.sandbox.ImmutableSandboxedEnvironment` (subclass of `SandboxedEnvironment` that also blocks mutating methods of built-in lists, dicts, and sets). **Approved by the conductor 2026-11-16** | Verified: `tags.append` / `meta.update` raise `SecurityError` and leave data unchanged |
| D2 | Jinja2 version floor | `jinja2>=3.1.6` in `pyproject.toml` and `contentflow-lib/requirements.txt` (kept in sync); 3.1.5 and 3.1.6 fixed sandbox escapes (CVE-2024-56326, CVE-2025-27516) | Advisories; `uv.lock` |
| D3 | `uv.lock` refresh | `uv lock` (no `--upgrade`). The lock is in sync today (`uv lock --check --offline`: exit 0, 205 packages) and pins `jinja2 3.1.6`; expected diff: only the `contentflow` package `dependencies` and `requires-dist`. Otherwise `git checkout -- contentflow-lib/uv.lock` and follow-up T002a | Checked 2026-11-16 |
| D4 | Template file confinement (F11, F12) | (1) Reject `template_file` when `PureWindowsPath(p).drive`, `PureWindowsPath(p).root`, or `PurePosixPath(p).root` is non-empty — before any resolution. (2) `base = Path(template_base_dir).resolve(strict=True)` (must be a directory). (3) `candidate = (base / p).resolve()`; require `candidate.is_relative_to(base)` and `candidate.is_file()`. (4) Pass `candidate.relative_to(base).as_posix()` to `env.get_template`. (5) Loader `_ConfinedFileSystemLoader(FileSystemLoader)` whose `get_source` resolves the joined path and raises `TemplateNotFound` unless it is a file under `base` (covers `include`/`extends` and symlinks). (6) Environment `auto_reload=False` | Analysis F11, F12 |
| D5 | When the template is read | At creation (fail fast, AC-16, AC-18, AC-28); files included by a file template are loaded at first render, through the confined loader | Request |
| D6 | Error defaults (decision 11) | Executor defaults: `continue_on_error = False`, `fail_pipeline_on_error = True` (re-read after `super().__init__`, because the base classes default to `True` / `False`); catalog defaults match; `fail_pipeline_on_error` false with `continue_on_error` false → `ValueError` at creation | Conductor decision 11 (applies to all new executors) |
| D7 | Error messages (F02, F13) | `TemplateRenderError("Template rendering failed: <ExceptionClass> at template line <n>")`, raised `from None`. The line comes from `traceback.extract_tb(e.__traceback__)` frames whose filename is `<template>` or a resolved path under `base`; omitted when none matches | Request; analysis F02, F13 |
| D8 | Error field name | `<output_field>_error` (dot path) | Accepted derived decision |
| D9 | `content_id` | `content.id.canonical_id` (or `None`); overrides a data key of the same name | Accepted derived decision |
| D10 | Defang module | `contentflow/utils/defang.py` (pure function) | Accepted derived decision |
| D11 | Rendering off the event loop (F05) | `await asyncio.to_thread(self._render, context)`, so `ParallelExecutor`'s `wait_for(timeout_secs)` applies and the loop is not blocked. On timeout the item fails; the worker thread finishes in the background (Python threads cannot be cancelled) | Analysis F05 |
| D12 | Unicode-aware defang labels (F04) | Label and top-level label classes use Unicode word characters; digits in IPv4 are ASCII `[0-9]` | Analysis F04; verified in memory |
| D13 | `${ENV_VAR}` scope (F07) | Executor-specific string settings only: `template`, `template_file`, `template_base_dir`, `output_field`, `output_format` (the registry's boolean coercion runs before resolution, so boolean settings are excluded) | Analysis F07 |

## 5. Design

### 5.1 Contracts

| Contract | File | Change | Producers | Consumers | Backward compatible? |
|---|---|---|---|---|---|
| Catalog entry `template_renderer` (category `transform`) | `contentflow-lib/executor_catalog.yaml` | new | library | API, web, workers | Yes (additive) |
| Class `TemplateRendererExecutor`, exception `TemplateRenderError` | `contentflow/executors/template_renderer_executor.py`, exported in `contentflow/executors/__init__.py` | new | library | registry, pipelines | Yes |
| Function `defang(value)` returning `str` or `Markup` | `contentflow/utils/defang.py` | new | library | executor (filter and finalize) | Yes |
| Dependency `jinja2>=3.1.6` | `pyproject.toml`, `requirements.txt`, `uv.lock` | new direct (already transitive) | — | runtime | Yes |

### 5.2 Settings schema (`template_renderer`)

| Name | Title | Type | Default | Required | UI | Notes |
|---|---|---|---|---|---|---|
| `enabled` | Enabled | boolean | `true` | no | checkbox | common |
| `condition` | Condition | string | `null` | no | textarea | common; non-matching items pass unchanged |
| `fail_pipeline_on_error` | Fail Pipeline On Error | boolean | `true` | no | checkbox | common; `false` requires `continue_on_error` `true` (D6) |
| `debug_mode` | Debug Mode | boolean | `false` | no | checkbox | common; never logs output or values |
| `template` | Template | string | `null` | no* | textarea | inline Jinja2 template; *required unless `template_file`; `${ENV_VAR}` |
| `template_file` | Template File | string | `null` | no | input | relative path inside `template_base_dir`; `${ENV_VAR}` |
| `template_base_dir` | Template Folder | string | `null` | no* | input | *required with `template_file`; `${ENV_VAR}` |
| `output_field` | Output Field | string | `"rendered"` | no | input | writable dot path; error field `<output_field>_error`; `${ENV_VAR}` |
| `output_format` | Output Format | string | `"html"` | no | select `["html", "text"]` | `html` = autoescape on; `${ENV_VAR}` |
| `strict_undefined` | Strict Undefined | boolean | `true` | no | checkbox | false = missing variables render empty |
| `defang_values` | Defang All Values | boolean | `false` | no | checkbox | defang every expression output before escaping |
| `max_concurrent` | Max Concurrent | integer | `5` | no | number (min 1, max 50) | parallel |
| `timeout_secs` | Timeout Seconds | integer | `300` | no | number (min 10) | per item, applies to rendering (D11) |
| `continue_on_error` | Continue On Error | boolean | `false` | no | checkbox | true = output null + error field |

Entry fields: `name: "Template Renderer"`, `module_path: contentflow.executors.template_renderer_executor`, `class_name: TemplateRendererExecutor`, `tags: [transform, template, render, html, notification, defang]`, `category: "transform"`, `version: "1.0"`, `ui_metadata` (`icon: "file-text"`). The entry `description` and `ui_metadata.description_long` state the safe contexts (F09): "HTML escaping makes values safe in HTML text and quoted attribute values; it does not make values safe as `javascript:` or `data:` URLs in `href`/`src`, nor inside `<script>` or `<style>`." All text generic.

### 5.3 Defang rules (`contentflow/utils/defang.py`)

One compiled pattern (Python `str` patterns are Unicode-aware by default), applied in a single left-to-right `re.sub` pass with a replacement function, so a matched URL or email is consumed whole and never re-matched by a later alternative (`LABEL`, `TLD`, `DOMAIN_CORE`, `OCT` substituted textually):

```text
LABEL       = [^\W_](?:[\w-]{0,61}[^\W_])?                  # letters/digits of any script, inner hyphens/underscores
TLD         = (?:[^\W\d_]{2,63}|xn--[^\W_][\w-]{0,58})      # letters only (any script) or a punycode label
DOMAIN_CORE = (?:LABEL\.)+TLD                               # 2.1, 3.14, 1.2.3 never match
URL         = (?P<url>\b(?P<scheme>https?)://[^\s<>"'`]*[^\s<>"'`.,;:!?)\]}])
                                                            # stops at whitespace, quotes, backtick, angle brackets;
                                                            # trailing sentence punctuation is not part of the URL
EMAIL       = (?P<email>\b[\w.%+-]+@DOMAIN_CORE\b)
OCT         = (?:25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])
IPV4        = (?P<ip>(?<![0-9.])OCT(?:\.OCT){3}(?![0-9]|\.[0-9]))   # rejects 1.2.3.4.5, 999.1.1.1; keeps a final period
DOMAIN      = (?P<domain>\bDOMAIN_CORE\b)
_IOC_RE     = re.compile(URL | EMAIL | IPV4 | DOMAIN, re.IGNORECASE)  # alternation in this order
```

| Match | Replacement |
|---|---|
| `url` | scheme → `hxxp` or `hxxps` (lowercase), `://` → `[://]`, every `.` in the rest of the URL (host, path, query) → `[.]` |
| `email` | `@` → `[@]`, every `.` (local part and domain) → `[.]` |
| `ip`, `domain` | every `.` → `[.]` |

- Exactly the shapes of FR-005 change; all other text is returned unchanged. File-name-like tokens (`report.pdf`, `snake_case.value`) match `DOMAIN` and are defanged (accepted over-match).
- Idempotent by construction: defanged tokens contain no literal `://`, `@`, or `.` between label characters.
- `str` → `str`; `markupsafe.Markup` → `Markup` (keeps its safe flag; replacements add no HTML-special characters); other types → `str(value)` then defanged (`None` → `"None"`; lenient `Undefined` → `""`; `StrictUndefined` raises, preserving AC-12).
- Verified in memory (Jinja2 3.1.6): every example of AC-04 to AC-11 and AC-27 gives the exact spec output and is stable under a second pass.

### 5.4 Executor behavior (`contentflow/executors/template_renderer_executor.py`)

`class TemplateRendererExecutor(ParallelExecutor)`; `class TemplateRenderError(Exception)`; `class _ConfinedFileSystemLoader(FileSystemLoader)` (D4).

**`__init__(id, settings=None, **kwargs)`** — every failure raises `ValueError` naming the setting (AC-16, AC-18, AC-22, AC-28):
1. `super().__init__(...)`; `self.continue_on_error = get_setting("continue_on_error", default=False)`; `self.fail_pipeline_on_error = get_setting("fail_pipeline_on_error", default=True)`; reject both false (D6).
2. `output_format` (after `${ENV_VAR}` resolution) must be `html` or `text`.
3. `output_field` must be a writable dot path: non-empty, no leading or trailing `.`, no empty segment; the same check applies to `<output_field>_error` (F02).
4. Exactly one of `template` / `template_file`; `template_file` requires `template_base_dir`; confinement per D4 steps 1–4 (drive/root rejected before resolving; resolved candidate compared with the resolved base; relative posix name).
5. `env = ImmutableSandboxedEnvironment(autoescape=(output_format == "html"), undefined=StrictUndefined if strict_undefined else Undefined, loader=_ConfinedFileSystemLoader(base) if template_file else None, auto_reload=False)`; no `extensions`; `env.filters["defang"] = defang`; when `defang_values`, `finalize=defang` (added in T009, F14).
6. Compile: `env.from_string(template)` or `env.get_template(relative_posix)`; `TemplateSyntaxError` (including unknown tags such as `do`) → `ValueError(f"Invalid template for executor '{id}': {e.message} (line {e.lineno})") from None`; `TemplateNotFound` → `ValueError` naming `template_file`.

**`async process_content_item(content)`** (AC-01 to AC-03, AC-11 to AC-15, AC-19, AC-26, AC-29):
1. `context = dict(content.data or {})`; `context["content_id"] = content.id.canonical_id if content.id else None` (D9).
2. `rendered = await asyncio.to_thread(self._template.render, context)` (D11), then `_set_nested(content.data, output_field, rendered)` (creates intermediate dicts; a non-dict intermediate raises).
3. On any exception `e` in step 2: `message = _safe_error_message(e)` (D7).
   - `continue_on_error` true: inside its own `try`, set `output_field` to `None` and `<output_field>_error` to `message`; if that write raises, `raise TemplateRenderError(message) from None` (F02, AC-26). Otherwise log a warning (executor id, canonical id, `message`) and return the item.
   - `continue_on_error` false: `raise TemplateRenderError(message) from None`; `ParallelExecutor` records the failed executor log with `message` and re-raises (default `fail_pipeline_on_error` true, AC-12).
4. Debug log (only with `debug_mode`): executor id, canonical id, output length.

**Logging rules (FR-012, AC-25, AC-26):** log only executor id, canonical id, template source kind (`inline` or the relative file name), output length, error class, and template line. Never log `content.data`, the context, rendered output, or `str()` of an engine exception. Exceptions leaving the executor are only `ValueError` (creation, configuration text only) or `TemplateRenderError` raised `from None`, so `caplog.text` tracebacks contain no chained engine message.

**Unchanged:** `BaseExecutor`, `ParallelExecutor`, registry, and every existing executor (AC-23).

### 5.5 Files to change

| Path | Change |
|---|---|
| `contentflow-lib/contentflow/utils/defang.py` | new — `defang` and the pattern |
| `contentflow-lib/contentflow/executors/template_renderer_executor.py` | new — executor, `TemplateRenderError`, confined loader |
| `contentflow-lib/contentflow/executors/__init__.py` | import and `__all__` entry `TemplateRendererExecutor` |
| `contentflow-lib/executor_catalog.yaml` | new entry `template_renderer` after `cosmos_db_lookup` |
| `contentflow-lib/pyproject.toml`, `contentflow-lib/requirements.txt` | add `jinja2>=3.1.6` |
| `contentflow-lib/uv.lock` | refresh per D3 (or unchanged + follow-up) |
| `contentflow-lib/tests/test_defang.py` | new — AC-04 to AC-10, AC-27 |
| `contentflow-lib/tests/test_template_renderer_executor.py` | new — AC-01 to AC-03, AC-11 to AC-22, AC-25, AC-26, AC-28 to AC-30 |
| `contentflow-lib/README.md` | one line under "Text Processing": `` - `template_renderer` - Render text or HTML documents from content fields in a sandbox, with optional defanging of URLs, domains, IPs, and emails (escaping protects HTML text and quoted attributes, not `href`/`src` URLs, scripts, or styles) `` |

## 6. AC-to-test matrix

All tests are unit level. `T` = `tests/test_template_renderer_executor.py`, `D` = `tests/test_defang.py`. Command (from `<worktree>\contentflow-lib`): `$env:PYTHONPATH='.'; & 'C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe' -m pytest <file>::<test> -q`.

| Spec item | Test (name) | File | Status |
|---|---|---|---|
| AC-01, FR-001 | `test_ac01_renders_content_fields_and_content_id` | T | Planned |
| AC-02, FR-002 | `test_ac02_html_escapes_markup_in_values` | T | Planned |
| AC-03, FR-002 | `test_ac03_text_format_does_not_escape` | T | Planned |
| AC-04, FR-005 | `test_ac04_defang_http_url` | D | Planned |
| AC-05, FR-005 | `test_ac05_defang_https_url_with_path_and_query` | D | Planned |
| AC-06, FR-005 | `test_ac06_defang_bare_domain` (also `report.pdf` over-match) | D | Planned |
| AC-07, FR-005 | `test_ac07_defang_ipv4` (also `1.2.3.4.5`, `999.1.1.1` unchanged) | D | Planned |
| AC-08, FR-005 | `test_ac08_defang_email_address` | D | Planned |
| AC-09, FR-005, SC-003 | `test_ac09_defang_leaves_ordinary_text_unchanged` | D | Planned |
| AC-10, FR-005, SC-003 | `test_ac10_defang_is_idempotent` (parametrized over AC-04–AC-08 and AC-27 outputs; `Markup` keeps its type) | D | Planned |
| AC-11, FR-006 | `test_ac11_defang_values_applies_to_every_expression` | T | Planned |
| AC-12, FR-007, FR-009, FR-010 | `test_ac12_render_failure_stops_pipeline_by_default` (`process_input` raises `TemplateRenderError`; executor log `failed` with sanitized message; output absent) | T | Planned |
| AC-13, FR-007 | `test_ac13_lenient_undefined_renders_empty` | T | Planned |
| AC-14, FR-008 | `test_ac14_sandbox_blocks_unsafe_attribute` (strict and lenient) | T | Planned |
| AC-15, FR-008 | `test_ac15_template_cannot_modify_content` | T | Planned |
| AC-16, FR-004 | `test_ac16_syntax_error_detected_at_init` | T | Planned |
| AC-17, FR-003 | `test_ac17_renders_template_file_under_base_dir` (`tmp_path`, includes a sibling file via `{% include %}`) | T | Planned |
| AC-18, FR-003, FR-008 | `test_ac18_template_file_traversal_rejected` (parametrized: `../outside.html`, `alerts/../../outside.html`, absolute path, drive-qualified path) | T | Planned |
| AC-19, FR-009, FR-012 | `test_ac19_continue_on_error_sets_null_and_error_field` | T | Planned |
| AC-20, FR-010 | `test_ac20_condition_not_met_passes_item_unchanged` (`handle_content`, `ctx.send_message`/`ctx.yield_output` as `AsyncMock`) | T | Planned |
| AC-21, FR-011, FR-013 | `test_ac21_catalog_entry_registered_and_complete` (`ExecutorRegistry.load_default_catalog()`; schema keys equal section 5.2; defaults of D6; description mentions the safe contexts; `create_executor_instance("template_renderer", ExecutorInstanceConfig(id="r1", type="template_renderer", settings={...}))` renders AC-01) | T | Planned |
| AC-22, FR-004, FR-010 | `test_ac22_invalid_configuration_rejected` (parametrized: none, both, `output_format="pdf"`, file without base dir, `output_field` `""`/`".a"`/`"a."`/`"a..b"`, `fail_pipeline_on_error=False` with `continue_on_error=False`) | T | Planned |
| AC-23, FR-014, SC-004 | Full library suite equals baseline plus new tests | `tests/` | Planned |
| AC-24, FR-013 | `rg -i -n -f <term-list outside the repository> <worktree>` returns no match — run by the conductor (F08) | repository | Planned |
| AC-25, FR-012, SC-002 | `test_ac25_logs_and_errors_exclude_values` (`caplog` at DEBUG, `debug_mode` true; assertions on `caplog.text`, which includes tracebacks; failing `{{ lookup[key] }}` with the sentinel as key, whose engine message would quote it) | T | Planned |
| AC-26, FR-009, FR-012 | `test_ac26_error_field_write_failure_is_sanitized` (`continue_on_error` true, `output_field="email.body"`, `email` is a text sentinel; asserts `TemplateRenderError`, sanitized executor-log error, sentinel absent from `caplog.text`) | T | Planned |
| AC-27, FR-005 | `test_ac27_defang_internationalized_and_lookalike_domains` | D | Planned |
| AC-28, FR-004, FR-008 | `test_ac28_extensions_disabled` (`{% do %}` → `ValueError` at creation) | T | Planned |
| AC-29, FR-008 | `test_ac29_inline_template_cannot_include` (render fails as AC-12) | T | Planned |
| AC-30, FR-011 | `test_ac30_settings_from_environment_variables` (`monkeypatch.setenv` for `template`, `template_base_dir`, `template_file`, `output_field`, `output_format`) | T | Planned |
| SC-001 | Targeted run of `D` and `T` | both | Planned |

## 7. Validation plan

| Level | Command (from `<worktree>\contentflow-lib`) | Expected |
|---|---|---|
| Targeted | `$env:PYTHONPATH='.'; & 'C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe' -m pytest tests/test_defang.py tests/test_template_renderer_executor.py -q` | All pass |
| Library suite | `$env:PYTHONPATH='.'; & 'C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe' -m pytest tests -q` | 29 + new passed, 1 failed (`tests/test_csv_extractor.py::test_tsv_delimiter`, pre-existing) |
| Catalog | `... python.exe -c "from contentflow.executors.executor_registry import ExecutorRegistry as R; print('template_renderer' in R.load_default_catalog())"` | `True` |
| Lock | `uv lock`; `git diff --stat -- uv.lock`; `git diff -- uv.lock` | Only the `contentflow` package block changes (else revert, D3) |
| Generic content | AC-24 `rg -i` search (conductor) | No match |

## 8. Tasks

See [tasks.md](tasks.md).

## 9. Decisions pending

None. D1 approved by the conductor on 2026-11-16.

## 10. Mutations requiring authorization

None. No push, no Azure change; `uv lock` contacts PyPI read-only.

## 11. Spec Change Requests

None (analysis changes were applied to the spec before approval, review round R1).

## 12. Risks

| Risk | Mitigation |
|---|---|
| Engine exception messages quote data values | Sanitized `TemplateRenderError ... from None` on every path, including the error-field write (D7, F02); AC-25 and AC-26 assert on `caplog.text` |
| Domain rule over-matches file names (`report.pdf`) | Accepted and documented (FR-005) |
| Values placed in `href`/`src`, scripts, or styles are not made safe by escaping | Documented in the catalog description and README (F09) |
| A slow render exceeds `timeout_secs`; its thread keeps running | `asyncio.to_thread` + `wait_for` fails the item on time; sandbox caps `range` at 100 000 items; templates are trusted configuration |
| `uv lock` changes unrelated pins | D3 verification; revert and follow-up |
| Registry coerces `"${VAR}"` booleans before resolution (existing behavior) | `${ENV_VAR}` promised only for the executor-specific string settings (D13) |

## 13. Pre-implementation analysis and approval

- **Analysis:** independent pre-implementation analysis, 2026-11-16. Findings F02 and F03 (HIGH) and F04–F16 applied as recommended; conductor decision 11 applied. No CRITICAL finding after the fixes. Coverage: 30/30 AC, 14/14 FR, 4/4 SC have tasks.
- **Approval:** conductor, 2026-11-16, under the repository owner's autonomous-execution instruction (DEC-20261116-mariofonteles-scenario-b-autonomous); nothing blocking.

## 14. AC evidence (filled at verification)

Run 1, 2026-11-16, from `contentflow-lib` with the shared test venv (`$env:PYTHONPATH='.'`). `TARGETED` = `python.exe -m pytest tests/test_defang.py tests/test_template_renderer_executor.py -q` → **83 passed, exit 0** (32 in `test_defang.py`, 51 in `test_template_renderer_executor.py`). `FULL` = `python.exe -m pytest tests -q` → **112 passed, 1 failed (`tests/test_csv_extractor.py::test_tsv_delimiter`, the known pre-existing failure), exit 1** (29 baseline passed + 83 new). `CATALOG` = `python.exe -c "from contentflow.executors.executor_registry import ExecutorRegistry as R; print('template_renderer' in R.load_default_catalog())"` → `True`, exit 0.

| AC | Test (file `D` = `tests/test_defang.py`, `T` = `tests/test_template_renderer_executor.py`) | Command | Result |
|---|---|---|---|
| AC-01 | `T::test_ac01_renders_content_fields_and_content_id`, `test_ac01_output_field_supports_dot_notation`, `test_ac01_dot_notation_creates_intermediate_objects`, `test_ac01_processes_a_list_of_items` | TARGETED | Pass |
| AC-02 | `T::test_ac02_html_escapes_markup_in_values` | TARGETED | Pass |
| AC-03 | `T::test_ac03_text_format_does_not_escape` | TARGETED | Pass |
| AC-04 | `D::test_ac04_defang_http_url` | TARGETED | Pass |
| AC-05 | `D::test_ac05_defang_https_url_with_path_and_query`, `test_ac05_url_keeps_trailing_sentence_punctuation` | TARGETED | Pass |
| AC-06 | `D::test_ac06_defang_bare_domain`, `test_ac06_domain_before_sentence_period`, `test_ac06_file_name_shaped_tokens_are_defanged` | TARGETED | Pass |
| AC-07 | `D::test_ac07_defang_ipv4`, `test_ac07_non_ipv4_numbers_are_unchanged` (`1.2.3.4.5`, `999.1.1.1`, `3.14`, `1.2.3`, `v2.1`) | TARGETED | Pass |
| AC-08 | `D::test_ac08_defang_email_address` | TARGETED | Pass |
| AC-09 | `D::test_ac09_defang_leaves_ordinary_text_unchanged` | TARGETED | Pass |
| AC-10 | `D::test_ac10_defang_is_idempotent` (AC-04 to AC-08 and AC-27 inputs), `test_ac10_defang_keeps_markup_type` | TARGETED | Pass |
| AC-11 | `T::test_ac11_defang_values_applies_to_every_expression` (also `\|safe` and non-text values), `test_ac11_defang_filter_is_available_without_defang_values`, `test_ac11_defang_values_with_filter_is_idempotent` | TARGETED | Pass (the first failed before T009, as intended) |
| AC-12 | `T::test_ac12_render_failure_stops_pipeline_by_default` | TARGETED | Pass |
| AC-13 | `T::test_ac13_lenient_undefined_renders_empty` | TARGETED | Pass |
| AC-14 | `T::test_ac14_sandbox_blocks_unsafe_attribute_strict`, `test_ac14_sandbox_blocks_unsafe_attribute_lenient` | TARGETED | Pass |
| AC-15 | `T::test_ac15_template_cannot_modify_content` (strict and lenient) | TARGETED | Pass |
| AC-16 | `T::test_ac16_syntax_error_detected_at_init`, `test_ac16_syntax_error_in_template_file_detected_at_init` | TARGETED | Pass |
| AC-17 | `T::test_ac17_renders_template_file_under_base_dir` (with `{% include %}`) | TARGETED | Pass |
| AC-18 | `T::test_ac18_template_file_traversal_rejected` (7 cases, no read of the outside file), `test_ac18_include_outside_template_folder_is_not_loaded`, `test_ac18_link_pointing_outside_the_folder_is_rejected`, `test_ac18_include_through_a_link_outside_the_folder_is_not_loaded` (folder link; a junction when symbolic links are not permitted) | TARGETED | Pass; mutation check: removing either confinement check makes these tests fail |
| AC-19 | `T::test_ac19_continue_on_error_sets_null_and_error_field`, `test_ac19_error_field_follows_a_dotted_output_field` | TARGETED | Pass |
| AC-20 | `T::test_ac20_condition_not_met_passes_item_unchanged`, `test_ac20_condition_met_renders_item` | TARGETED | Pass |
| AC-21 | `T::test_ac21_catalog_entry_registered_and_complete` | TARGETED, CATALOG | Pass; `True` |
| AC-22 | `T::test_ac22_invalid_configuration_rejected` (9 cases), `test_ac22_fail_pipeline_off_requires_continue_on_error`, `test_ac22_template_file_or_folder_not_found` | TARGETED | Pass |
| AC-23 | Existing library tests | FULL | Pass: 29 baseline tests pass; only `test_tsv_delimiter` fails (pre-existing) |
| AC-24 | Conductor name search over the worktree with the external list, 2026-11-16: 0 hits (T015) | conductor | Pass: 0 hits |
| AC-25 | `T::test_ac25_logs_and_errors_exclude_values` (`continue_on_error` false and true; `caplog` at DEBUG, `debug_mode` true) | TARGETED | Pass; the raw engine message does quote the sentinel (checked), so the test is meaningful |
| AC-26 | `T::test_ac26_error_field_write_failure_is_sanitized` | TARGETED | Pass |
| AC-27 | `D::test_ac27_defang_internationalized_and_lookalike_domains` | TARGETED | Pass |
| AC-28 | `T::test_ac28_extensions_disabled` | TARGETED | Pass |
| AC-29 | `T::test_ac29_inline_template_cannot_include` | TARGETED | Pass |
| AC-30 | `T::test_ac30_settings_from_environment_variables` (inline and file settings) | TARGETED | Pass |

**Notes from the run**
- T002 fallback (plan D3): `uv lock` failed three times with a TLS handshake error against the PyPI file host (`files.pythonhosted.org`), and `uv lock --offline` cannot resolve from the cache. `uv.lock` is unchanged (it already pins `jinja2 3.1.6`); follow-up T002a (refresh from a network where the file host is reachable) is recorded in tasks.md.
- Defang scaling on hostile input: superseded by fix run 1 below (the first cap on the label count was not enough).
- T011 (template-file confinement) was written inside the same module as T007, so the T010 tests were not run red first; the mutation check above shows they fail when the confinement is removed.

**Fix run 1 (pre-review findings F1 to F7), 2026-11-16** — `TARGETED` → **122 passed, exit 0** (63 in `test_defang.py`, 59 in `test_template_renderer_executor.py`); `FULL` → **151 passed, 1 failed (`test_tsv_delimiter`, known), exit 1** (29 baseline + 122); `CATALOG` → `True`. `uv.lock` untouched (F8 stays follow-up T002a).

| Finding | Change | Tests (D = `test_defang.py`, T = `test_template_renderer_executor.py`) | Result |
|---|---|---|---|
| F1 (HIGH, ReDoS) | Domain rule anchored at the start of each dotted chain (not inside a label, not right after `label.`), labels no longer length- or edge-checked, so each chain is scanned once; email local part anchored at the start of a character run; long values processed in chunks of about 8 KB cut after whitespace so the GIL is released between chunks | `D::test_defang_handles_hostile_input_in_bounded_time` (13 shapes of 200 KB each, including `("a-"*31+"1.")*N`; each < 1 s, slowest 0.13 s; the reviewer's shape 0.03 s, it took 13.9 s for 57.6 KB before), `D::test_defang_long_text_is_processed_in_chunks_without_splitting_matches`, `D::test_defang_leading_dot_and_underscore_labels_are_still_defanged`, `T::test_event_loop_keeps_responding_while_rendering_a_large_value` (3 MB value; ticker gap < 0.25 s; fails with chunking disabled: mutation check) | Pass |
| F2 (HIGH) | Every http/https scheme inside a URL is rewritten; dots and `@` already bracketed are skipped, so one pass equals two | `D::test_ac10_nested_urls_have_every_scheme_rewritten`, `D::test_ac10_already_bracketed_dots_are_left_alone`, `D::test_ac10_defang_is_idempotent` (7 new inputs, no `[[`), `T::test_ac11_defang_values_with_filter_is_idempotent` (nested URL, filter plus `defang_values`) | Pass |
| F3 (MEDIUM) | IPv4 lookahead `(?![0-9]\|\.[0-9]\|\.[^\W_])`; a host name that begins with an address is a domain | `D::test_ac07_host_names_that_begin_with_an_address` (`192.0.2.10.nip.io`, `1.2.3.4.example.com`, sentence period kept) | Pass |
| F4 (MEDIUM) | `asyncio.wait_for` around the render with `max(timeout_secs - 1, 0.9 * timeout_secs)`; a timeout reports `Template rendering failed: TimeoutError` (null output plus error field with `continue_on_error`, sanitized raise otherwise) | `T::test_render_timeout_follows_the_render_error_path` (both modes), `T::test_render_timeout_is_slightly_shorter_than_timeout_secs` | Pass |
| F5 | AC-24 evidence recorded (row above) | — | Done |
| F6 (LOW) | The failure path runs after the `except` block, so the raised `TemplateRenderError` has no `__context__` or `__cause__` | `T::test_sanitized_errors_carry_no_original_exception` (4 failure kinds, also no template-engine frame in the traceback), plus asserts in `T::test_ac12_render_failure_stops_pipeline_by_default` and `T::test_ac26_error_field_write_failure_is_sanitized` | Pass |
| F7 (LOW) | Octets 0 to 255 with optional leading zeros | `D::test_ac07_octets_accept_leading_zeros`, `D::test_ac07_out_of_range_octets_are_not_addresses` | Pass |

Deviation from the review recommendation for F1: tokens longer than 253 characters are not skipped. The domain rule is linear by construction instead, because skipping would let a comma-separated list of indicators longer than 253 characters (no whitespace) escape defanging. Plan section 5.3 (the label and domain patterns) is superseded by `contentflow/utils/defang.py`; spec behavior (AC-04 to AC-10, AC-27) is unchanged and its tests pass unchanged.

**Fix run 2 (re-check findings R1 to R9), 2026-11-16** — `TARGETED` → **166 passed, exit 0** (106 in `test_defang.py`, 60 in `test_template_renderer_executor.py`); `FULL` → **195 passed, 1 failed (`test_tsv_delimiter`, known), exit 1** (29 baseline + 166); `CATALOG` → `True`. `uv.lock` untouched (T002a). Hostile-input timing, measured outside pytest: 35 shapes of 200 KB each, worst 0.065 s, median 0.03 s (test bound 1 s); a 3 MB comma-separated value without whitespace: 0.40 s in total, chunks of about 8 KB (about 9 ms each).

| Finding | Change | Tests (D = `test_defang.py`, T = `test_template_renderer_executor.py`) | Result |
|---|---|---|---|
| R1 (HIGH) | The domain alternative comes before the IPv4 one and the IPv4 lookahead is `(?![0-9]\|\.[0-9])`: a host name that starts with an address (`192.0.2.10-evil.com`, `1.2.3.4a.com`, `192.0.2.10bücher.example`) is one domain | `D::test_ac07_host_names_that_start_with_an_address_are_one_domain` (6 cases, each idempotent) | Pass |
| R2 (HIGH) | A domain or email is not matched when followed by `://` or `[://]` (`(?!\[?://)` after the word-end check), so the URL rule rewrites the glued scheme: `Click here.https://evil.com/a`, `Done.http://intranet:8080/x`, `x@evil.https://…` | `D::test_urls_glued_to_text_keep_no_live_scheme` (7 cases, idempotent, no live `https?://`); mutation checks: without the lookahead, or with the plain `(?!://)` of the recommendation, the second pass changes `here.hxxps[://]…` (not idempotent), so the `\[?` variant is needed | Pass |
| R3 (MEDIUM) | Chunks are cut after the first character that cannot be part of an indicator (outside `[\w.:/@\-\[\]%?=&#+~]` and combining marks), not only at whitespace; a stretch with no such character is one piece (the search for a cut is not limited to 2 × the chunk size); docstring corrected (no claim that the loop always runs between chunks) | `T::test_event_loop_keeps_responding_with_no_whitespace_in_a_large_value` (3 MB comma-separated, ticker gap < 0.25 s; fails when chunks are cut only at whitespace: mutation check), `D::test_defang_chunks_without_whitespace_are_cut_at_non_indicator_characters` | Pass |
| R4 (MEDIUM) | Combining marks (Mn, Mc, Me) are part of label, top-level-label, email-local-part and lookbehind classes, built at import time from `unicodedata` as ranges (import cost about 10 ms; the pattern compiles in about 20 ms); supplementary-plane characters all count as label characters (a superset of their marks; see deviations) | `D::test_ac27_combining_marks_are_part_of_a_label` (`café.com` decomposed, `हिन्दी.com`, `example.भारत`, `ที่นี่.com`, with subdomain and email), `D::test_ac27_supplementary_plane_characters_do_not_hide_a_domain` | Pass |
| R5 (MEDIUM) | IPv4 lookbehind `(?<![0-9])(?<![0-9]\.)`: an address after a dot is defanged; five-part numbers and out-of-range octets stay unchanged | `D::test_ac07_an_address_after_a_dot_is_defanged` (`see...192.0.2.10`, `.192.0.2.10`, `10.0.0.1..10.0.0.9`), `D::test_ac07_dotted_numbers_that_are_not_addresses_are_unchanged` | Pass |
| R7 (LOW) | The `\b` is removed from the inner-scheme pattern, and also from the URL start pattern, so a scheme glued to preceding text is rewritten (`…/redirhttp://evil.com`, `10http://…`) | `D::test_ac10_inner_scheme_is_rewritten_without_a_word_boundary`, `D::test_urls_glued_to_text_keep_no_live_scheme` | Pass |
| R8 (LOW) | Only a complete `[.]` (or `[@]`) is left alone: `\[\.\]\|\.` and `\[@\]\|@`; a lone `[` or `]` next to a dot does not protect it | `D::test_only_a_complete_bracketed_dot_is_left_alone` | Pass |
| R9 | Out-of-scope shapes documented in the `defang.py` docstring (see the proposed spec text below) | — | Done |
| Fuzz | Deterministic seeds, 3 × 3000 samples: (1) indicators joined by safe separators: idempotent, no live scheme, and no `.`, `@` or `://` left once the bracketed forms are removed; (2) indicators glued with arbitrary characters: idempotent and no live scheme; (3) arbitrary fragments including already defanged text and junk: idempotent. The mutation checks above show the fuzz tests fail when R2 is weakened | `D::test_fuzz_separated_indicators_leave_nothing_live`, `D::test_fuzz_indicators_glued_to_other_text_keep_no_live_scheme`, `D::test_fuzz_arbitrary_fragments_are_idempotent` | Pass |
| Timing | Hostile-input tests extended to 20 shapes of 200 KB each, each under 1 s (adds address hyphens, combining marks, Devanagari labels, glued schemes, bracketed dots, commas, Thai TLD) | `D::test_defang_handles_hostile_input_in_bounded_time` | Pass |

Deviations from the re-check recommendations:
- R2: the lookahead is `(?!\[?://)`, not `(?!://)`, because with `(?!://)` alone the output of the first pass (`here.hxxps[://]…`) matches as a domain on the second pass.
- R4: only the Basic Multilingual Plane uses the exact categories Mn, Mc and Me; every supplementary-plane character counts as a label character. With exact supplementary ranges (about 108 more ranges) the engine scans them one by one for every character that is not a label character, which made the worst 200 KB shape 8 times slower (0.50 s against 0.065 s). The superset only defangs more (a domain next to an emoji is still defanged).
- R7: the `\b` is also removed from the top-level URL pattern (consistent with the inner pattern; needed for glued schemes such as `10http://…`).
- R9: `spec.md` is outside the allowed paths of this run, so the spec edge cases are proposed here for the conductor to apply: *"Full-width and ideographic dots, an `@` in the user part of a URL (the scheme and every dot of `http://user@host/` are defanged, the `@` is not), and quoted or IP-literal email addresses (`"a b"@example.com`, `user@[192.0.2.1]`) are left as is → FR-005."* and *"A domain or email directly followed by `://` is not a domain (a sentence period glued to a URL, `here.https://host/`): the URL rule rewrites the scheme → AC-10."*
