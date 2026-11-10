# Analysis — SPEC-20261110-mariofonteles-servicebus-connector (pre-review)

**Date:** 2026-11-10 · **Mode:** pre-review · **Analysts:** fresh-context general-purpose subagents (round 1: code and tests; infrastructure and docs; round 2: full re-check at commit `27fce4f`), dispositions by FAF-Execution-Conductor
**Inputs:** [spec.md](spec.md) (R2), [plan.md](plan.md) (revision 2), [tasks.md](tasks.md) (T001–T025), `spec/constitution.md` 1.0.0, implementation diff against `upstream/main`
**Previous analysis (pre-implementation, 2026-11-10, commit `330a383`):** CRITICAL 0, HIGH 0, MEDIUM 1 (A1: AC-11, AC-13, AC-14 need a deployment to be fully proven; accepted), LOW 1 (A2: T005 ordering; accepted); coverage 100%.

## Summary

| Round | CRITICAL | HIGH | MEDIUM | LOW | Result |
|---|---|---|---|---|---|
| 1 (after run 3) | 0 | 1 | 10 | 8 | Fixes required → plan revision 2, runs 4 and 5 |
| 2 (after revision 2) | 0 | 0 | 1 | 8 | Ready for review; remaining items fixed or dispositioned below |

Coverage at round 2: 18/18 acceptance scenarios with evidence (AC-11 to AC-14 static only; AC-16 without `terraform plan`), 14/14 functional requirements and 4/4 success criteria mapped; every task maps to an AC, FR, SC, or is SUPPORT.

Validation after the last fix: Service Bus tests 25 passed; library suite 54 passed, 1 failed (`tests/test_csv_extractor.py::test_tsv_delimiter`, fails on the untouched baseline); `az bicep build` exit 0; lint warnings identical to `upstream/main`; Terraform `fmt -check`, `init -backend=false`, `validate` exit 0.

## Round 1 findings and dispositions

| ID | Severity | Finding | Disposition |
|---|---|---|---|
| A-F1 | HIGH | Claim-check content kept `source_type=azure_service_bus`, so `azure_blob_content_retriever` could not fetch the payload (AC-04) | Fixed: plan rev. 2 §4.2; T020 (`source_type=azure_blob`, `source_name=<account>`, origin in `data.service_bus.source`) |
| A-F2 | MEDIUM | Allowed storage account optional; loose host check | Fixed: T020 (required with `blob_reference_field`; host `<account>.blob.<suffix>`) |
| A-F3 | MEDIUM | Completion failure after hand-off silently redelivers; no test | Fixed: T021 (logs with message ID, test); at-least-once documented (T025) |
| A-F4 | MEDIUM | Worker acknowledgement path has no automated test | Accepted: `contentflow-worker` has no test suite and constitution VII forbids new test types; verified by review; covered by integration testing |
| A-F5 | MEDIUM | Output connector never closed; one AMQP connection per execution | Fixed: T022 (released after each `process_input`, re-initialized lazily) |
| A-F6 | LOW | Catalog polling default not applied by the worker | Documented (T025); worker behavior is upstream |
| A-F7 | LOW | Unexpected mapping error aborts the crawl | Fixed: T021 (dead-letter `InvalidMessage`) |
| A-F8 | LOW | Async tests without markers | Fixed: T023 |
| B-F1 | MEDIUM | Terraform lacked the deployer role assignments (parity) | Fixed: T024 (`deployer_principal_id`, no principal type) |
| B-F2 | MEDIUM | No upgrade or `--no-prompt` CI note | Fixed: T025 |
| B-F3 | MEDIUM | Polling interval behavior undocumented | Fixed: T025 and round 2 F7 |
| B-F4 | MEDIUM | Delivery guarantee not stated | Fixed: T025 |
| B-F5 | LOW | Disabled-mode wording inconsistent | Fixed: T025 and round 2 F8 |
| B-F6 | LOW (raised by the conductor) | azd outputs `SERVICE_BUS_*_QUEUE_NAME` overwrite the inputs of the same name; disabling then re-enabling deploys empty queue names | Fixed: T024 (inputs renamed `SERVICE_BUS_INPUT_QUEUE`/`SERVICE_BUS_OUTPUT_QUEUE`) |
| B-F7 | LOW | Bicep/Terraform network default action differ | Fixed: T024 (`defaultAction: 'Deny'`); zone redundancy note in the module README |
| B-F8 | LOW | No Terraform ignore rules; positional role keys | Fixed: T024 (`infra/terraform/.gitignore`; keys documented) |
| C-1 | MEDIUM (conductor) | Deployer role hard-coded `principalType: 'User'` (fails for CI service principals) | Fixed in run 2b before round 1 |
| C-2 | LOW (conductor) | Terraform preconditions accepted empty strings | Fixed in run 2b before round 1 |

## Round 2 findings and dispositions

| ID | Severity | Location | Finding | Disposition |
|---|---|---|---|---|
| F1 | MEDIUM | spec.md SC-002 | Disabled deployment still emits `SERVICE_BUS_ENABLED=false` and empty outputs (Bicep outputs cannot be conditional) | Spec clarified in review round R2 (no behavior change) |
| F2 | LOW | plan.md §5 | Matrix still "Planned"; rev. 2 tests missing | Fixed |
| F3 | LOW | plan.md §13 | Stale counts (19 tests, 7 warnings) | Fixed |
| F4 | LOW | plan.md §4.3 | Sample file names from revision 1 | Fixed |
| F5 | LOW | plan.md header and §14 | Status and completion notes empty | Fixed |
| F6 | LOW | tasks.md T020–T024 | `[SCn]` tags clash with success-criteria IDs | Fixed (`[USn]`) |
| F7 | LOW | docs | Fallback polling interval stated only as 300 s (basic mode sets 60 s in App Configuration) | Fixed (run 6) |
| F8 | LOW | infra/README.md | `SERVICE_BUS_ENABLED` described as empty when disabled | Fixed (run 6) |
| F9 | LOW | azure_service_bus_input.py peek path | Mapping exception fails an in-process peek | Fixed (run 6; `test_ac07_peek_skips_message_that_fails_mapping`) |

## Constitution alignment

No violation. Principle II: no customer- or engagement-specific content in the changed files (search over the tree and the branch history returns nothing; generic placeholders only). Principle IV: Entra ID only, no secret outputs, roles scoped to the namespace. Principle VII: unit tests in the existing style; infrastructure validated with the toolchain's static checks.

## Open items carried to review

- Environment validation (prompt, both modes, fail-fast messages, smoke tests, Terraform `plan`) in an isolated subscription.
- `uv.lock` refresh (T001a) when PyPI is reachable.
- Owner confirmation of inferred defaults and of the autonomous decisions (R1, R2).
