# Plan and tasks: SPEC-20261202-mariofonteles-executor-icons

| Field | Value |
|---|---|
| Status | Approved (2026-12-02, DEC-20261202-mariofonteles-executor-icons) |
| Constitution check | Generic and upstream-compatible (no engagement terms; the icons describe the executors, not a scenario); no new dependency (`lucide-react` is already used); the web has no unit test runner, so the check is a build, ESLint and a scripted browser check |

## Design notes

- **Same mechanism as upstream.** Catalog entries keep naming their icon in `ui_metadata.icon`; the names resolve through `executorUIIconMap`. The new icons are created with `createLucideIcon` from `lucide-react`, so they render exactly like the library's own icons (`lucide` class, `currentColor`, the `w-5 h-5` size of the map).
- **Icon family.** Each icon is a base glyph with a modifier in the bottom-right corner, as in Lucide's own modifier icons (for example `mail-plus`, `globe-lock`): down to receive, up to send, two-way for a call that reads a response.

| Name | Executor | Glyph |
|---|---|---|
| `service-bus-input` | `azure_service_bus_input` | Two queued messages, arrow down |
| `service-bus-output` | `azure_service_bus_output` | Two queued messages, arrow up |
| `foundry-agent` | `foundry_agent` | Agent (bot) head with a spark antenna |
| `http-request` | `http_request` | Globe, request and response arrows |
| `http-output` | `http_output` | Globe, arrow up |

- **Map gap.** `shield-check` (`cosmos_db_dedup`) is added to the map.
- **Catalog versions.** The five changed entries move to `version: "1.1"` in this repository, because the API refreshes an entry only when its version changes and deployments of this copy already hold `1.0`. A contribution where the entries are new keeps `1.0`.

## Tasks

- [x] T001 Candidate icons on the 24 grid, rendered with `lucide-react` next to the upstream icons they replace; pick one per executor
- [x] T002 `contentflow-web/src/components/icons/executorIcons.ts` with the five icons; map entries in `executorUiMapper.tsx`, plus `shield-check`
- [x] T003 Catalog: icon names and versions of the five entries
- [x] T004 Build, ESLint on the changed files, browser check (palette and canvas with the real catalog through a mock API)
- [x] T005 `FORK_FEATURES.md`, merge into `main`, memory

## AC evidence

Browser check `icon-check.cjs` (outside the repository; mock API serving this branch's `executor_catalog.yaml`, Vite dev server, headless Chrome): a YAML-only pipeline with one step per catalog executor (44) and the icon class of every node. On the base (`abb51f4`) it recorded the icons and failed AC-01 (`azure_service_bus_input` showed `lucide-download`) and AC-03 (`lucide-settings`); on this branch all checks pass.

| AC | Evidence |
|---|---|
| AC-01 | Each of the five executors shows `lucide-service-bus-input`, `lucide-service-bus-output`, `lucide-foundry-agent`, `lucide-http-request` or `lucide-http-output`, and no other of the 44 nodes uses that class. Design: three to four candidates per executor rendered with `lucide-react` at node size and on the 24 grid, next to the upstream icons |
| AC-02 | The five icons render with `viewBox="0 0 24 24"`, `fill="none"`, `stroke="currentColor"`, `stroke-width="2"`, round caps and joins, and the `lucide w-5 h-5` classes; every centre line stays between 2 and 22, so strokes keep the 1 px padding |
| AC-03 | `cosmos_db_dedup` shows `lucide-shield-check` (the base showed `lucide-settings`) |
| AC-04 | The other 38 executors show the same icon class as on the base; no console errors |
| AC-05 | The five entries are at `version: "1.1"`; the API (`executor_catalog_service.py`) rewrites an entry only when its version differs from the stored one |

Also: `npm run build` passes; ESLint reports nothing on the two changed files; `tsc --noEmit -p tsconfig.app.json` reports the same 6 errors as before the change (in untouched files); library suite: see the milestone.
