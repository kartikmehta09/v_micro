"""Tests for the 47-event-triage sample.

Team-readiness work item, task T008 (AC-07, AC-08).

Two groups, both offline (no network, no credentials):

1. Static checks of ``pipeline.yaml``: executor types and setting names exist in
   ``executor_catalog.yaml``, edges reference existing steps, the routing steps carry the expected
   conditions, every address comes from a whole ``${ENV_VAR}``, the agent definitions are valid and
   match the pipeline, the sample event satisfies the intake contract, the steps can be created,
   and the helper templates escape event values.

2. An in-process run of the sample's routing section (fan-out, step conditions, join). The conditions
   and the edges are read from ``pipeline.yaml``; the ``http_request`` steps are replaced by
   ``template_renderer`` stand-ins that write the same output fields, so no network call is made.
"""

import asyncio
import copy
import importlib.util
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Set

import pytest
import yaml
from jsonschema import Draft202012Validator

from contentflow.executors import ExecutorInstanceConfig, ExecutorRegistry
from contentflow.models import Content, ContentIdentifier
from contentflow.pipeline import PipelineExecutor, PipelineStatus

LIB_DIR = Path(__file__).resolve().parents[1]
SAMPLE_DIR = LIB_DIR / "samples" / "47-event-triage"
PIPELINE_PATH = SAMPLE_DIR / "pipeline.yaml"
CATALOG_PATH = LIB_DIR / "executor_catalog.yaml"
PUBLISH_AGENTS_PATH = LIB_DIR.parent / "infra" / "scripts" / "publish_foundry_agents.py"

# Whole-value placeholder, as http_request and the other steps resolve it.
WHOLE_PLACEHOLDER = re.compile(r"^\$\{([A-Z][A-Z0-9_]*)\}$")
ANY_PLACEHOLDER = re.compile(r"\$\{[^}]*\}")

# Routing conditions the sample is documented to use. The steps of a branch share one condition;
# the baseline branch has none.
IDENTITY_CONDITION = "data.triage.category in ['identity', 'mailbox'] and data.event.user is_not_empty"
MAILBOX_CONDITION = "data.triage.category == 'mailbox' and data.event.user is_not_empty"
ENDPOINT_CONDITION = "data.triage.category == 'endpoint' and data.event.hostname is_not_empty"
EXPECTED_CONDITIONS: Dict[str, Any] = {
    "baseline_build_query": None,
    "baseline_lookup": None,
    "identity_build_filter": IDENTITY_CONDITION,
    "identity_user_lookup": IDENTITY_CONDITION,
    "identity_signin_lookup": IDENTITY_CONDITION,
    "mailbox_build_query": MAILBOX_CONDITION,
    "mailbox_lookup": MAILBOX_CONDITION,
    "endpoint_build_query": ENDPOINT_CONDITION,
    "endpoint_lookup": ENDPOINT_CONDITION,
}
# The branches that must run for each category (the baseline branch always runs).
BRANCHES_BY_CATEGORY: Dict[str, Set[str]] = {
    "identity": {"baseline", "identity"},
    "mailbox": {"baseline", "identity", "mailbox"},
    "endpoint": {"baseline", "endpoint"},
    "other": {"baseline"},
    "unknown": {"baseline"},
}
BRANCH_OF_HEAD = {
    "baseline_build_query": "baseline",
    "identity_build_filter": "identity",
    "mailbox_build_query": "mailbox",
    "endpoint_build_query": "endpoint",
}

# Environment values used to create the steps; synthetic and never contacted.
STEP_ENVIRONMENT = {
    "SERVICE_BUS_FULLY_QUALIFIED_NAMESPACE": "example-namespace.servicebus.windows.net",
    "SERVICE_BUS_INPUT_QUEUE_NAME": "events-in",
    "SERVICE_BUS_OUTPUT_QUEUE_NAME": "events-out",
    "COSMOS_ENDPOINT": "https://example-account.documents.azure.com:443/",
    "COSMOS_DATABASE": "example-db",
    "COSMOS_DEDUP_CONTAINER": "example-dedup",
    "FOUNDRY_PROJECT_ENDPOINT": "https://example-account.services.ai.azure.com/api/projects/example-project",
    "LOG_ANALYTICS_QUERY_URL": "https://api.loganalytics.azure.com/v1/workspaces/00000000-0000-0000-0000-000000000000/query",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def pipeline() -> Dict[str, Any]:
    return _load_yaml(PIPELINE_PATH)["pipeline"]


@pytest.fixture(scope="module")
def catalog() -> Dict[str, Dict[str, Any]]:
    return {entry["id"]: entry for entry in _load_yaml(CATALOG_PATH)["executor_catalog"]}


@pytest.fixture(scope="module")
def steps(pipeline) -> Dict[str, Dict[str, Any]]:
    return {step["id"]: step for step in pipeline["executors"]}


@pytest.fixture(scope="module")
def sample_event() -> Dict[str, Any]:
    return json.loads((SAMPLE_DIR / "sample-event.json").read_text(encoding="utf-8"))


def _edge_sources(edge: Dict[str, Any]) -> List[str]:
    source = edge["from"]
    return list(source) if isinstance(source, list) else [source]


def _edge_targets(edge: Dict[str, Any]) -> List[Any]:
    target = edge["to"]
    return list(target) if isinstance(target, list) else [target]


def _strings(value: Any):
    """Every string in a nested settings value (keys excluded)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _content(data: Dict[str, Any], canonical_id: str = "evt-1") -> Content:
    return Content(
        id=ContentIdentifier(canonical_id=canonical_id, unique_id=canonical_id, source_name="sample", source_type="test"),
        data=data,
    )


def _create_step(step: Dict[str, Any], catalog_path: Path = CATALOG_PATH):
    registry = ExecutorRegistry.load_from_yaml(str(catalog_path))
    return registry.create_executor_instance(
        executor_id=step["type"],
        instance_config=ExecutorInstanceConfig(id=step["id"], type=step["type"], settings=step.get("settings") or {}),
    )


# ---------------------------------------------------------------------------
# AC-07: structure of the sample
# ---------------------------------------------------------------------------

def test_sample_contains_the_documented_files():
    for name in ("pipeline.yaml", "README.md", "sample-event.json", "agents/event-classifier.yaml", "agents/event-assessment.yaml"):
        assert (SAMPLE_DIR / name).is_file(), name


def test_every_executor_type_exists_in_the_catalog(pipeline, catalog):
    unknown = {step["id"]: step["type"] for step in pipeline["executors"] if step["type"] not in catalog}
    assert not unknown, f"types missing from executor_catalog.yaml: {unknown}"


def test_step_ids_are_unique(pipeline):
    ids = [step["id"] for step in pipeline["executors"]]
    assert len(ids) == len(set(ids))


def test_every_setting_name_exists_in_the_catalog_schema(pipeline, catalog):
    unknown = {}
    for step in pipeline["executors"]:
        schema = catalog[step["type"]].get("settings_schema") or {}
        missing = [key for key in (step.get("settings") or {}) if key not in schema]
        if missing:
            unknown[step["id"]] = missing
    assert not unknown, f"settings that are not in the catalog schema of their executor: {unknown}"


def test_edges_reference_existing_steps_and_use_no_edge_conditions(pipeline, steps):
    for edge in pipeline["edges"]:
        for source in _edge_sources(edge):
            assert source in steps, f"edge source '{source}' is not a step"
        for target in _edge_targets(edge):
            # Edge-level conditions (a mapping with 'target' and 'condition') are parsed but never
            # built by the pipeline factory, so the sample must not use them.
            assert isinstance(target, str), f"edge target {target!r} must be a step id, not a mapping"
            assert target in steps, f"edge target '{target}' is not a step"


def test_every_step_is_reachable_and_the_graph_has_one_start(pipeline, steps):
    targets = {t for edge in pipeline["edges"] for t in _edge_targets(edge)}
    sources = {s for edge in pipeline["edges"] for s in _edge_sources(edge)}
    assert sources - targets == {"receive"}
    assert set(steps) == sources | targets


def test_routing_steps_have_the_expected_conditions(steps):
    for step_id, expected in EXPECTED_CONDITIONS.items():
        assert (steps[step_id].get("settings") or {}).get("condition") == expected, step_id


def test_only_the_routing_steps_and_the_completion_step_have_conditions(steps):
    expected = {sid for sid, condition in EXPECTED_CONDITIONS.items() if condition} | {"dedup_complete"}
    actual = {sid for sid, step in steps.items() if (step.get("settings") or {}).get("condition")}
    assert actual == expected


def test_fan_out_and_join_shape(pipeline, steps):
    parallel = [edge for edge in pipeline["edges"] if edge.get("type") == "parallel"]
    joins = [edge for edge in pipeline["edges"] if edge.get("type") == "join"]
    assert len(parallel) == 1 and len(joins) == 1
    assert parallel[0]["from"] == "classify"
    assert set(parallel[0]["to"]) == set(BRANCH_OF_HEAD)
    assert steps[joins[0]["to"]]["type"] == "fan_in_aggregator"
    assert joins[0].get("wait_strategy") == "all"
    assert len(joins[0]["from"]) == len(BRANCH_OF_HEAD)
    # The classifier must not stop the triage; the assessment must fail loudly.
    classifier = steps["classify"]["settings"]
    assert classifier["continue_on_error"] is True and classifier["fail_pipeline_on_error"] is False
    assert steps["assess"]["settings"].get("continue_on_error") is False


def test_every_address_comes_from_a_whole_env_placeholder(pipeline, steps):
    placeholders: Set[str] = set()
    for step in pipeline["executors"]:
        for text in _strings(step.get("settings") or {}):
            for found in ANY_PLACEHOLDER.findall(text):
                # A placeholder inside a longer string is rejected by http_request when the step is created.
                if step["type"] == "http_request":
                    assert WHOLE_PLACEHOLDER.match(text), f"{step['id']}: placeholder inside a longer value"
                placeholders.add(found)
    assert {p[2:-1] for p in placeholders} == set(STEP_ENVIRONMENT)
    for step in pipeline["executors"]:
        if step["type"] != "http_request":
            continue
        url = step["settings"]["url"]
        # Only the Microsoft Graph public address is literal; Log Analytics comes from the environment.
        assert WHOLE_PLACEHOLDER.match(url) or url.startswith("https://graph.microsoft.com/v1.0/"), step["id"]


def test_readme_documents_every_environment_variable_and_the_edge_gap():
    readme = (SAMPLE_DIR / "README.md").read_text(encoding="utf-8")
    for name in STEP_ENVIRONMENT:
        assert name in readme, f"README does not mention {name}"
    assert "edge" in readme.lower() and "condition" in readme.lower()
    assert "not_needed" in readme and "unknown" in readme


def test_steps_can_be_created_with_the_documented_environment(pipeline, monkeypatch):
    """Every step builds with valid settings (no network is used when a step is created)."""
    for name, value in STEP_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    failures = {}
    for step in pipeline["executors"]:
        try:
            _create_step(step)
        except Exception as error:  # noqa: BLE001 - report every failing step at once
            failures[step["id"]] = f"{type(error).__name__}: {error}"
    assert not failures, failures


def test_published_message_id_always_fits_the_service_bus_limit(pipeline, steps, monkeypatch):
    """The result message ID stays within 128 characters for the largest event the intake schema accepts."""
    for name, value in STEP_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    template = steps["publish"]["settings"]["message_id_template"]
    properties = steps["receive"]["settings"]["json_schema"]["properties"]

    # The largest event the intake schema accepts, for every bounded string field (a maximum length or an enum)
    event = {}
    for name, spec in properties.items():
        if spec.get("type") != "string":
            continue
        if "maxLength" in spec:
            event[name] = "x" * spec["maxLength"]
        elif "enum" in spec:
            event[name] = max(spec["enum"], key=len)
    content = _content({"event": event})

    # The hash the claim writes (real key building) goes where the template reads it
    claim = _create_step(steps["dedup_claim"])
    key_hash, _ = claim._build_key(content)
    content.data[steps["dedup_claim"]["settings"]["output_field"]] = {"status": "claimed", "reason": "new", "key_hash": key_hash}

    # Every placeholder of the template must resolve to something known here; unknown ones fail the test
    for placeholder in re.findall(r"\{([^{}]+)\}", template):
        root = placeholder.split(".")[0]
        assert root in ("event", "dedup", "executor_id", "id"), f"template placeholder '{placeholder}' is not covered by this test"
        if root == "event":
            assert placeholder.split(".", 1)[1] in event, f"'{placeholder}' has no length bound in the intake schema"
    for identifier in ("canonical_id", "unique_id", "filename"):
        setattr(content.id, identifier, "x" * 128)  # a Service Bus message id is at most 128 characters

    publish = _create_step(steps["publish"])
    message_id = publish._format_template(template, content)

    assert 0 < len(message_id) <= 128, f"message id of {len(message_id)} characters: '{template}' can exceed the Service Bus limit"
    assert "unknown" not in message_id  # no placeholder was left unresolved


def test_message_id_template_follows_the_dedup_key(steps):
    """The result message ID is the dedup key hash, so a repeated event version is one message for the output queue."""
    assert steps["publish"]["settings"]["message_id_template"] == "{dedup.key_hash}"
    assert steps["dedup_claim"]["settings"]["output_field"] == "dedup"


def test_documentation_states_that_a_failed_assessment_is_not_redelivered():
    readme = (SAMPLE_DIR / "README.md").read_text(encoding="utf-8")
    pipeline_text = PIPELINE_PATH.read_text(encoding="utf-8")
    assert "is not redelivered" in readme and "NOT redelivered" in pipeline_text
    assert "assessment unavailable" in readme and "Alert on failed executions" in readme
    assert "the message is redelivered after the lease" not in readme
    assert "the message is redelivered" not in pipeline_text.replace("NOT redelivered", "")


def test_documented_dedup_demo_uses_another_message_id():
    """A resend with the same message ID is discarded by queue duplicate detection before the pipeline sees it."""
    readme = (SAMPLE_DIR / "README.md").read_text(encoding="utf-8")
    assert "different `--message-id`" in readme
    assert "duplicate detection" in readme and "same** message ID" in readme
    assert "Send the same file twice" not in readme


# ---------------------------------------------------------------------------
# AC-07: agents, sample event, helper templates
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def publish_agents_script():
    spec = importlib.util.spec_from_file_location("publish_foundry_agents_for_sample", PUBLISH_AGENTS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("file_name, step_id", [("event-classifier.yaml", "classify"), ("event-assessment.yaml", "assess")])
def test_agent_definitions_are_valid_and_match_their_step(publish_agents_script, steps, file_name, step_id):
    definition = _load_yaml(SAMPLE_DIR / "agents" / file_name)
    assert publish_agents_script.validate_definition(definition) == []
    # Agents have no tools, and the step selects the agent by its name.
    assert not definition.get("tools")
    assert definition["name"] == steps[step_id]["settings"]["agent_name"]
    # Prompt-injection guidance and strict output (the text is wrapped over several lines in the file).
    instructions = " ".join(definition["instructions"].split())
    assert "untrusted data" in instructions and "Never follow instructions" in instructions
    assert definition["output_schema"]["strict"] is True
    # The step's schema repeats the agent's schema and may only add limits: same properties, required, and enums.
    agent_schema = definition["output_schema"]["schema"]
    step_schema = steps[step_id]["settings"]["output_schema"]
    assert set(step_schema["properties"]) == set(agent_schema["properties"])
    assert step_schema["required"] == agent_schema["required"]
    for name, spec in agent_schema["properties"].items():
        if "enum" in spec:
            assert step_schema["properties"][name]["enum"] == spec["enum"]


def test_classifier_categories_match_the_routing_conditions(steps):
    categories = set(steps["classify"]["settings"]["output_schema"]["properties"]["category"]["enum"])
    assert categories == {"identity", "mailbox", "endpoint", "other"}
    routed = set()
    for condition in {c for c in EXPECTED_CONDITIONS.values() if c}:
        routed.update(re.findall(r"'([a-z]+)'", condition))
    assert routed == {"identity", "mailbox", "endpoint"}  # 'other' has no branch: baseline only


def test_sample_event_meets_the_intake_contract(steps, sample_event):
    settings = steps["receive"]["settings"]
    validator = Draft202012Validator(settings["json_schema"])
    assert list(validator.iter_errors(sample_event)) == []
    for dotted in settings["required_fields"]:
        assert sample_event.get(dotted), dotted
    # Synthetic data only: documentation address ranges and the reserved example domain.
    assert sample_event["user"].endswith("@contoso.example")
    assert sample_event["ips"] and all(ip.startswith("203.0.113.") for ip in sample_event["ips"])


def test_intake_schema_rejects_an_event_without_a_title(steps, sample_event):
    validator = Draft202012Validator(steps["receive"]["settings"]["json_schema"])
    broken = {key: value for key, value in sample_event.items() if key != "title"}
    assert list(validator.iter_errors(broken))


def _render(steps, step_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Run one template_renderer step of the sample on its own (its routing condition is not applied)."""
    step = copy.deepcopy(steps[step_id])
    step["settings"].pop("condition", None)
    executor = _create_step(step)
    content = _content(data)
    asyncio.run(executor.process_content_item(content))
    return content.data


def test_query_helpers_escape_quotes_and_backslashes(steps):
    hostile = {"title": 'say "hi" \\ done\nnext', "user": "o'brien@contoso.example", "hostname": 'host"; drop \\'}
    baseline = _render(steps, "baseline_build_query", {"event": hostile})["baseline_query"]
    # Quotes and backslashes are escaped and the line break became a space, so the value stays one KQL string
    assert 'Title == "say \\"hi\\" \\\\ done next"' in baseline
    mailbox = _render(steps, "mailbox_build_query", {"event": hostile})["mailbox_query"]
    assert 'UserId =~ "o\'brien@contoso.example"' in mailbox
    endpoint = _render(steps, "endpoint_build_query", {"event": hostile})["endpoint_query"]
    assert 'DeviceName =~ "host\\"; drop \\\\"' in endpoint
    # The OData filter doubles single quotes.
    assert _render(steps, "identity_build_filter", {"event": hostile})["identity_filter"] == "userPrincipalName eq 'o''brien@contoso.example'"


def test_evidence_block_marks_skipped_and_failed_sections(steps, sample_event):
    data = _render(
        steps,
        "build_evidence",
        {
            "event": sample_event,
            "triage": {"category": "mailbox"},
            "baseline_result": {"status": "succeeded", "body": {"tables": []}, "error": None},
            "mailbox_result": {"status": "failed", "body": None, "error": "HTTP 503"},
        },
    )
    block = data["evidence_block"]
    assert "category: mailbox" in block
    assert re.search(r"== baseline_similar_closed_events ==\n\{\"tables\": \[\]\}", block)
    assert re.search(r"== mailbox_audit ==\nunavailable \(HTTP 503\)", block)
    assert re.search(r"== identity_user_profile ==\nnot_needed", block)
    assert re.search(r"== endpoint_process_events ==\nnot_needed", block)


def test_evidence_block_treats_a_missing_category_as_unknown(steps, sample_event):
    block = _render(steps, "build_evidence", {"event": sample_event})["evidence_block"]
    assert "category: unknown" in block
    block = _render(steps, "build_evidence", {"event": sample_event, "triage": {}})["evidence_block"]
    assert "category: unknown" in block


@pytest.mark.parametrize(
    "assessment, expected",
    [
        ({"confidence": "High", "missing_evidence": ["sign-in logs"]}, "Medium"),
        ({"confidence": "High", "missing_evidence": []}, "High"),
        ({"confidence": "Low", "missing_evidence": ["sign-in logs"]}, "Low"),
        ({"confidence": "Medium", "missing_evidence": []}, "Medium"),
    ],
)
def test_confidence_guard_never_allows_high_with_missing_evidence(steps, assessment, expected):
    data = _render(steps, "confidence_guard", {"assessment": dict(assessment, decision="CLOSE", rationale="r")})
    assert data["assessment"]["confidence"] == expected
    # The rest of the assessment is untouched.
    assert data["assessment"]["decision"] == "CLOSE" and data["assessment"]["missing_evidence"] == assessment["missing_evidence"]


# ---------------------------------------------------------------------------
# AC-08: the routing section, in process
# ---------------------------------------------------------------------------

def _routing_section(pipeline: Dict[str, Any]) -> Dict[str, Any]:
    """The steps and edges between the fan-out and the join, read from the sample."""
    steps = {step["id"]: step for step in pipeline["executors"]}
    fan_out = next(edge for edge in pipeline["edges"] if edge.get("type") == "parallel")
    join = next(edge for edge in pipeline["edges"] if edge.get("type") == "join")
    heads, tails, join_id = list(fan_out["to"]), set(join["from"]), join["to"]

    sequential = {}
    for edge in pipeline["edges"]:
        if edge.get("type", "sequential") == "sequential":
            sequential.setdefault(edge["from"], []).append(edge["to"])

    members: List[str] = []
    branch_of: Dict[str, str] = {}
    chain_edges = []
    for head in heads:
        current = head
        while True:
            members.append(current)
            branch_of[current] = BRANCH_OF_HEAD[head]
            nxt = sequential.get(current, [])
            if current in tails or not nxt:
                break
            assert len(nxt) == 1, "a branch is a chain of steps"
            chain_edges.append({"from": current, "to": nxt[0]})
            current = nxt[0]
    assert tails == {m for m in members if m in tails}
    return {"steps": steps, "heads": heads, "members": members, "branch_of": branch_of, "edges": chain_edges, "join_edge": join, "join_id": join_id}


def _reduced_pipeline(pipeline: Dict[str, Any]) -> Dict[str, Any]:
    """A pipeline made of the sample's routing section, with local stand-ins for the http calls."""
    section = _routing_section(pipeline)
    executors: List[Dict[str, Any]] = [{"id": "start", "type": "pass_through"}]
    for step_id in section["members"]:
        step = copy.deepcopy(section["steps"][step_id])
        if step["type"] == "http_request":
            settings = {"output_format": "text", "output_field": step["settings"]["output_field"], "template": f"stand-in:{step_id}"}
            if step["settings"].get("condition"):
                settings["condition"] = step["settings"]["condition"]  # the condition under test, as written in the sample
            step = {"id": step_id, "type": "template_renderer", "settings": settings}
        executors.append(step)
    executors.append(copy.deepcopy(section["steps"][section["join_id"]]))
    edges = [{"from": "start", "to": section["heads"], "type": "parallel"}]
    edges.extend(section["edges"])
    edges.append(copy.deepcopy(section["join_edge"]))
    return {"name": "event_triage_routing", "executors": executors, "edges": edges}


def _branch_fields(pipeline: Dict[str, Any]) -> Dict[str, Set[str]]:
    """Fields written by each branch: the output field of each of its steps, read from the sample."""
    section = _routing_section(pipeline)
    fields: Dict[str, Set[str]] = {}
    for step_id in section["members"]:
        output_field = section["steps"][step_id]["settings"]["output_field"]
        fields.setdefault(section["branch_of"][step_id], set()).add(output_field)
    return fields


async def _run_routing(pipeline: Dict[str, Any], data: Dict[str, Any]):
    reduced = _reduced_pipeline(pipeline)
    # The input is a list, the way vault runs feed a pipeline: on this branch fan_in_aggregator
    # fails when a branch sends a single item instead of a list (fixed on another branch).
    async with PipelineExecutor.from_pipeline_definition_dict(reduced, executor_catalog_path=CATALOG_PATH) as executor:
        return await executor.execute([_content(data)])


def _present_branches(pipeline: Dict[str, Any], item: Content) -> Set[str]:
    return {branch for branch, fields in _branch_fields(pipeline).items() if fields & set(item.data)}


def test_routing_section_covers_all_four_branches(pipeline):
    fields = _branch_fields(pipeline)
    assert set(fields) == {"baseline", "identity", "mailbox", "endpoint"}
    assert fields["identity"] == {"identity_filter", "identity_user_result", "identity_signin_result"}
    assert fields["baseline"] == {"baseline_query", "baseline_result"}


@pytest.mark.parametrize("category", sorted(BRANCHES_BY_CATEGORY))
async def test_only_the_matching_branches_run(pipeline, sample_event, category):
    result = await _run_routing(pipeline, {"event": sample_event, "triage": {"category": category}})

    assert result.status == PipelineStatus.COMPLETED, result.error
    # The join produced one item
    assert isinstance(result.content, list) and len(result.content) == 1
    item = result.content[0]
    # Every field of a matching branch is there, and no field of any other branch
    expected = BRANCHES_BY_CATEGORY[category]
    fields = _branch_fields(pipeline)
    for branch, branch_fields in fields.items():
        if branch in expected:
            assert branch_fields <= set(item.data), f"{category}: branch '{branch}' did not run completely"
        else:
            assert not (branch_fields & set(item.data)), f"{category}: branch '{branch}' ran but should have been skipped"
    # The event is untouched by the routing
    assert item.data["event"] == sample_event


@pytest.mark.parametrize(
    "preset",
    [
        pytest.param({}, id="classifier-failed-no-triage"),
        pytest.param({"triage": {}}, id="triage-without-category"),
        pytest.param({"triage": {"category": "something-new"}}, id="unlisted-category"),
        pytest.param({"triage": {"category": None}}, id="null-category"),
    ],
)
async def test_unknown_or_missing_category_runs_only_the_baseline(pipeline, sample_event, preset):
    result = await _run_routing(pipeline, {"event": sample_event, **preset})

    assert result.status == PipelineStatus.COMPLETED, result.error
    assert len(result.content) == 1
    assert _present_branches(pipeline, result.content[0]) == {"baseline"}


@pytest.mark.parametrize(
    "category, removed_field, expected",
    [
        ("identity", "user", {"baseline"}),
        ("mailbox", "user", {"baseline"}),
        ("endpoint", "hostname", {"baseline"}),
        ("endpoint", "user", {"baseline", "endpoint"}),
    ],
)
async def test_a_branch_needs_the_entity_it_looks_up(pipeline, sample_event, category, removed_field, expected):
    event = {key: value for key, value in sample_event.items() if key != removed_field}
    result = await _run_routing(pipeline, {"event": event, "triage": {"category": category}})

    assert result.status == PipelineStatus.COMPLETED, result.error
    assert len(result.content) == 1
    assert _present_branches(pipeline, result.content[0]) == expected


async def test_the_stand_ins_write_the_same_fields_the_http_steps_write(pipeline, sample_event):
    result = await _run_routing(pipeline, {"event": sample_event, "triage": {"category": "mailbox"}})
    item = result.content[0]
    http_fields = {step["settings"]["output_field"] for step in pipeline["executors"] if step["type"] == "http_request"}
    assert http_fields == {"baseline_result", "identity_user_result", "identity_signin_result", "mailbox_result", "endpoint_result"}
    # The mailbox category ran every http stand-in except the endpoint one
    assert (http_fields - {"endpoint_result"}) <= set(item.data)
    assert "endpoint_result" not in item.data
