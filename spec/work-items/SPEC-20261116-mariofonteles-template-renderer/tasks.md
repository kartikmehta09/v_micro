# Tasks — SPEC-20261116-mariofonteles-template-renderer: Template renderer executor

**Spec:** [spec.md](spec.md) · **Plan:** [plan.md](plan.md) · **Last updated:** 2026-11-16 (revision 2)

Format: `- [x] T001 [P] [US1] [AC-02] <action> in <path> — verify: <command or check>`
`[P]` = can run in parallel with other `[P]` tasks of the same phase. `[SUPPORT]` = serves the whole work item.

Implementation runs: **Run 1** = all phases (single run, ≤ 60 minutes). Paths are relative to the worktree `C:\Users\mfontelesjr\Documents\projects\contentflow-wt\template-renderer`.
`PYTEST` = from `contentflow-lib`: `$env:PYTHONPATH='.'; & 'C:\Users\mfontelesjr\Documents\projects\contentflow-servicebus-connector\contentflow-lib\.venv\Scripts\python.exe' -m pytest`

## Phase 1 — Setup

- [x] T001 [SUPPORT] [FR-011] Add `jinja2>=3.1.6` to `dependencies` in `contentflow-lib/pyproject.toml` and to `contentflow-lib/requirements.txt` — verify: venv `python -c "import jinja2.sandbox"` exits 0
- [x] T002 [SUPPORT] Refresh `contentflow-lib/uv.lock` with `uv lock` (no `--upgrade`), plan D3 — verify: `git diff -- contentflow-lib/uv.lock` changes only the `contentflow` package block; otherwise `git checkout -- contentflow-lib/uv.lock` and add follow-up T002a — **fallback applied (2026-11-16):** `uv lock` failed 3 times with a TLS handshake error fetching package metadata from the PyPI file host (and `--offline` cannot resolve from the cache); `uv.lock` is unchanged and already pins `jinja2 3.1.6`; follow-up T002a added below

## Phase 2 — Foundational: defang filter (Scenario 2, blocks Phases 3–4)

- [x] T003 [P] [US2] [AC-04] [AC-05] [AC-06] [AC-07] [AC-08] [AC-09] [AC-10] [AC-27] Write the `D` tests of plan section 6 with the exact spec examples (plus `1.2.3.4.5`, `999.1.1.1`, `3.14`, `report.pdf`, and a `Markup` input keeping its type) in `contentflow-lib/tests/test_defang.py` — verify: `PYTEST tests/test_defang.py -q` fails (module missing)
- [x] T004 [US2] [FR-005] Implement `defang` with the Unicode-aware pattern of plan section 5.3 in `contentflow-lib/contentflow/utils/defang.py` — verify: `PYTEST tests/test_defang.py -q` passes

**Checkpoint:** defang rules proven in isolation (SC-003).

## Phase 3 — Scenarios 1 and 3: render safely (P1)

### Tests first

- [x] T005 [US1] [AC-01] [AC-02] [AC-03] [AC-12] [AC-13] [AC-16] [AC-19] [AC-20] [AC-22] [AC-30] Write helpers (`_make_content`, `_settings`, mock `ctx` with `AsyncMock` `send_message`/`yield_output`) and the `T` tests of plan section 6 for these ACs (AC-22 with every parametrized case, including output paths and the rejected error-setting combination; AC-30 with `monkeypatch.setenv`) in `contentflow-lib/tests/test_template_renderer_executor.py` — verify: `PYTEST tests/test_template_renderer_executor.py -q` fails (module missing)
- [x] T006 [US3] [AC-14] [AC-15] [AC-25] [AC-26] [AC-28] [AC-29] Add `test_ac14_…`, `test_ac15_…`, `test_ac25_…` (assertions on `caplog.text`), `test_ac26_…`, `test_ac28_…`, `test_ac29_…` to `contentflow-lib/tests/test_template_renderer_executor.py` — verify: fail before T007

### Implementation

- [x] T007 [US1] [US3] [FR-001] [FR-002] [FR-004] [FR-007] [FR-008] [FR-009] [FR-010] [FR-011] [FR-012] Implement `TemplateRendererExecutor(ParallelExecutor)` and `TemplateRenderError` for inline templates per plan section 5.4 **without `finalize`** (added in T009): error defaults and rejected combination (D6), `output_format` and output-path validation, `ImmutableSandboxedEnvironment` with `auto_reload=False` and no extensions, autoescape per format, `StrictUndefined`/`Undefined`, `defang` filter, compile at init, context with `content_id`, `asyncio.to_thread` render (D11), `_set_nested`, sanitized errors `from None` including the wrapped error-field write (D7), logging rules; export it in `contentflow-lib/contentflow/executors/__init__.py` — verify: T005 and T006 tests pass

**Checkpoint:** an inline template renders a notification body safely (minimal viable slice).

## Phase 4 — Scenario 2: automatic defanging (P1)

- [x] T008 [US2] [AC-11] Write `test_ac11_defang_values_applies_to_every_expression` (spec AC-11 values; literal template link unchanged; markup escaped after defanging; a `|safe` value still defanged) in `contentflow-lib/tests/test_template_renderer_executor.py` — verify: fails before T009
- [x] T009 [US2] [FR-006] Pass `finalize=defang` when `defang_values` is true in `contentflow-lib/contentflow/executors/template_renderer_executor.py` — verify: T008 passes

## Phase 5 — Scenario 4: template files (P2)

- [x] T010 [US4] [AC-17] [AC-18] Write `test_ac17_renders_template_file_under_base_dir` (with a sibling `{% include %}`) and parametrized `test_ac18_template_file_traversal_rejected` (`../outside.html`, `alerts/../../outside.html`, absolute path, drive-qualified path; `tmp_path` with `base/alerts/incident.html` and `outside.html` beside `base`) in `contentflow-lib/tests/test_template_renderer_executor.py` — verify: fail before T011
- [x] T011 [US4] [FR-003] [FR-008] Add `template_file`/`template_base_dir` handling per plan D4 (drive/root rejected before resolving, comparison with the resolved base, relative posix name, `_ConfinedFileSystemLoader`) in `contentflow-lib/contentflow/executors/template_renderer_executor.py`; template-line lookup matches `<template>` or a path under the base (D7) — verify: T010 passes; AC-22 and AC-30 cases still pass

## Phase 6 — Scenario 5: catalog (P1)

- [x] T012 [US5] [AC-21] Write `test_ac21_catalog_entry_registered_and_complete` (schema keys and defaults of plan section 5.2; safe-context wording in the description; registry instance renders AC-01) in `contentflow-lib/tests/test_template_renderer_executor.py` — verify: fails before T013
- [x] T013 [US5] [FR-011] [FR-013] Add the `template_renderer` entry (plan section 5.2: schema with titles, entry fields, safe-context description; generic text) after `cosmos_db_lookup` in `contentflow-lib/executor_catalog.yaml` — verify: T012 passes

## Phase 7 — Polish and cross-cutting

- [x] T014 [P] [SUPPORT] [FR-013] Add the one-line entry of plan section 5.5 (including the safe contexts) under "Text Processing" in `contentflow-lib/README.md` — verify: review
- [x] T015 [SUPPORT] [AC-24] Hand off the repository name search to the conductor: `rg -i -n -f <term list outside the repository> <worktree>` — verify: conductor reports no match
- [x] T016 [SUPPORT] [AC-23] [SC-001] [SC-002] [SC-004] Run the validation plan (plan section 7) and fill the AC evidence table in `plan.md` — verify: targeted tests all pass; library suite = 29 + new passed, 1 failed (`test_tsv_delimiter`, pre-existing); catalog check prints `True`

## Dependencies

| Task or phase | Depends on |
|---|---|
| T002 | T001 |
| Phase 2 | T001 |
| T007 | T004, T005, T006 |
| Phase 4, Phase 5, Phase 6 | T007 |
| T016 | all other tasks (T015 result reported by the conductor) |

## Coverage

| Spec item | Tasks |
|---|---|
| AC-01, AC-02, AC-03, AC-12, AC-13, AC-16, AC-19, AC-20, AC-22, AC-30 | T005, T007 |
| AC-04 – AC-10, AC-27 | T003, T004 |
| AC-11 | T008, T009 |
| AC-14, AC-15, AC-25, AC-26, AC-28, AC-29 | T006, T007 |
| AC-17, AC-18 | T010, T011 |
| AC-21 | T012, T013 |
| AC-23 | T016 |
| AC-24 | T015 |
| FR-001, FR-002, FR-004, FR-007, FR-009, FR-010, FR-012 | T007 |
| FR-003 | T011 |
| FR-005 | T004 |
| FR-006 | T009 |
| FR-008 | T007, T011 |
| FR-011 | T001, T007, T013 |
| FR-013 | T013, T014, T015 |
| FR-014 | T016 |
| SC-001, SC-002, SC-004 | T016 |
| SC-003 | T003, T004 |

## Added during implementation

| Task | Reason | Date |
|---|---|---|
| T002a (open) | Refresh `contentflow-lib/uv.lock` (`uv lock`, no `--upgrade`) from a network where the PyPI file host is reachable, and keep it only if the diff is limited to the `contentflow` package block (new `jinja2>=3.1.6` in `dependencies` and `requires-dist`); `jinja2 3.1.6` is already locked, so no pin changes are expected | 2026-11-16 |
| (tests added) | Extra tests beyond the plan matrix: defang scaling on hostile input; output-field dot paths and list input; `defang` filter without `defang_values`; template-file syntax error and not-found cases; include through a folder link that points outside the template folder (loader confinement) | 2026-11-16 |
| (fix run 1) | Pre-review findings F1 to F7 fixed in `defang.py`, `template_renderer_executor.py`, the catalog `timeout_secs` text, and tests; see plan section 14 (F8, the `uv.lock` refresh, stays T002a) | 2026-11-16 |
| (fix run 2) | Re-check findings R1 to R9 fixed in `defang.py` and tests (glued schemes, address-prefixed host names, addresses after a dot, combining marks, chunk cuts for text without whitespace, complete-bracket check, fuzz tests); see plan section 14. Proposed `spec.md` edge cases for R9 are in plan section 14 for the conductor to apply | 2026-11-16 |
