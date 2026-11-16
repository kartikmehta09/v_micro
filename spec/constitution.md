# ContentFlow — Engineering Constitution

**Version:** 1.1.0 · **Status:** Ratified (provisional) · **Ratified:** 2026-11-10 · **Last amended:** 2026-11-16
**Owners:** tech lead — mariofonteles, architect — mariofonteles · **Approved by:** repository owner (mariofonteles), 2026-11-10, under an autonomous-execution instruction; confirmation at review is tracked as OI-20261110-mariofonteles-constitution-confirm · **Decision:** DEC-20261110-mariofonteles-constitution; amendment 1.1.0 approved by the repository owner on 2026-11-16 (DEC-20261116-mariofonteles-constitution-1-1)
**Derived from:** `AGENTS.md`, `infra/README.md`, `contentflow-lib/CustomExecutor.md`, existing executors, connectors, tests, and infrastructure modules

> Every work item plan runs a constitution check. A `MUST` violation is a CRITICAL analysis finding. Amend this document only through the `faf-genai-sdd-constitution` skill.

## Principles

### I. Spec first

- **MUST:** every change traces to an approved work item spec (`AC`, `FR`, `SC`) or a bug report.
- **Rationale:** the approved spec is the only authoritative definition of the work.
- **Verified by:** plan AC-to-test matrix and pre-review analysis.

### II. Reusable, solution-agnostic accelerator

- **MUST:** product code, infrastructure, samples, and documentation stay generic; no customer, tenant, or engagement-specific names, identifiers, or business rules.
- **SHOULD:** new capabilities are configurable through executor settings and deployment parameters rather than code forks.
- **Rationale:** ContentFlow is a reusable accelerator.
- **Verified by:** repository search before review.

### III. Follow existing extension points

- **MUST:** new processing capabilities are executors registered in `contentflow-lib/executor_catalog.yaml` with a complete `settings_schema`; reusable service access lives in `contentflow/connectors/`; settings support `${ENV_VAR}` substitution.
- **MUST:** existing executors and pipelines keep their behavior; new hooks on shared base classes are optional with no-op defaults.
- **Rationale:** the API, UI, and workers discover executors from the catalog.
- **Verified by:** existing tests stay green; catalog parses.

### IV. Identity-based access and secure defaults

- **MUST:** Azure resources deployed by ContentFlow use managed identity and Azure RBAC; local or key authentication is disabled by default where the service supports it; no secrets in code, templates, outputs, or logs.
- **MUST:** in `ailz-integrated` mode, data services use private endpoints with the AI Landing Zone private DNS zones and public network access disabled.
- **MUST:** an error that an executor sanitizes at run time to keep content, payload, or credential values out of logs and results carries no original exception: it is raised after the `except` block (not `from None` inside it), so `__context__` and `__cause__` are empty. See `contentflow-lib/CustomExecutor.md`, "Error Handling and Logging".
- **Rationale:** parity with the basic and AI Landing Zone integrated deployment modes; an attached original exception can carry the very data the sanitized message removes.
- **Verified by:** template review and Bicep build; unit tests that assert `__context__` and `__cause__` are `None` on every sanitized error path.

### V. Optional components are opt-in and seamless

- **MUST:** optional infrastructure is controlled by a deployment parameter that `azd` prompts for (or reads from the azd environment), and leaves the deployment unchanged when disabled.
- **MUST:** optional components work in both `basic` and `ailz-integrated` modes, fail fast with an actionable message when a mode prerequisite is missing, and are discoverable by the AILZ helper script.
- **Rationale:** consistent operator experience with the existing deployment modes.
- **Verified by:** Bicep build and lint; helper script syntax check.

### VI. Reliable messaging semantics

- **MUST:** input sources acknowledge work only after it is durably recorded and queued; failures leave the work recoverable by the source; malformed input is isolated with a reason.
- **Rationale:** at-least-once delivery without silent loss.
- **Verified by:** unit tests of acknowledgement behavior.

### VII. Tests follow the repository standard

- **MUST:** library changes have pytest unit tests in `contentflow-lib/tests/` in the existing style (mocks, `pytest-asyncio`); no new test frameworks or test types.
- **SHOULD:** infrastructure is validated with the toolchain's static checks (`az bicep build`/`lint`, `terraform fmt`/`validate`).
- **Rationale:** minimal, maintainable verification aligned with the accelerator.
- **Verified by:** validation plan in each work item.

## Quality gates

| Gate | When | Passes when |
|---|---|---|
| Spec ready | Before planning | Spec quality checklist passes; no open clarification that changes behavior; approved by the repository owner (Product Owner role) |
| Plan approved | Before implementation | Constitution check passes; analysis has no CRITICAL finding; explicit approval or autonomous-execution instruction with nothing blocking |
| Pull request | Before merge | Acceptance scenarios have passing tests or documented manual verification; AC evidence table complete; existing tests pass; Bicep builds; Terraform validates |

## Work definition

- **Authority:** the approved `spec.md` of each work item is the only authoritative definition of the work. User stories and features are optional inputs and never override an approved spec.
- **Backlog mode:** `spec-only`.

## Technical constraints

| Constraint | Value | Source |
|---|---|---|
| Language and runtime | Python 3.12+ (`contentflow-lib`, API, worker); React/TypeScript (web) | `AGENTS.md` |
| Hosting | Azure Container Apps, deployed with azd and Bicep | `azure.yaml`, `infra/README.md` |
| Deployment modes | `basic` (public endpoints) and `ailz-integrated` (private endpoints in an existing AI Landing Zone) | `infra/bicep/main.bicep` |
| Infrastructure modules | Azure Verified Modules where available | `infra/bicep/modules/` |

## Governance

- **Amendments:** proposed with a reason, approved by the owners, recorded as a decision.
- **Versioning:** MAJOR for removed or redefined principles; MINOR for added principles or gates; PATCH for clarifications.
- **Compliance review:** the analysis of each work item checks this document.

## Amendment log

| Version | Date | Change | Decision | Affected work items |
|---|---|---|---|---|
| 1.0.0 | 2026-11-10 | Initial ratification (provisional) | DEC-20261110-mariofonteles-constitution | SPEC-20261110-mariofonteles-servicebus-connector |
| 1.1.0 | 2026-11-16 | MINOR: principle IV expanded — run-time sanitized errors carry no original exception (`__context__`/`__cause__` empty), verified by unit tests. Reason: recurring pre-review finding in three work items (LRN-20261116-mariofonteles-chained-errors), approved by the repository owner. The companion rule "no silent error swallowing" is documented in `contentflow-lib/CustomExecutor.md` | DEC-20261116-mariofonteles-constitution-1-1 | None to re-check: the five SPEC-20261116 work items already comply (fixed in their pre-reviews); existing Service Bus executors only chain configuration errors at creation, which carry no run-time content |
