from json import dumps

import pytest
from aws_cdk import App
from aws_cdk import aws_lambda as functions
from aws_cdk.assertions import Template

from infra.rehearsal_workers import RehearsalWorkers
from infra.runtime_asset import SOURCE_ASSET
from infra.settings import Targets
from invoicing.adapters.recovery.stage2_package import read_package
from invoicing.adapters.recovery.stage2_topology import Stage2Topology
from invoicing.application.restore.switch_plan import SwitchPlan
from tests.unit.infrastructure.test_rehearsal_workers import (
    DESTINATION,
    PREFIX,
    SOURCE,
    _live_functions,
    _target,
)
from tests.unit.infrastructure.test_rehearsal_workers import (
    rehearsal_plan as rehearsal_plan,
)
from tests.unit.infrastructure.test_rehearsal_workers import (
    targets as targets,
)

pytestmark = pytest.mark.arch("§7.4")


def test_contained_copy_changes_only_the_stream_contract(targets: Targets) -> None:
    target = _target(targets, DESTINATION)
    binding = target.switch_binding(targets)
    code = functions.Code.from_asset(str(SOURCE_ASSET))
    passive = RehearsalWorkers(App(), targets, target, functions.Code.from_asset(str(SOURCE_ASSET)))
    contained = RehearsalWorkers(App(), targets, target, code, binding=binding)
    original = Template.from_stack(passive).to_json()
    expected = original["Resources"]["RehearsalStream"]["Properties"]
    expected.update(Enabled=True, FunctionResponseTypes=["ReportBatchItemFailures"])
    template = Template.from_stack(contained).to_json()
    assert original == template
    assert read_package(dumps(template).encode(), PREFIX, binding=binding).binding == binding
    with pytest.raises(ValueError, match="binding"):
        RehearsalWorkers(App(), targets, _target(targets, SOURCE), code, binding=binding)


@pytest.mark.parametrize("change", ["position", "concurrency", "provider"])
def test_contained_template_rejects_drift(targets: Targets, change: str) -> None:
    target = _target(targets, DESTINATION)
    binding = target.switch_binding(targets)
    code = functions.Code.from_asset(str(SOURCE_ASSET))
    contained = RehearsalWorkers(App(), targets, target, code, binding=binding)
    template = Template.from_stack(contained).to_json()
    resources = template["Resources"]
    mapping = resources["RehearsalStream"]["Properties"]
    publisher = resources[mapping["FunctionName"]["Ref"]]["Properties"]
    match change:
        case "position":
            mapping["StartingPosition"] = "LATEST"
        case "concurrency":
            publisher["ReservedConcurrentExecutions"] = 1
        case "provider":
            publisher["Environment"]["Variables"]["SRI_SIMULATOR_URL"] = "unexpected"
    with pytest.raises(ValueError, match="rehearsal"):
        read_package(dumps(template).encode(), PREFIX, binding=binding)


@pytest.mark.parametrize("change", ["position", "concurrency", "missing", "provider"])
def test_live_containment_rejects_drift(rehearsal_plan: SwitchPlan, change: str) -> None:
    plan = rehearsal_plan
    binding = plan.package.binding
    assert binding
    names = tuple(PREFIX + name for name in binding.workers | plan.package.stateless)
    variables = dict(binding.settings)
    client = _live_functions(names, binding.stream, variables, binding.staging)
    topology = Stage2Topology(client, lambda: names, PREFIX)
    topology.verify(plan.package, binding.source, plan.expected, plan.generation_key)
    match change:
        case "position":
            pages = client.get_paginator("list_event_source_mappings").paginate.return_value
            pages[0]["EventSourceMappings"][0]["StartingPosition"] = "LATEST"
        case "concurrency":
            client.get_function_concurrency.return_value = {"ReservedConcurrentExecutions": 1}
        case "missing":
            client.get_function_concurrency.return_value = {}
        case "provider":
            variables["EMAIL_SIMULATOR_ARN"] = "unexpected"
    with pytest.raises(ValueError, match="rehearsal|stream mapping"):
        topology.verify(plan.package, binding.source, plan.expected, plan.generation_key)
