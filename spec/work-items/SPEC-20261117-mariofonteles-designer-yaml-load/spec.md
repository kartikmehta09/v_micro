# Spec: Pipeline Builder loads pipelines that have no saved canvas

| Field | Value |
|---|---|
| Work item | SPEC-20261117-mariofonteles-designer-yaml-load |
| Type | Bug fix (web designer) |
| Status | Ready (approved 2026-11-17 by the engineer's instruction to fix the load error) |
| Branch | `fix/designer-yaml-load` from upstream `main` (`df1d90a`), merged into `main` |
| Owner | mariofonteles |

## 1. Problem

A pipeline can be saved without a canvas: the API accepts a pipeline with only `yaml` (for example created by a script, a deployment, or a copy of a sample). Opening such a pipeline in the Pipeline Builder crashes the page with `TypeError: Cannot read properties of null (reading 'map')`, because `loadPipeline` reads `pipeline.nodes.map(...)` and `pipeline.edges` without checking them.

The YAML-to-canvas converter (`yamlToNodes`, used by the YAML tab) has two related gaps that would leave such a pipeline unusable even without the crash:

- It builds connections only from `edges`. Pipelines that use `execution_sequence` (the library samples and many saved pipelines) get no connections.
- Executors without a `position` are all placed at the origin, on top of each other.

## 2. Acceptance criteria

| ID | Given | When | Then |
|---|---|---|---|
| AC-01 | A saved pipeline with `nodes` null (or empty) and valid YAML that uses `execution_sequence` | It is opened from Load Pipeline (or from the `?pipeline=` address) | The canvas shows one node per executor and one connection per consecutive pair in `execution_sequence`; no error in the console |
| AC-02 | A saved pipeline with stored `nodes` and `edges` null | It is opened | It loads with its stored nodes and no connections; no error |
| AC-03 | A saved pipeline with `nodes` null and YAML that cannot be converted | It is opened | An error message is shown, the canvas stays empty, and the page keeps working |
| AC-04 | A saved pipeline with stored `nodes` and `edges` (saved by the designer) | It is opened | It loads exactly as before |
| AC-05 | YAML whose executors have no `position` | It is converted | Each node gets a distinct position in a readable layout; executors that have a `position` keep it |
| AC-06 | YAML that has both `edges` and `execution_sequence` | It is converted | Connections come from `edges` only (unchanged behavior) |

## 3. Requirements

| ID | Requirement | AC |
|---|---|---|
| FR-001 | `loadPipeline` MUST build the canvas from the pipeline's `yaml` with `yamlToNodes` when the stored `nodes` are null, missing, or empty, and MUST treat missing `edges` as an empty list. | AC-01, AC-02 |
| FR-002 | A conversion failure MUST show an error message and leave an empty canvas; it MUST NOT throw. | AC-03 |
| FR-003 | Loading MUST NOT change the stored pipeline (YAML, nodes, edges) until the user saves. | AC-01, AC-04 |
| FR-004 | `yamlToNodes` MUST create sequential connections from `execution_sequence` when `edges` is absent or empty. | AC-01, AC-06 |
| FR-005 | `yamlToNodes` MUST give executors without a `position` distinct, deterministic positions and keep given positions. | AC-05 |
| FR-006 | Pipelines with stored nodes and edges MUST load exactly as before. | AC-04 |

## 4. Out of scope

- The executor category that makes the designer show the dedup step as a loop (separate item).
- A test framework for the web project (constitution principle VII); acceptance uses the production build, lint, and a documented manual verification.
- Supporting the library's multi-pipeline file format (`pipelines:` list) in the designer.

## 5. Validation

- `npm run build` in `contentflow-web` succeeds; `eslint` reports no new problems in the changed files.
- Documented manual verification: a throwaway script bundles `pipelineYamlConverter.ts` and checks AC-01, AC-05 and AC-06 on sample YAML; the deployed designer opens a pipeline saved without a canvas (AC-01 to AC-04).
