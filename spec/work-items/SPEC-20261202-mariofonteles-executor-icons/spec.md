# Spec: Distinct designer icons for the new executors

| Field | Value |
|---|---|
| Work item | SPEC-20261202-mariofonteles-executor-icons |
| Type | Improvement (designer, executor catalog) |
| Status | Ready (approved 2026-12-02 by the conductor under the owner's request for icons exclusive to the Service Bus, Foundry agent and HTTP executors, in the upstream style; DEC-20261202-mariofonteles-executor-icons) |
| Branch | `feature/executor-icons` from `main` (the entries it changes exist only on `main`); merged into `main` |
| Owner | mariofonteles |

## 1. Problem

The designer draws each executor with the [Lucide](https://lucide.dev) icon named in its catalog entry (`ui_metadata.icon`), resolved by `contentflow-web/src/lib/executorUiMapper.tsx`; a name missing from that map falls back to a gear. The new executors reuse icons of existing ones, so they cannot be told apart in the palette or on the canvas:

| Executor | Icon today | Also used by |
|---|---|---|
| `azure_service_bus_input` | `download` | `azure_blob_content_retriever`, `content_retriever` |
| `azure_service_bus_output` | `cloud-upload` | `azure_blob_output` |
| `foundry_agent` | `brain` | `azure_openai_agent` |
| `http_request`, `http_output` | `globe` | `language_detector` |

`cosmos_db_dedup` declares `shield-check`, which is not in the map, so it shows the gear.

## 2. Acceptance criteria

| ID | Given | When | Then |
|---|---|---|---|
| AC-01 | The designer with the catalog | The palette and a pipeline using the new executors are shown | `azure_service_bus_input`, `azure_service_bus_output`, `foundry_agent`, `http_request` and `http_output` each show an icon that no other executor uses |
| AC-02 | The new icons | They are rendered | They follow Lucide's rules (24×24 grid, stroke width 2, round caps and joins, no fill, 1 px padding) and are rendered by `lucide-react` like the upstream icons, so size, colour and stroke settings apply the same way |
| AC-03 | The `cosmos_db_dedup` entry | It is shown | Its declared `shield-check` icon is drawn instead of the gear |
| AC-04 | Existing executors and saved pipelines | They are shown | Their icons are unchanged |
| AC-05 | Deployments with the earlier catalog | The API starts with the new catalog | The changed entries have a new `version`, so the API refreshes them |

## 3. Out of scope

- Icons of upstream executors whose names are missing from the map (for example `database`, `workflow`, `table`): an upstream gap, not part of this work.
- `template_renderer` keeps `file-text`.
