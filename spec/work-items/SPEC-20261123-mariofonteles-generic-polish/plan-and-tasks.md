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

- [ ] T001 Catalog test first: `http_output` exists, category `output`, same class and settings as `http_request` except the two defaults (`feature/http-request`)
- [ ] T002 `http_output` catalog entry; docs (executor docstring or library README) (`feature/http-request`)
- [ ] T003 Worker test first: a retried run clears the previous error; a failed run keeps it (`fix/retry-error-field`)
- [ ] T004 Worker fix (`fix/retry-error-field`)
- [ ] T005 Tests first: a sub-pipeline behind a conditional connection with nothing routed does not run and the join fires; with items it runs (`feature/edge-conditions`)
- [ ] T006 Sub-pipeline wrapper; guide note updated (`feature/edge-conditions`)
- [ ] T007 Fit view on load (`feature/edge-conditions-web`)
- [ ] T008 Full condition on hover (`feature/edge-conditions-web`)
- [ ] T009 Build, ESLint, round-trip script, browser check (`feature/edge-conditions-web`)
- [ ] T010 Merge into `main`; full library and worker suites, web build; `FORK_FEATURES.md`, memory; sandbox redeploy and live check

## AC evidence

| AC | Evidence |
|---|---|
| AC-01 | |
| AC-02 | |
| AC-03 | |
| AC-04 | |
| AC-05 | |
| AC-06 | |
| AC-07 | |
| AC-08 | |
