# Tasks: SPEC-20261118-mariofonteles-team-readiness

## Run A — `fix/deploy-clean-clone`
- [ ] T001 Constraints file for the `agent-framework` packages from `uv.lock`; both Dockerfiles install with it (FR-001; AC-01)
- [ ] T002 `azure.yaml`: `remoteBuild: true` under each service's `docker` section; API post-deploy hook with `windows` (PowerShell script) and `posix` variants (FR-002; AC-02)
- [ ] T003 Model deployments as a parameter with today's default, settable from the azd environment (FR-003; AC-03, AC-04)
- [ ] T004 `infra/README.md`: model settings, Windows deployment, constraints refresh; validation with `az bicep build` (FR-003)

## Run B — `feature/cosmos-dedup` and `fix/fan-in-single-item`
- [ ] T005 [P] `cosmos_db_dedup` catalogued as `utility`; test that only loop executors use `control_flow` (FR-004; AC-05)
- [ ] T006 [P] `fan_in_aggregator` accepts a single `Content`; tests (FR-005; AC-06)

## Run C — `feature/sample-event-triage`
- [ ] T007 [P] Sample `47-event-triage`: pipeline YAML, classifier and assessment agent definitions, README (FR-006; AC-07)
- [ ] T008 In-process routing test of the sample (FR-007; AC-08)
- [ ] T009 [P] `infra/scripts/publish_pipeline.py` with unit tests (FR-008; AC-09)
- [ ] T010 [P] `infra/scripts/send_service_bus_message.py` with unit tests (FR-009; AC-10)

## Conductor — `main`
- [ ] T011 `FORK_FEATURES.md` at the root and a link from `README.md` (FR-010; AC-11)
- [ ] T012 Merge the four branches into `main` (`--no-ff`), resolve conflicts, run the full library suite and `az bicep build`
- [ ] T013 Fresh-context pre-review, engagement-term scan, memory update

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
