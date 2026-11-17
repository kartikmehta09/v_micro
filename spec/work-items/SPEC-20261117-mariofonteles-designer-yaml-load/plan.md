# Plan: SPEC-20261117-mariofonteles-designer-yaml-load

| Field | Value |
|---|---|
| Status | Approved (2026-11-17, engineer instruction "focus on fixing this error when loading the pipeline") |
| Spec | [spec.md](spec.md) |

## Approach

1. `contentflow-web/src/components/PipelineBuilder.tsx`, `loadPipeline`: if `pipeline.nodes` is not a non-empty array and `pipeline.yaml` is a non-empty string, call `yamlToNodes(pipeline.yaml, executorTypes)` inside `try`; on failure show `toast.error` with the converter message and use empty lists. Use `pipeline.edges ?? []` (or the converted edges). Keep the rest of the function (re-hydration from the catalog, sub-pipeline fields, URL update, executions check) unchanged and apply it to the converted nodes too.
2. `contentflow-web/src/lib/pipelineYamlConverter.ts`, `yamlToNodes`:
   - When `pipeline.edges` is missing or empty and `pipeline.execution_sequence` is an array of strings, add one sequential edge per consecutive pair, using the same edge shape as the existing sequential branch.
   - For executors without `position`, assign a deterministic layout (for example one column, x = 250, y = index × 150); executors with `position` keep it.
   - Extend the `PipelineYamlFormat` type with the optional `execution_sequence`.
3. No change to `nodesToYaml`, the API, or the stored data.

## Constitution check

| Principle | Result |
|---|---|
| I Spec first | This spec |
| II Generic | No customer names or values |
| III Existing behavior kept | Pipelines with stored canvases load as before (FR-006); converter behavior with `edges` unchanged (AC-06) |
| VII Tests | No web test framework exists and none is added; build, lint and documented manual verification (PR gate allows it) |

## Validation

- `npm ci` then `npm run build` in `contentflow-web`.
- `npx eslint` on the two changed files: no new problems compared with the base.
- Manual verification script (not committed): bundle the converter with the esbuild that ships with vite, run it on (a) a YAML with `execution_sequence` and no positions, (b) a YAML with `edges` and `execution_sequence`, (c) invalid YAML; record the results in tasks.md.
- After deployment: open a pipeline saved without a canvas in the designer.

## Risks

- Saving a pipeline loaded from YAML regenerates the YAML from the canvas (`nodesToYaml`), which may differ from the original text. Unchanged behavior of the existing YAML tab; noted in the PR description.
