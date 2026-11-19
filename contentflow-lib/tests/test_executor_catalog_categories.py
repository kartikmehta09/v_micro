"""Guard for executor categories in ``executor_catalog.yaml``.

The web designer treats every executor whose catalog category is ``control_flow``
as a for-each container: it gets the loop node type, the "Loop Settings" dialog
with an inline step list, and it is left out of the step palettes of other loops
(see ``contentflow-web/src/components/PipelineBuilder.tsx``,
``components/pipeline/ExecutorConfigDialog.tsx``, ``lib/pipelineYamlConverter.ts``
and ``components/pipeline/StepListEditor.tsx``). A plain step catalogued as
``control_flow`` is therefore shown as a loop and cannot be used as a step inside
one. Only executors that really iterate over items with an inline chain of steps
may use the category.
"""

from pathlib import Path

import yaml

CATALOG_PATH = Path(__file__).resolve().parents[1] / "executor_catalog.yaml"

# Executors that are genuine loop containers (they run an inline ``steps`` chain
# for each item). Add an executor here only when it is rendered as a loop by the
# designer on purpose; every other executor must use another category.
LOOP_EXECUTOR_IDS = {"for_each_content"}

CONTROL_FLOW_CATEGORY = "control_flow"


def _load_executors() -> list[dict]:
    with CATALOG_PATH.open(encoding="utf-8") as catalog_file:
        catalog = yaml.safe_load(catalog_file)
    return catalog["executor_catalog"]


def test_catalog_has_executors_with_ids_and_categories():
    executors = _load_executors()

    assert executors, "the catalog must list executors"
    for executor in executors:
        assert executor.get("id"), f"catalog entry without an id: {executor.get('name')}"
        assert executor.get("category"), f"{executor.get('id')} has no category"


def test_only_loop_executors_use_control_flow_category():
    executors = _load_executors()

    offenders = sorted(
        executor["id"]
        for executor in executors
        if executor.get("category") == CONTROL_FLOW_CATEGORY
        and executor["id"] not in LOOP_EXECUTOR_IDS
    )

    assert not offenders, (
        "These executors are catalogued as 'control_flow', so the designer shows them "
        f"as for-each loops: {offenders}. Use another category (for example 'utility') "
        "unless the executor is a loop container listed in LOOP_EXECUTOR_IDS."
    )


def test_loop_executors_use_control_flow_category():
    # The designer finds loop containers by this category (or by the for_each_content id).
    by_id = {executor["id"]: executor for executor in _load_executors()}

    for executor_id in LOOP_EXECUTOR_IDS:
        assert executor_id in by_id, f"loop executor {executor_id} is missing from the catalog"
        assert by_id[executor_id]["category"] == CONTROL_FLOW_CATEGORY


def test_cosmos_db_dedup_is_a_utility_step():
    by_id = {executor["id"]: executor for executor in _load_executors()}

    # Lower case: the designer's icon and colour tables are keyed on "utility".
    assert by_id["cosmos_db_dedup"]["category"] == "utility"
    # The API copies a catalog entry into Cosmos DB only when its version changes, so existing
    # deployments keep the old "control_flow" category (shown as a loop) unless the version moves on.
    assert by_id["cosmos_db_dedup"]["version"] != "1.0"
