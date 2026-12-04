# Spec: Pipeline-level idempotency

| Field | Value |
|---|---|
| Work item | SPEC-20261202-mariofonteles-pipeline-idempotency |
| Type | Feature (pipeline engine, worker, infrastructure) |
| Status | Superseded (2026-12-04) by built-in idempotent intake on the public fork's `feature/service-bus-connector` (DEC-20261204-mariofonteles-feature-prs): inputs return a key (`InputExecutor.idempotency_key`; Service Bus: message ID or `idempotency_key_fields`), and the source worker claims it in `content_idempotency` before it queues the task. Kept for its problem statement; porting the design to this repository's `main` is OI-20261202-mariofonteles-pipeline-idempotency |
| Branch | `feature/pipeline-idempotency` from the upstream base `df1d90a` (after SPEC-20261202-mariofonteles-worker-task-reliability); merged into `main` |
| Owner | mariofonteles |

## 1. Problem

Event-driven pipelines must often process each business event once: the same event can arrive again as a new message (a playbook runs again, an incident is updated, a producer retries after the duplicate detection window), and a repeated run repeats its side effects. Service Bus duplicate detection only compares message IDs within a window.

In this repository the answer is `cosmos_db_dedup`: a `claim` step after the input, a `complete` step after the side effect with a condition on its result, a lease tuned below the worker's visibility timeout, and a Cosmos DB container that the pipeline author provisions and grants. That is engine behavior expressed as steps each pipeline must place correctly, so it was not offered upstream. Integration frameworks treat it as a declared setting (Apache Camel idempotent consumer, Spring Integration idempotent receiver): the author gives the key; the framework owns the store and the lifecycle.

## 2. Acceptance criteria

| ID | Given | When | Then |
|---|---|---|---|
| AC-01 | A pipeline with `idempotency: {key_fields: [...], on_duplicate: drop}` | Two items with the same key are processed, at the same time or one after the other | The steps after the input step run once for that key; the duplicate is dropped (or marked with `on_duplicate: mark`) before the first of them |
| AC-02 | A run that completes | It ends | The key is recorded as completed (optionally expiring after `ttl_seconds`) |
| AC-03 | A run that fails | It ends | The key is released, so the same event can be processed again |
| AC-04 | A run that stops without ending (worker crash) | The claim's lease passes | The key can be claimed again; the lease is consistent with the worker's visibility handling (SPEC-20261202-mariofonteles-worker-task-reliability) |
| AC-05 | A deployment | It is provisioned (Bicep and Terraform) | The key store (a container in the existing Cosmos DB account) exists and the ContentFlow identity can use it; nothing else needs configuring |
| AC-06 | A pipeline without `idempotency` | It runs | Behavior is unchanged |
| AC-07 | The designer and the API | A pipeline with the setting is saved and loaded | The setting round-trips and is shown in the pipeline settings |

## 3. Out of scope

- Idempotency of individual side-effect steps inside a run (the `cosmos_db_dedup` step stays in this repository until this work item replaces its uses).
- Deduplication of input messages by message ID (Service Bus duplicate detection).

## 4. Open questions

- Where the claim runs: in the worker before the pipeline starts (one key per task) or in the engine per item (batches with several items)?
- Key of a batch with several items: claim each item and drop only the duplicates?
- Release on failure versus keep the claim until the lease expires (a failed run that already sent a message): configurable?
