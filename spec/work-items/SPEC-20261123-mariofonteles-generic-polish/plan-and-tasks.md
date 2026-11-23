# Plan and tasks: SPEC-20261123-mariofonteles-generic-polish

| Field | Value |
|---|---|
| Status | Approved (2026-11-23, DEC-20261123-mariofonteles-generic-polish) |
| Constitution check | Generic and upstream-compatible (each change on the branch of the feature it belongs to; the worker fix on its own branch from the upstream base); test-first; no engagement terms |

## Design notes

- **`http_output`:** a second catalog entry for `HttpRequestExecutor` (`id: http_output`, `category: output`), with the same settings schema; only the defaults of `fail_pipeline_on_error` (true) and `continue_on_error` (false) differ. A catalog test keeps the two schemas identical apart from those defaults, so they cannot drift.
- **Retried runs:** `_update_execution_status` clears `error` (sets it to `None`) when the status becomes `running` or `completed` without an error.
- **Sub-pipeline:** the factory wraps sub-pipelines in a `WorkflowExecutor` subclass whose `process_workflow` forwards a `NotRoutedBatch` (send, unless `allow_direct_output`) without running the inner workflow; other input is handled by the framework as before.
- **Designer:** fit the view after a pipeline's nodes are rendered on load (padding 0.1, maximum zoom 1); conditional connections show the full condition on hover without storing non-serializable data in the saved canvas.

## Tasks

- [x] T001 Catalog test first: `http_output` exists, category `output`, same class and settings as `http_request` except the two defaults (`feature/http-request`)
- [x] T002 `http_output` catalog entry; docs (executor docstring or library README) (`feature/http-request`)
- [x] T003 Worker test first: a retried run clears the previous error; a failed run keeps it (`fix/retry-error-field`)
- [x] T004 Worker fix (`fix/retry-error-field`)
- [x] T005 Tests first: a sub-pipeline behind a conditional connection with nothing routed does not run and the join fires; with items it runs (`feature/edge-conditions`)
- [x] T006 Sub-pipeline wrapper; guide note updated (`feature/edge-conditions`)
- [x] T007 Fit view on load (`feature/edge-conditions-web`)
- [x] T008 Full condition on hover (`feature/edge-conditions-web`)
- [x] T009 Build, ESLint, round-trip script, browser check (`feature/edge-conditions-web`)
- [x] T010 Merge into `main`; full library and worker suites, web build; `FORK_FEATURES.md`, memory; sandbox redeploy and live check

## AC evidence

| AC | Evidence |
|---|---|
| AC-01 | `test_http_output_entry_is_http_request_as_an_output_step` (category `output`, same class, error defaults flipped, settings otherwise identical); red before the entry, green after (commit `5495b48`) |
| AC-02 | `test_http_output_fails_the_pipeline_when_the_call_fails`: a step created from the catalog entry raises on HTTP 400 and records a failed result (commit `5495b48`) |
| AC-03 | `contentflow-worker/tests/test_update_execution_status.py`: failed → running → completed clears `error` and the stale `completed_at`; a failed run keeps its error; red on the upstream code (commit `5c13423`) |
| AC-04 | 24 `sub_pipeline` tests in `tests/test_conditional_edges.py` (first match and every match, inner pipeline that does not recognise the marker, nothing routed anywhere, sub-pipeline as the second step, `allow_direct_output`); 8 red before the fix (commit `1266a13`) |
| AC-05 | Same tests with items routed to the sub-pipeline, and an ordinary `[]` still runs the inner pipeline; handler and type specs equal a plain `WorkflowExecutor`'s |
| AC-06 | Browser check `fit-hover-check.cjs` (outside the repository), 19/19: every node inside the canvas and zoom ≤ 1 after loading a large YAML-only pipeline, saved canvases with and without stored sizes, a small pipeline, the Load dialog, a template and the YAML view; no refit after zoom or drag; fails 12 checks on the base (commit `3b11d4c`) |
| AC-07 | Custom edge type `conditional` with an SVG `<title>` holding the full condition (or `default`) on the line and the label; round-trip script 34/34 including plain saved JSON and old-canvas upgrade; double-click still opens the dialog (commit `bb833f4`) |
| AC-08 | `FORK_FEATURES.md` (sections 4, 7, 11, 12, limitations), memory open items resolved; full suites on `main` (`e0ddda8`): library 1008 passed, 1 known failure (`test_tsv_delimiter`); worker 14 passed; `npm run build` passes; ESLint no new problems |

## Review and live check

- **Fresh-context review** of `fd92081..e0ddda8`: no findings (catalog entry, worker status transitions, sub-pipeline handler registration, fit-on-load effect and conditional edge type checked; suites re-run).
- **Live check (CAF sandbox, `azd deploy` of `main`, after the old revisions drained):** the API lists `http_output` (category `output`, `fail_pipeline_on_error` true, `continue_on_error` false) next to `http_request`; the designer shows "HTTP Output" under Output Destinations; a 39-step pipeline opened from a link has all 39 nodes inside the canvas without pressing fit view; the five conditional connections carry their full conditions as hover titles, including the truncated ones.
