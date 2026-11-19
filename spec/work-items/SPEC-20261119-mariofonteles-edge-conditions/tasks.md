# Tasks: SPEC-20261119-mariofonteles-edge-conditions

## Run L — `feature/edge-conditions`
- [ ] T001 Tests first: `tests/test_conditional_edges.py` covering AC-01 to AC-07 (in-process pipelines with catalog steps available on the upstream base, such as `pass_through` and `field_mapper`, or test-only executors; no network)
- [ ] T002 Router executor and marker (`pipeline/_routing.py`); factory builds conditional edges in both modes with validation (FR-001, FR-004)
- [ ] T003 `BaseExecutor.handle_content` passes the marker through (FR-002)
- [ ] T004 `fan_in_aggregator` ignores markers, forwards a marker when all inputs are markers, and accepts mixed shapes; tests (FR-003)
- [ ] T005 `PipelineExecutor` event filter and last non-empty result (FR-005)
- [ ] T006 Sample 44 rewritten to run offline (FR-007)
- [ ] T007 `PARALLEL_WORKFLOWS_GUIDE.md` conditional routing sections corrected (FR-010)

## Run W — `feature/edge-conditions-web`
- [ ] T008 Converter reads and writes conditional edges, labels (FR-008)
- [ ] T009 Edge condition dialog and wiring in the Pipeline Builder (FR-009)
- [ ] T010 Build, lint, scripted round-trip check (FR-008, FR-009)

## Run S — `feature/sample-event-triage`
- [ ] T011 Sample 47 routes with conditional edges; tests updated (FR-010)
- [ ] T012 Sample 47 README routing section updated (FR-010)

## Conductor — `main`
- [ ] T013 Merge `feature/edge-conditions-web` into `feature/edge-conditions`, then `feature/edge-conditions` into `main`; full library suite, web build
- [ ] T014 `FORK_FEATURES.md` (new feature, limitation removed), memory
- [ ] T015 Fresh-context pre-review; live check in the sandbox if available; engagement-term scan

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
| AC-09 | |
| AC-10 | |
| AC-11 | |
