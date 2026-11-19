# Spec: Conditions on pipeline connections (conditional edges)

| Field | Value |
|---|---|
| Work item | SPEC-20261119-mariofonteles-edge-conditions |
| Type | Feature (pipeline engine, designer, samples, docs) |
| Status | Ready (approved 2026-11-19 by the conductor under the owner's instruction "fix it as a separate branch and then bring it to main"; DEC-20261119-mariofonteles-edge-conditions) |
| Branches | `feature/edge-conditions` (library, samples, docs) from `fix/fan-in-single-item` (`02f8497`, upstream base `df1d90a` plus the fan-in fix); `feature/edge-conditions-web` (designer) from `fix/designer-yaml-load` (`b45b83d`), merged into `feature/edge-conditions`; then `feature/edge-conditions` merged into `main` |
| Owner | mariofonteles |

## 1. Problem

The upstream documentation (`samples/PARALLEL_WORKFLOWS_GUIDE.md`, "Conditional Routing") and sample `44-conditional-routing` put routing conditions on the connection:

```yaml
edges:
  - from: classify
    to:
      - target: path_a
        condition: "data.category == 'A'"
      - target: path_b
        condition: "data.category == 'B'"
      - target: other
        condition: default
    type: conditional
```

The pipeline factory never builds this. `_determine_start_executor` reads the targets, but the edge itself goes to `_add_sequential_edge`, which receives a list of dictionaries and fails (or, for `type: parallel`, the dictionaries are treated as executor ids and skipped). The only routing that works today is the per-step `condition` setting, which must be repeated on every step of a branch. The web designer has no notion of a condition on a connection: loading such YAML creates broken connections, and saving from the canvas would drop the conditions.

The Agent Framework supports conditional edges, but a framework condition drops the message on a false result, and a fan-in (join) waits for a message from every source. A join after conditional branches would therefore never fire. ContentFlow messages are batches (`List[Content]`), so routing must also work per item, not per batch.

## 2. Behavior

- **Per item.** A conditional edge evaluates each item of the incoming batch (or the single item) against each target's condition, with the same condition language and evaluation context as the per-step `condition` (`content.model_dump()`: `data.*`, `id.*`, `summary_data.*`; operators `==`, `!=`, `>`, `>=`, `<`, `<=`, `contains`, `not_contains`, `in`, `not_in`, `starts_with`, `ends_with`, `regex_match`, `is_empty`, `is_not_empty`, combined with `and` / `or`).
- **Two modes.**
  - `type: conditional` (also when `type` is omitted or `sequential` and `to` holds targets with conditions): **first match**. Each item goes to the first target, in the order written, whose condition is true; if none is true, to the `default` target.
  - `type: conditional_parallel` (also `type: parallel` when `to` holds target objects): **every match**. Each item goes to every target whose condition is true; a target written without `condition` receives every item; the `default` target receives the items that matched no conditional target.
- **Default.** `condition: default` marks the default target; at most one per edge. An item that matches nothing and has no default does not continue past that edge (logged at debug level with the item id).
- **Joins keep working.** A target that receives no items from a conditional edge still receives a message: an empty "not routed" batch. Every executor passes a not-routed batch downstream without processing it (no calls, no side effects), so the branch's later steps also pass it on and a downstream join (`fan_in_aggregator`) receives a message from every branch. The join merges the items that were routed and ignores not-routed batches; when every input is not routed, it forwards a not-routed batch.
- **Branches.** The condition is written once, on the connection; every step after it in the branch only sees the routed items. Per-step `condition` settings still work and can be combined.
- **Shape.** Routed messages are lists (a single incoming `Content` is routed as a one-item list).
- **Internal routing step.** The factory implements a conditional edge with an internal routing executor between the source and the targets. It is not part of the pipeline definition, is not reported in `PipelineExecutor` events or results, and its id cannot collide with user executor ids.
- **Results.** `PipelineExecutor.execute` returns the data of the last output event that carries items (an empty or not-routed output never replaces it).
- **Validation at build time.** A target object without `target`, an unparsable condition, more than one default, a `conditional` edge target without `condition`, or an unknown key in a target object raises a `ValueError` that names the edge and the target. Targets that are not in the pipeline (for example disabled executors) are skipped with a warning, as for the other edge types.
- **Genuine empty batches are unchanged.** An ordinary empty list (for example the API's test run starts a pipeline with `[]`) is still processed as before.

## 3. Acceptance criteria

| ID | Given | When | Then |
|---|---|---|---|
| AC-01 | A pipeline whose `classify` step has a `conditional` edge to three targets and a default | Items with each category run | Each item reaches exactly the first matching target, unknown categories reach the default, and no other target processes it |
| AC-02 | A `conditional_parallel` edge with one unconditional target and two conditional ones, followed by a join | A batch of items with mixed categories runs | Each item reaches the unconditional target and every target whose condition it meets; the join fires once and its output contains every item once, merged across branches |
| AC-03 | A branch of two steps after a conditional edge | An item that does not match the branch runs | Neither step of the branch processes it (verified with steps that would change the item), and the join still fires |
| AC-04 | An item that matches no target and the edge has no default | It runs | It does not reach any target; the run completes; downstream joins still fire |
| AC-05 | Invalid conditional edges (missing `target`, bad condition, two defaults, `conditional` target without condition, unknown key) | The pipeline is built | A `ValueError` names the edge and the problem |
| AC-06 | A pipeline with a conditional edge | It runs through `PipelineExecutor.execute` and `execute_stream` | No event names the internal routing step; `result.content` is the last non-empty output |
| AC-07 | Existing pipelines (sequential, parallel, join, `execution_sequence`, per-step conditions, an API-style run that starts with `[]`) | They run | Behavior is unchanged; the full library suite has no new failures |
| AC-08 | Sample `44-conditional-routing` | It runs offline with the library environment | It demonstrates both modes and a default with catalog executors, without Azure services |
| AC-09 | The designer loads YAML with conditional edges | The canvas opens | Each conditional connection shows its condition (or `default`) as a label; saving produces YAML with the same targets, conditions and mode |
| AC-10 | A user selects a connection in the designer | They edit its condition | They can set or clear the condition, mark it as the default, and choose the source's mode (first match or every match); the YAML view and the saved pipeline reflect it |
| AC-11 | `PARALLEL_WORKFLOWS_GUIDE.md`, `FORK_FEATURES.md`, sample 47 | A reader follows them | The documented syntax and semantics match the implementation; sample 47 routes with conditions on the classifier's connections instead of repeated step conditions |

## 4. Requirements

| ID | Requirement | AC |
|---|---|---|
| FR-001 | The factory MUST build edges whose `to` contains target objects as conditional edges, in the two modes of section 2, with an internal routing executor and targeted messages. | AC-01, AC-02 |
| FR-002 | Targets without routed items MUST receive a not-routed marker batch; `BaseExecutor.handle_content` MUST pass a marker downstream (send and yield) without calling `process_input`, including when the executor is disabled or has a step condition. | AC-02, AC-03, AC-04 |
| FR-003 | `fan_in_aggregator` MUST ignore marker inputs when merging and forward a marker when all inputs are markers; it MUST also accept branches that send different shapes (a single `Content` from one branch and a list from another, resolving OI-20261118-mariofonteles-fan-in-mixed). | AC-02, AC-04 |
| FR-004 | The factory MUST validate conditional edges at build time as in section 2 and raise `ValueError` with the edge and the problem; error messages MUST NOT include item data. | AC-05 |
| FR-005 | `PipelineExecutor` MUST omit events of internal routing executors from `execute` and `execute_stream`, and `execute` MUST return the last output that carries items. | AC-06 |
| FR-006 | Existing edge types and ordinary empty lists MUST behave as before. | AC-07 |
| FR-007 | Sample 44 MUST be rewritten to run offline with catalog executors and demonstrate first match, every match, a default, and a join. | AC-08 |
| FR-008 | The designer converter MUST read and write conditional edges (targets, conditions, default, mode) and show the condition as the connection label. | AC-09 |
| FR-009 | The designer MUST let the user edit a connection's condition, default flag and the source's mode. | AC-10 |
| FR-010 | The guide, `FORK_FEATURES.md`, sample 47 and its tests MUST use and describe conditional edges. | AC-11 |
| FR-011 | Branches after a conditional edge MUST start concurrently, as after a `parallel` edge (review finding, 2026-11-19). | AC-02 |
| FR-012 | Build-time validation MUST compile every `regex_match` pattern of a conditional edge (review finding). | AC-05 |
| FR-013 | When the worker removes an already-run input executor that is the source of a conditional edge, the edge MUST keep routing (the input executor is replaced by a pass-through step with the same id) (review finding). | AC-01 |
| FR-014 | The designer MUST keep a source's ordinary connections (including join sources) separate from its conditional edge; only connections that belong to the conditional group are written into it (review finding). | AC-09 |

## 5. Out of scope

- `wait_strategy: first` and other join strategies (unchanged; joins wait for every incoming branch).
- Conditions on join edges or on `execution_sequence` pipelines.
- Copying items per branch (routed items are the same objects, as with today's fan-out).
- Pushing to GitHub (needs the owner's authorization).

## 6. Validation

- Library tests with the venv (`PYTHONPATH=.`): new tests for the factory, router, marker handling, fan-in and `PipelineExecutor`; full suite with no new failures (known baseline failure `test_tsv_delimiter`).
- Web: `npm run build`, eslint on the changed files with no new problems, and a scripted round-trip check of the converter (YAML → canvas → YAML).
- Sample 44 and sample 47 routing tests run offline.
- Live check in the sandbox deployment if available: a pipeline with conditional connections opens in the designer with labels and runs in the worker.
