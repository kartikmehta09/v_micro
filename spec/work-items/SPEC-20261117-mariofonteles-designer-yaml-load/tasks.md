# Tasks: SPEC-20261117-mariofonteles-designer-yaml-load

- [x] T001 Converter: sequential edges from `execution_sequence` when `edges` is absent or empty (FR-004; AC-01, AC-06)
- [x] T002 Converter: deterministic default positions for executors without `position` (FR-005; AC-05)
- [x] T003 `loadPipeline`: build the canvas from YAML when nodes are missing or empty; default edges; error message on conversion failure (FR-001, FR-002, FR-003, FR-006; AC-01 to AC-04)
- [x] T004 Validation: `npm ci`, `npm run build`, eslint on changed files, manual verification script for AC-01, AC-05, AC-06; record results below

## Validation results (2026-11-17)

| Check | Command (in `contentflow-web`) | Result |
|---|---|---|
| Install | `npm ci --no-audit --no-fund` | Exit 0, 400 packages; `package-lock.json` unchanged |
| Build | `npm run build` | Exit 0 (`vite build`, 1961 modules transformed); only the existing chunk-size warning |
| Lint | `npx eslint src/components/PipelineBuilder.tsx src/lib/pipelineYamlConverter.ts` | Same problems as the base, none new: `PipelineBuilder.tsx` 2 errors (`no-explicit-any`) and 2 warnings (`exhaustive-deps`); `pipelineYamlConverter.ts` 6 errors (`no-explicit-any`). The new edge uses `MarkerType.ArrowClosed` instead of `as any` so the count stays at 6 |
| Type check | `npx tsc --noEmit -p tsconfig.app.json` | 6 errors, all in files this item does not touch (`executorTypes.tsx`, `api/index.ts`, `templatesApi.ts`); none in the two changed files |
| Manual verification | Throwaway script (not committed): `esbuild` bundle of `pipelineYamlConverter.ts` plus a node script calling `yamlToNodes(yaml, [])` | All checks passed, see below |

Manual verification output (condensed):

- (a) 3 executors without `position`, `execution_sequence: [a, b, c]`: nodes a(250,0) b(250,150) c(250,300); edges `a->b`, `b->c`; edge object has `type: default`, `animated: true`, `markerEnd.type: arrowclosed`, `strokeWidth: 2`.
- (a2) mixed: executor with `position` keeps (10,20) and (5,6); the one without gets (250,150); no `edges` and no `execution_sequence` gives no edges.
- (b) `edges: [{from: a, to: b}]` plus `execution_sequence: [a, b, c]`: only `a->b`.
- (b2) `edges: []` plus `execution_sequence: [a, b]`: `a->b`.
- (c) missing `pipeline` key throws `Error: Failed to parse YAML: Invalid pipeline YAML: missing 'pipeline' key`; a YAML syntax error throws `Error: Failed to parse YAML: missed comma between flow collection entries (2:6)`.

## AC evidence

| AC | Evidence |
|---|---|
| AC-01 | Code: `loadPipeline` (`PipelineBuilder.tsx`) calls `yamlToNodes(pipeline.yaml, executorTypes)` when `nodes` is not a non-empty array and `yaml` is a non-empty string, then re-hydrates and sets the converted nodes and edges. Converter: manual check (a) gives one node per executor and one edge per consecutive pair of `execution_sequence`. Build exit 0. Deployed-designer check: pending, done by the conductor after deployment |
| AC-02 | Code: with stored `nodes` the stored list is used (`Array.isArray` guard); with `edges` null the edge list is `pipeline.edges ?? []`, so `setEdges` never receives null and no `.map` runs on null. Build exit 0. Deployed-designer check: pending, done by the conductor after deployment |
| AC-03 | Code: the `yamlToNodes` call is inside `try`; the `catch` calls `toast.error` with the converter message, logs it with `console.error`, uses empty node and edge lists, and sets a local `conversionFailed` flag, so the function does not throw and the `toast.success("Loaded: …")` message is skipped on failure (`setCurrentPipeline`, the URL update and `checkPipelineExecutions` still run). Manual check (c) confirms the converter throws an `Error` with a message for a missing `pipeline` key and for a syntax error. Build exit 0 (rerun after the `conversionFailed` change). Deployed-designer check: pending, done by the conductor after deployment |
| AC-04 | Code: when stored `nodes` is a non-empty array the converter is not called; the nodes go through the unchanged re-hydration mapping and `setEdges` receives the stored edges as before; the rest of the function is unchanged. Build exit 0. Deployed-designer check: pending, done by the conductor after deployment |
| AC-05 | Manual checks (a) and (a2): positions (250,0), (250,150), (250,300) for executors without `position`; given positions (10,20) and (5,6) kept |
| AC-06 | Manual check (b): `edges` plus `execution_sequence` gives only `a->b`. The `execution_sequence` branch runs only when `edges` is absent or empty (b2 covers the empty case) |
