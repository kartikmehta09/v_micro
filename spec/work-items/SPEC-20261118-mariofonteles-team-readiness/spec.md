# Spec: Team readiness of the CAF ContentFlow copy

| Field | Value |
|---|---|
| Work item | SPEC-20261118-mariofonteles-team-readiness |
| Type | Fixes and samples (deployment, designer catalog, fan-in, composed sample, helper scripts, feature summary) |
| Status | Ready (approved 2026-11-18 by the conductor under the owner's instruction to add what the team needs to work on its own; DEC-20261118-mariofonteles-team-readiness) |
| Branches | `fix/deploy-clean-clone` and `fix/fan-in-single-item` from the upstream base (`df1d90a`); `feature/cosmos-dedup` (category fix); `feature/sample-event-triage` from `main`; all merged into `main` |
| Owner | mariofonteles |

## 1. Problem

The CAF team will take this copy and build event-driven pipelines with its generic capabilities without the original engineer. Today:

- A clean clone does not deploy: the API and worker images do not build from a clean cache (pip cannot resolve `agent-framework==1.0.0` subpackages; OI-20261116-mariofonteles-image-build), `azure.yaml` builds images locally and runs an `sh` hook, so `azd deploy` fails on Windows without Docker or Git Bash (OI-20261116-mariofonteles-azd-portability), and the model deployments are fixed, so provisioning fails in regions without quota for them (OI-20261116-mariofonteles-model-quota). The proven workarounds exist only on a sandbox branch that is not for merge.
- The designer treats the `cosmos_db_dedup` step as a for-each loop, because it is catalogued as `control_flow` (OI-20261117-mariofonteles-dedup-category).
- `fan_in_aggregator` fails with `NotImplementedError` when a branch sends a single item instead of a list (OI-20261117-mariofonteles-conditional-routing, gap 2).
- No sample shows how the new capabilities compose into the event-triage pattern (Service Bus intake, dedup, classifier agent, step conditions, join, assessment agent, deterministic guard, Service Bus output), and the upstream conditional-routing material uses edge conditions that are never built.
- Nothing lets a team member publish a pipeline or send a test message without the web UI.
- There is no single page listing what this copy adds to upstream.

## 2. Acceptance criteria

| ID | Given | When | Then |
|---|---|---|---|
| AC-01 | A clean clone of `main` | The API and worker images are built (`docker build` or a remote build) | `pip` installs `contentflow-lib` and the service requirements with the committed constraints file, without resolving pre-release conflicts by hand |
| AC-02 | `azure.yaml` on `main` | `azd deploy` runs on Windows without Docker Desktop or Git Bash | Images are built remotely for the three services, and the API post-deploy hook runs with PowerShell on Windows and `sh` elsewhere |
| AC-03 | `azd provision` with no model settings | It runs | The same two model deployments as before are created (no behavior change) |
| AC-04 | An azd environment that sets the model deployment settings | `azd provision` runs | The Foundry account gets the configured deployments (name, model name, version, SKU, capacity) instead of the defaults |
| AC-05 | The executor catalog | The designer reads it | `cosmos_db_dedup` is a plain step (not a loop container); only loop executors use the `control_flow` category, enforced by a test |
| AC-06 | A `fan_in_aggregator` whose input is a single `Content` item | The pipeline runs | It aggregates the item like a one-element list instead of failing |
| AC-07 | Sample `47-event-triage` | A team member reads it | It shows a customer-neutral event-triage pipeline that uses the new executors, two agent definitions for the publishing script, and a README that explains step conditions as the supported routing mechanism and lists the edge-condition gap |
| AC-08 | The sample's routing section | A test runs it in process with local stand-ins for the external calls | Only the branches whose condition matches the category run, the baseline branch always runs, an unknown or missing category runs only the baseline, and the join produces one item |
| AC-09 | `infra/scripts/publish_pipeline.py` with a pipeline YAML file | It runs against a ContentFlow API (or `--dry-run`) | It validates the YAML offline, creates or updates the pipeline by name, and optionally creates a vault bound to it; the dry run contacts no service |
| AC-10 | `infra/scripts/send_service_bus_message.py` with a JSON file | It runs | It sends one message to the named queue with Microsoft Entra authentication (message ID, correlation ID, session ID and subject optional) |
| AC-11 | The repository root | A reviewer opens it | `FORK_FEATURES.md` lists every capability this copy adds to upstream, with the files, samples, and known limitations, and `README.md` links to it |

## 3. Requirements

| ID | Requirement | AC |
|---|---|---|
| FR-001 | A constraints file in `contentflow-lib` MUST pin the `agent-framework` packages to the versions in `uv.lock`; both Dockerfiles MUST install the library and the service requirements with it. | AC-01 |
| FR-002 | `azure.yaml` MUST set `remoteBuild: true` in the `docker` section of each service and MUST give the API post-deploy hook a Windows variant (PowerShell) with the same behavior as the `sh` script. | AC-02 |
| FR-003 | The model deployments of the Foundry module MUST be a parameter whose default equals today's two deployments, settable from the azd environment; `infra/README.md` MUST document it. `main.json` is not regenerated (DEC-20261110-mariofonteles-servicebus-mainjson). | AC-03, AC-04 |
| FR-004 | `cosmos_db_dedup` MUST be catalogued as `utility`; a test MUST fail when a non-loop executor uses `control_flow`. | AC-05 |
| FR-005 | `fan_in_aggregator` MUST accept a single `Content` as well as a list, with unchanged results for lists. | AC-06 |
| FR-006 | Sample `47-event-triage` MUST contain a pipeline YAML, two agent definitions (classifier, assessment), and a README; it MUST be customer-neutral and use synthetic data only. | AC-07 |
| FR-007 | A test MUST run the sample's routing section in process (no network) and check AC-08. | AC-08 |
| FR-008 | `publish_pipeline.py` MUST validate the YAML (a `pipeline` key with a name and executors) before any call, create or update the pipeline by name through the ContentFlow API, optionally create a vault, print the IDs, never print secrets, and support `--dry-run`; unit tests MUST cover it without network. | AC-09 |
| FR-009 | `send_service_bus_message.py` MUST send a JSON file as one message with the default Azure credential and optional message properties; unit tests MUST cover the message it builds without network. | AC-10 |
| FR-010 | `FORK_FEATURES.md` MUST exist at the root and be linked from `README.md`. | AC-11 |

## 4. Out of scope

- Building edge-level conditions in the pipeline factory (upstream gap; documented).
- Worker changes for failed runs and runs longer than 300 s (OI-20261116-mariofonteles-failed-runs, OI-20261116-mariofonteles-worker-visibility; documented as limitations).
- Refreshing `uv.lock` (the delivery network cannot reach the PyPI file host; OI-20261116-mariofonteles-lock-refresh).
- A second catalog entry for `http_request` as an output (OI-20261117-mariofonteles-http-output-entry).
- Pushing to GitHub (needs the owner's authorization).

## 5. Validation

- Library tests with the venv (`PYTHONPATH=.`): the new tests pass, and the full suite on `main` has no new failures (baseline known failure `test_tsv_delimiter`).
- `az bicep build` on `infra/bicep/main.bicep` succeeds; azd configuration reviewed against the schema.
- Image build evidence: the same constraints approach built both images remotely in the sandbox on 2026-11-16 (OI-20261116-mariofonteles-image-build); a rebuild is not required for this item.
- Engagement-term scan over the tree and the unpushed history before any push.
