# Tasks: SPEC-20261119-mariofonteles-edge-conditions

## Run L — `feature/edge-conditions`
- [x] T001 Tests first: `tests/test_conditional_edges.py` covering AC-01 to AC-07 (in-process pipelines with catalog steps available on the upstream base, such as `pass_through` and `field_mapper`, or test-only executors; no network)
- [x] T002 Router executor and marker (`pipeline/_routing.py`); factory builds conditional edges in both modes with validation (FR-001, FR-004)
- [x] T003 `BaseExecutor.handle_content` passes the marker through (FR-002)
- [x] T004 `fan_in_aggregator` ignores markers, forwards a marker when all inputs are markers, and accepts mixed shapes; tests (FR-003)
- [x] T005 `PipelineExecutor` event filter and last non-empty result (FR-005)
- [x] T006 Sample 44 rewritten to run offline (FR-007)
- [x] T007 `PARALLEL_WORKFLOWS_GUIDE.md` conditional routing sections corrected (FR-010)

## Run W — `feature/edge-conditions-web`
- [x] T008 Converter reads and writes conditional edges, labels (FR-008)
- [x] T009 Edge condition dialog and wiring in the Pipeline Builder (FR-009)
- [x] T010 Build, lint, scripted round-trip check (FR-008, FR-009)

## Run S — `feature/sample-event-triage`
- [x] T011 Sample 47 routes with conditional edges; tests updated (FR-010)
- [x] T012 Sample 47 README routing section updated (FR-010)

## Conductor — `main`
- [x] T013 Merge `feature/edge-conditions-web` into `feature/edge-conditions`, then `feature/edge-conditions` into `main`; full library suite, web build
- [x] T014 `FORK_FEATURES.md` (new feature, limitation removed), memory
- [x] T015 Fresh-context pre-review; live check in the sandbox if available; engagement-term scan
- [x] T016 Review fixes: concurrent branches and regex validation (library), input-step pass-through (worker) — Run L; conditional group membership (designer) — Run W (FR-011 to FR-014)
- [x] T017 Live-check fixes: layered layout for pipelines without a canvas (designer, Run W); dedup catalog version bump so existing deployments re-sync the utility category (`feature/cosmos-dedup`)

## Review and live check

- **Pre-review (fresh context, range `546604c..30f6081`):** no CRITICAL or HIGH; two MEDIUM (branches behind a conditional edge ran one after another: targeted messages through one fan-out group are delivered serially; the designer folded a source's ordinary connections into its conditional edge) and two LOW (an invalid `regex_match` pattern passed build-time validation; a conditional edge starting at the input step was dropped by the worker). All four fixed test-first (commits `43257f2`, `ae104bc`, `63f8f24`, `81de26f`); re-check of `30f6081..e8000e2`: no findings.
- **Live check (CAF sandbox, `azd deploy` of `main`):** a synthetic incident-triage demo pipeline (39 steps; one `conditional_parallel` connection from the classifier with five conditions and an unconditional baseline; three branch heads fan out to their lookups; no step conditions) on a new queue. Three synthetic incidents: endpoint (no IP addresses) ran only the baseline and the endpoint branch; mailbox ran the baseline, IP reputation, user lookup and the mailbox branch; identity ran the baseline, IP reputation, user lookup and the identity branch. Every run completed on the first attempt after the old worker revision had drained (the first attempt right after deployment hit the old revision's code and succeeded on redelivery; learning LRN-20261119-mariofonteles-revision-drain). The designer opened the pipeline with the five conditions as connection labels; the live check also found the single-column layout and the dedup step drawn as a loop, both fixed (T017) and confirmed after redeployment.
- **Final validation on `main`:** library 982 passed, 1 known failure (`test_tsv_delimiter`); worker 12 passed; catalog tests 4 passed; `npm run build` passes; converter round-trip and layout script 32/32; ESLint no new problems.
- **Owner feedback (2026-11-19):** conditional connections were drawn as static dashed lines, which looked inactive next to the animated ordinary connections. They are now animated like the others and keep the primary colour and the condition label; canvases saved with the earlier style get the presentation rebuilt on load (`restoreEdgePresentation`, commit `64e70f5`). Round-trip script passes with the new cases (failing first); web build passes; ESLint no new problems; confirmed in the sandbox designer (all 50 connections of the demo animated, the five conditional ones in the primary colour).

## AC evidence

| AC | Evidence |
|---|---|
| AC-01 | `test_conditional_edges.py`: `test_first_match_routes_each_item_to_one_target_and_unknown_to_default[conditional|None|sequential]`, `test_batch_is_split_across_branches_and_each_branch_gets_a_list`, `test_single_content_input_is_routed_as_a_one_item_list`, `test_first_match_without_default_sends_unmatched_item_nowhere` (commit `8e9aa75`) |
| AC-02 | `test_every_match_sends_each_item_to_every_matching_target_and_the_join_fires_once[conditional_parallel|parallel]`, `test_every_match_default_receives_items_that_matched_no_conditional_target`; `test_fan_in_aggregator.py`: `test_pipeline_join_accepts_a_single_item_branch_next_to_routed_branches` and the mixed-shape and marker handler tests |
| AC-03 | `test_two_step_branch_never_touches_non_matching_items_and_the_join_fires`, `test_branch_steps_are_not_called_when_nothing_is_routed_to_them`, `test_not_routed_batch_skips_a_step_with_a_condition_and_the_join_still_fires`, two nested-routing tests |
| AC-04 | `test_item_with_no_match_and_no_default_is_dropped_and_the_join_still_fires`, `test_dropped_item_is_not_in_the_result_of_a_mixed_batch`, `test_step_after_the_join_is_not_called_when_nothing_was_routed_to_any_branch` |
| AC-05 | `test_invalid_conditional_edge_raises_value_error_naming_the_edge_and_the_target` (10 cases), `test_user_executor_ids_cannot_use_the_router_prefix`, `test_target_not_in_the_pipeline_is_skipped_with_a_warning`, `test_conditions_are_parsed_when_the_pipeline_is_built_not_per_item` |
| AC-06 | `test_router_runs_in_the_workflow_but_is_not_reported_by_execute`, `test_router_is_not_reported_by_execute_stream`, `test_result_content_is_the_last_output_that_carries_items`; the API and worker read events only through `PipelineExecutor` |
| AC-07 | `test_ordinary_empty_list_is_still_processed_by_the_first_step`, `test_sequential_parallel_and_join_edges_behave_as_before`, `test_execution_sequence_pipeline_is_unchanged`, per-step-condition tests, `test_run_started_with_an_empty_list_routes_nothing_and_completes`; full suite on `main` after the merge (`f08b122`): 960 passed, 1 known failure (`test_tsv_delimiter`, also failing on the base); baseline before was 897 passed |
| AC-08 | `test_sample_44_first_match_routes_each_ticket_to_one_queue`, `test_sample_44_every_match_routes_each_ticket_to_every_matching_branch`; `python conditional_example.py` offline on `main`: exit 0, six tickets routed per mode, the join ran once per mode (commit `48a5fd4`) |
| AC-09 | Round-trip script (esbuild bundle of the converter, outside the repository): 11/11 cases pass (conditional with default, every match with an unconditional target, sequential/parallel/join, pipeline without a canvas, join after conditional branches, saved canvas JSON); headless browser check against the dev server: labels `data.category == 'A'`, `default` shown on load (commits `c27a8a3`, `9558611`) |
| AC-10 | Headless browser check: double-click and the **Edit condition** button open `EdgeConditionDialog`; editing updates the label; a second default is blocked; first match blocks an unconditional connection; the saved request carries `type: conditional_parallel`; `npm run build` passes; ESLint: no new problems |
| AC-11 | Guide conditional sections rewritten (commit `fc07f0e`); `FORK_FEATURES.md` section 11 and limitations; sample 47 routes with one `conditional_parallel` edge from `classify` (baseline unconditional, three conditions written once; the seven repeated step conditions removed), tests take the sample's edge as written and fail when a condition is removed or the type changed (15, 3 and 19 failures); 48 sample tests pass; full suite on `main` after the merge (`ebb7352`): 965 passed, 1 known failure (commit `de9c953`) |
