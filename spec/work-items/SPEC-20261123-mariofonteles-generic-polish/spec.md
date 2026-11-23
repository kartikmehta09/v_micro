# Spec: Generic polish (HTTP output entry, sub-pipeline routing, retried runs, designer)

| Field | Value |
|---|---|
| Work item | SPEC-20261123-mariofonteles-generic-polish |
| Type | Improvements and fixes (catalog, pipeline engine, worker, designer) |
| Status | Ready (approved 2026-11-23 by the conductor under the owner's instruction that these generic improvements go to the fork; DEC-20261123-mariofonteles-generic-polish) |
| Branches | `feature/http-request` (T001–T002), `fix/retry-error-field` from the upstream base `df1d90a` (T003–T004), `feature/edge-conditions` (T005–T006), `feature/edge-conditions-web` (T007–T009); each merged into `main` |
| Owner | mariofonteles |

## 1. Problem

Four generic gaps were found while building and checking the fork's features; they were tracked as open items and listed as known limitations in `FORK_FEATURES.md`:

1. **No output entry for HTTP calls** (OI-20261117-mariofonteles-http-output-entry). The designer lists `http_request` under Transform only, so there is no visible output option for calling a Logic App or a webhook at the end of a pipeline, and its default error flags (continue, don't fail the pipeline) suit evidence lookups, not a final delivery step.
2. **Sub-pipeline after a conditional connection** (OI-20261119-mariofonteles-subpipeline-marker). A `subpipeline` step is a framework `WorkflowExecutor`, not a `BaseExecutor`, so when a conditional connection routes nothing to it, it runs its inner pipeline on the empty "not routed" batch instead of passing it on.
3. **Retried run shows the old error** (OI-20261119-mariofonteles-retry-error-field, upstream bug). When the processing worker redelivers a task and the retry completes, the execution record keeps the `error` of the failed attempt, so it reads `completed` with an error.
4. **Designer polish.** A pipeline opens at a fixed zoom, so a large one starts partly off screen; conditional connection labels are truncated at 32 characters and the full condition is not visible without opening the dialog.

## 2. Acceptance criteria

| ID | Given | When | Then |
|---|---|---|---|
| AC-01 | The executor catalog | It is loaded by the library, the API and the designer | An `http_output` entry exists with category `output`, the same executor class and settings as `http_request`, and defaults that fail the pipeline on error (`fail_pipeline_on_error: true`, `continue_on_error: false`) |
| AC-02 | A pipeline with an `http_output` step | It is built and its endpoint fails | The step is created with the `http_request` executor and the run fails instead of continuing |
| AC-03 | An execution record with an `error` from a failed attempt | The worker marks a retry `running`, then `completed` | The record has no error; a run that fails keeps its error |
| AC-04 | A `subpipeline` step behind a conditional connection | Nothing is routed to it | Its inner pipeline does not run, it passes the "not routed" batch on, and a join after it fires once |
| AC-05 | A `subpipeline` step that receives items | It runs | Behavior is unchanged |
| AC-06 | A pipeline is opened in the designer (saved canvas or YAML only) | It loads | The view fits the whole pipeline (padding, maximum zoom 1) |
| AC-07 | A conditional connection with a long condition | The user hovers its label or line | The full condition (or `default`) is shown; saved YAML and canvas JSON stay plain data |
| AC-08 | `FORK_FEATURES.md` and project memory | A reader checks them | The four items are described and their limitations and open items are resolved |

## 3. Out of scope

- API authentication and network exposure (OI-20261123-mariofonteles-api-exposure), per-item addresses in `http_request`, worker retries of failed runs and the visibility timeout: separate work items.
- Pushing to GitHub (needs the owner's authorization).
