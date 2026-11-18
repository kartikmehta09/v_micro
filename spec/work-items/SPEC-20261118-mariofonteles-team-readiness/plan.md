# Plan: SPEC-20261118-mariofonteles-team-readiness

| Field | Value |
|---|---|
| Status | Approved (2026-11-18, DEC-20261118-mariofonteles-team-readiness) |
| Constitution check | Principles kept: generic and upstream-compatible (fixes branch from the upstream base), test-first for library and script changes, no swallowed errors and sanitized errors in new code (constitution 1.1.0, `CustomExecutor.md`), no engagement terms |

## 1. Runs (parallel, disjoint paths)

| Run | Branch / worktree | Tasks | Allowed paths |
|---|---|---|---|
| A | `fix/deploy-clean-clone` (`contentflow-wt/deploy-clean-clone`, from `df1d90a`) | T001–T004 | `azure.yaml`, `contentflow-api/Dockerfile`, `contentflow-worker/Dockerfile`, `contentflow-lib/constraints-agent-framework.txt`, `infra/bicep/modules/ai-foundry.bicep`, `infra/bicep/main.bicep`, `infra/bicep/main.parameters.json`, `infra/scripts/post-deploy-api.ps1`, `infra/README.md` |
| B | `feature/cosmos-dedup` (`contentflow-wt/cosmos-dedup`) and `fix/fan-in-single-item` (`contentflow-wt/fan-in-single-item`, from `df1d90a`) | T005–T006 | dedup branch: `contentflow-lib/executor_catalog.yaml` (the `cosmos_db_dedup` category only), `contentflow-lib/tests/test_executor_catalog_categories.py`; fan-in branch: `contentflow-lib/contentflow/executors/fan_in_aggregator.py`, `contentflow-lib/tests/test_fan_in_aggregator.py` |
| C | `feature/sample-event-triage` (`contentflow-wt/sample-event-triage`, from `main`) | T007–T010 | `contentflow-lib/samples/47-event-triage/**`, `contentflow-lib/tests/test_sample_event_triage.py`, `infra/scripts/publish_pipeline.py`, `infra/scripts/send_service_bus_message.py`, `contentflow-lib/tests/test_publish_pipeline.py`, `contentflow-lib/tests/test_send_service_bus_message.py` |
| Conductor | `main` | T011–T013 | `FORK_FEATURES.md`, `README.md` (one link), `spec/`, `.github/.memory.md`, merges |

## 2. Design notes

- **Constraints (T001):** take the pinned `agent-framework*` versions from `uv.lock` (the sandbox branch commit `72917ae` has a proven file); pip uses `-c <file>` for both installs in each Dockerfile.
- **azd (T002):** `remoteBuild: true` belongs under each service's `docker` section (today it sits under the API hooks, where azd ignores it). Hooks use azd's platform keys: `windows` (`shell: pwsh`, `run: ../infra/scripts/post-deploy-api.ps1`) and `posix` (`shell: sh`, the existing script).
- **Models (T003):** `ai-foundry.bicep` gets `param aiModelDeployments array` (default: the current `gpt-4.1-mini` and `gpt-4.1` GlobalStandard, capacity 100). `main.bicep` exposes a parameter with the same default and passes it through; `main.parameters.json` maps it to an azd environment value so it can be overridden without editing Bicep. Choose the mapping that azd supports for arrays (for example a JSON string parsed with `json()`, with an empty value meaning the default) and document it with an example.
- **Dedup category (T005):** `utility`; the test reads the catalog and allows `control_flow` only for loop executors (the existing for-each entries).
- **Fan-in (T006):** normalize a single `Content` to a one-element list at the start of the handler; add tests for single item, list, and list of lists.
- **Sample (T007–T008):** customer-neutral security-incident triage. Steps: `azure_service_bus_input` (content checks) → `cosmos_db_dedup` claim → `foundry_agent` classifier (category from a fixed list or `unknown`) → parallel fan-out to evidence branches gated by step `condition` on the category (Graph and Log Analytics through `http_request` with `template_renderer` helpers; a baseline branch with no condition) → `fan_in_aggregator` join → `foundry_agent` assessment → `template_renderer` deterministic confidence guard → `azure_service_bus_output` (correlation ID = event ID) → `cosmos_db_dedup` complete. Placeholders `${...}` for every address. The in-process test reuses the sample's routing section with `template_renderer` stand-ins (no network).
- **Scripts (T009–T010):** standard library plus `azure-identity` / `azure-servicebus` (already library dependencies); API base URL from an argument or `CONTENTFLOW_API_URL`; the pipeline API body is `{name, description, yaml, enabled}` (the designer builds the canvas from YAML on open, SPEC-20261117-mariofonteles-designer-yaml-load); the vault body is `{name, description, pipeline_id, pipeline_name, tags, save_execution_output, enabled}`.

## 3. Risks

- Merge conflicts in `executor_catalog.yaml` (LRN-20261116-mariofonteles-catalog-merge) and `infra/bicep/main.bicep` (the Service Bus parameters on `main`); the conductor resolves them at merge time.
- The constraints file can drift from `uv.lock`; document the refresh step next to it.
