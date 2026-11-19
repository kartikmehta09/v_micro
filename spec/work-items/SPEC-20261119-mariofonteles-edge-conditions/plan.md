# Plan: SPEC-20261119-mariofonteles-edge-conditions

| Field | Value |
|---|---|
| Status | Approved (2026-11-19, DEC-20261119-mariofonteles-edge-conditions) |
| Constitution check | Generic and upstream-compatible (branches from the upstream base plus the two fixes they extend); test-first for library code; no swallowed errors and sanitized errors (constitution 1.1.0, `CustomExecutor.md`); no engagement terms |

## 1. Runs

| Run | Branch / worktree | Tasks | Allowed paths |
|---|---|---|---|
| L (library) | `feature/edge-conditions` (`contentflow-wt/edge-conditions`, from `fix/fan-in-single-item`) | T001–T007 | `contentflow-lib/contentflow/pipeline/pipeline_factory.py`, `contentflow-lib/contentflow/pipeline/_pipeline_executor.py`, `contentflow-lib/contentflow/pipeline/_routing.py` (new), `contentflow-lib/contentflow/executors/base.py`, `contentflow-lib/contentflow/executors/fan_in_aggregator.py`, `contentflow-lib/tests/test_conditional_edges.py` (new), `contentflow-lib/tests/test_fan_in_aggregator.py`, `contentflow-lib/samples/44-conditional-routing/**`, `contentflow-lib/samples/PARALLEL_WORKFLOWS_GUIDE.md` |
| W (designer) | `feature/edge-conditions-web` (`contentflow-wt/edge-conditions-web`, from `fix/designer-yaml-load`) | T008–T010 | `contentflow-web/src/lib/pipelineYamlConverter.ts`, `contentflow-web/src/components/PipelineBuilder.tsx`, `contentflow-web/src/components/EdgeConditionDialog.tsx` (new) |
| S (sample 47 and docs) | `feature/sample-event-triage` after `main` is merged into it | T011–T012 | `contentflow-lib/samples/47-event-triage/**`, `contentflow-lib/tests/test_sample_event_triage.py` |
| Conductor | `main` | T013–T015 | merges, `FORK_FEATURES.md`, `spec/`, `.github/.memory.md` |

## 2. Design notes

- **Router (T001–T002):** a small `Executor` subclass (not a `BaseExecutor`, not in the catalog) in `pipeline/_routing.py`, created per conditional edge with an id that user ids cannot take (for example `__route__<source>`; the factory rejects user ids with that prefix). Its handler accepts `Union[Content, List[Content]]`, normalizes to a list, evaluates each item with `SecureConditionEvaluator` against `content.model_dump()`, and calls `ctx.send_message(batch, target_id=<target>)` once per target: the routed items, or a marker. It does not yield output. Conditions are parsed once at build time. A marker input is forwarded as a marker to every target.
- **Wiring:** `builder.add_edge(source, router)` then `builder.add_fan_out_edges(router, targets)`; the fan-out runner delivers targeted messages to one target only.
- **Marker:** a `list` subclass (for example `NotRoutedBatch`) defined in one module and imported where needed; empty, falsy, survives `copy.deepcopy`. `BaseExecutor.handle_content` checks it first (before `enabled` and `condition`) and sends and yields it unchanged.
- **Fan-in:** in the merge, drop marker inputs; if nothing is left, forward a marker. Keep the single-item and flat-list behavior of `fix/fan-in-single-item`, and widen the handler so a join can receive a single `Content` from one branch and a list from another.
- **PipelineExecutor:** filter events whose executor id is a router id (one helper shared by `execute` and `execute_stream`); pick the last output event with non-empty data that is not a marker.
- **Validation:** build-time `ValueError` with the source id and target id; use `SecureConditionEvaluator.parse_condition_string` to validate conditions.
- **Designer (T008–T010):** conditional connections carry `data: { condition?: string, isDefault?: boolean }` and a `label`; the source's mode is stored on each of its outgoing edges as `data.routingMode: "first" | "all"` (YAML `conditional` / `conditional_parallel`). `yamlToNodes` reads target objects; `nodesToYaml` writes a conditional edge for a source when any of its outgoing connections has a condition or is the default, otherwise the existing logic. Editing: double-click a connection (or a button shown when one connection is selected) opens `EdgeConditionDialog` with the condition text, a default checkbox and the mode; saving updates the connection and marks unsaved changes. Labels use React Flow's `label`, `labelBgStyle` and `labelStyle`.
- **Sample 47 (T011):** the classifier's outgoing edge becomes `conditional_parallel` with the baseline branch unconditional and one condition per evidence branch; the per-step `condition` settings that only repeat the routing are removed (conditions that test other fields, such as `is_not_empty` on the user, stay on the step that needs them).

## 3. Risks

- Framework type validation of the router's outgoing edges (the router must declare output types compatible with the targets' handlers).
- Consumers that read executor ids from events (API, worker) must not see router ids; covered by the event filter.
- The marker must not reach output executors as data (it carries no items; output executors never process it because `BaseExecutor` passes it through).
