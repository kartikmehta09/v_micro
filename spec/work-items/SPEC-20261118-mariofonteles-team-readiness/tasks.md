# Tasks: SPEC-20261118-mariofonteles-team-readiness

## Run A — `fix/deploy-clean-clone`
- [x] T001 Constraints file for the `agent-framework` packages from `uv.lock`; both Dockerfiles install with it (FR-001; AC-01)
- [x] T002 `azure.yaml`: `remoteBuild: true` under each service's `docker` section; API post-deploy hook with `windows` (PowerShell script) and `posix` variants (FR-002; AC-02)
- [x] T003 Model deployments as a parameter with today's default, settable from the azd environment (FR-003; AC-03, AC-04)
- [x] T004 `infra/README.md`: model settings, Windows deployment, constraints refresh; validation with `az bicep build` (FR-003)

## Run B — `feature/cosmos-dedup` and `fix/fan-in-single-item`
- [x] T005 [P] `cosmos_db_dedup` catalogued as `utility`; test that only loop executors use `control_flow` (FR-004; AC-05)
- [x] T006 [P] `fan_in_aggregator` accepts a single `Content`; tests (FR-005; AC-06)

## Run C — `feature/sample-event-triage`
- [x] T007 [P] Sample `47-event-triage`: pipeline YAML, classifier and assessment agent definitions, README (FR-006; AC-07)
- [x] T008 In-process routing test of the sample (FR-007; AC-08)
- [x] T009 [P] `infra/scripts/publish_pipeline.py` with unit tests (FR-008; AC-09)
- [x] T010 [P] `infra/scripts/send_service_bus_message.py` with unit tests (FR-009; AC-10)

## Conductor — `main`
- [x] T011 `FORK_FEATURES.md` at the root and a link from `README.md` (FR-010; AC-11)
- [x] T012 Merge the four branches into `main` (`--no-ff`), resolve conflicts, run the full library suite and `az bicep build`
- [x] T013 Fresh-context pre-review, engagement-term scan, memory update

## AC evidence

| AC | Evidence |
|---|---|
| AC-01 | `bc58add`: `contentflow-lib/constraints-agent-framework.txt` (25 `agent-framework*` pins, equal to `uv.lock`); both Dockerfiles install with `-c`. The same approach built both images remotely in the sandbox on 2026-11-16; no rebuild for this item |
| AC-02 | `bc58add`: `azure.yaml` `remoteBuild: true` under `docker` for api, worker, web; API `postdeploy` hook with `windows` (`pwsh`, `post-deploy-api.ps1`) and `posix` (`sh`); checked against the azd schema (baseline 4 schema errors, now 3, all the pre-existing `docker.target`); `post-deploy-api.ps1` runs under pwsh 7.6 |
| AC-03 | `bc58add`: the compiled default of `aiModelDeployments` deep-equals the previous literal (gpt-4.1-mini and gpt-4.1, GlobalStandard, capacity 100, 2025-04-14); `main.bicep` uses the default when the parameter is empty |
| AC-04 | `bc58add`: `AI_MODEL_DEPLOYMENTS` (JSON array, azd 1.23.4 or later) maps to the typed array parameter and is passed to the module; documented in `infra/README.md`. Not provisioned live (needs Azure) |
| AC-05 | `207f1fc`, `6ab0fea`: `cosmos_db_dedup` category `utility`; `tests/test_executor_catalog_categories.py` 2 failed before, 4 passed after; dedup suite 78 passed |
| AC-06 | `02f8497`: `tests/test_fan_in_aggregator.py` 5 failed before, 7 passed after, including an in-process join of two single-item branches |
| AC-07 | `92a1b54`: `contentflow-lib/samples/47-event-triage/` (pipeline, two agent definitions, README, synthetic event); static checks in `tests/test_sample_event_triage.py` (types and settings in the catalog, edges, conditions, whole `${ENV_VAR}` addresses, all 18 steps constructible) |
| AC-08 | `92a1b54`: routing tests read the conditions and edges from `pipeline.yaml` and run them through `PipelineExecutor` with `template_renderer` stand-ins; a deliberately broken condition makes them fail |
| AC-09 | `415c5e5`: `tests/test_publish_pipeline.py` 82 passed (validation, dry run without calls, create, update by name, vault create and conflict, HTTP error exit codes, no token in output) |
| AC-10 | `e092d37`: `tests/test_send_service_bus_message.py` 40 passed (message properties, unchanged body, invalid JSON, dry run sends nothing) |
| AC-11 | `bf90014`: `FORK_FEATURES.md` at the root, linked from `README.md` |

Pre-review (fresh context): no CRITICAL; one HIGH (`.dockerignore` let a nested `.venv` into the remote build context, `9e1fc56`) and three sample findings (failure behavior, message ID length, dedup demo, `e07795e`) fixed. Full library suite on `main` after the review fixes: 897 passed, 1 failed (`test_csv_extractor.py::test_tsv_delimiter`, known upstream baseline); `az bicep build` on `infra/bicep/main.bicep` exit 0 with the pre-existing warnings only.