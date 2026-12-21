from dataclasses import replace
from json import dumps
from typing import Literal
from unittest.mock import Mock
from uuid import UUID

import pytest
from aws_cdk import App
from aws_cdk import aws_lambda as lambda_
from aws_cdk.assertions import Template

from infra.rehearsal_routes import RehearsalRoutes
from infra.rehearsal_workers import RehearsalWorkers
from infra.runtime_asset import SOURCE_ASSET
from infra.settings import Targets
from infra.simulator_names import SimulatorNames
from invoicing.adapters.recovery.stage2_package import read_package
from invoicing.adapters.recovery.stage2_topology import Stage2Topology
from invoicing.application.restore.rehearsal_binding import WORKER_GENERATION
from invoicing.application.restore.switch_inventory import SwitchInventory
from invoicing.application.restore.switch_package import PUBLISHER
from invoicing.composition.runtime import _state_target
from invoicing.ports.services.ingress_mode import IngressMode
from tests.unit.infrastructure.test_rehearsal_workers import (
    DESTINATION,
    PREFIX,
    SOURCE,
    _live_functions,
    _target,
)
from tests.unit.infrastructure.test_rehearsal_workers import targets as targets

pytestmark = pytest.mark.arch("§1.1 §7.4")


def _inventory(targets: Targets, run: UUID, change: str = "") -> RehearsalRoutes:
    functions, queues = Mock(), Mock()
    region = targets.write_region
    functions.meta.region_name = queues.meta.region_name = region
    account = targets.dev_account
    names = SimulatorNames(SOURCE, run)

    def configuration(FunctionName: str) -> dict[str, object]:
        channel: Literal["sri", "email"] = "sri" if FunctionName.endswith("-sri") else "email"
        name = names.function(channel)
        variables = {"SIMULATOR_TABLE": names.stack}
        if channel == "sri":
            variables["SIMULATOR_RECEIPT_BUCKET"] = names.receipts
        if change == "table":
            variables["SIMULATOR_TABLE"] = "foreign"
        return {
            "FunctionArn": FunctionName,
            "FunctionName": name,
            "Version": "$LATEST",
            "State": "Active",
            "LastUpdateStatus": "Successful",
            "Role": f"arn:aws:iam::{account}:role/{name}",
            "Handler": f"simulators.{channel}.handler.handler",
            "Environment": {"Variables": variables},
        }

    functions.get_function_configuration.side_effect = configuration
    functions.get_function_concurrency.return_value = {
        "ReservedConcurrentExecutions": 1 if change == "running" else 0
    }
    functions.get_function_url_config.side_effect = lambda FunctionName: {
        "AuthType": "NONE" if change == "public" else "AWS_IAM",
        "FunctionArn": FunctionName + ":active" if change == "alias" else FunctionName,
        "FunctionUrl": f"https://example{run.hex}.lambda-url.{region}.on.aws/",
    }
    queues.get_queue_url.side_effect = lambda QueueName, QueueOwnerAWSAccountId: {
        "QueueUrl": f"https://sqs.{region}.amazonaws.com/{QueueOwnerAWSAccountId}/{QueueName}"
    }
    queues.get_queue_attributes.side_effect = lambda QueueUrl, AttributeNames: {
        "Attributes": {
            "QueueArn": "foreign"
            if change == "queue"
            else f"arn:aws:sqs:{region}:{account}:{QueueUrl.split('/')[-1]}"
        }
    }
    return RehearsalRoutes(functions, queues)


@pytest.mark.parametrize("change", ["table", "running", "public", "alias", "queue"])
def test_routes_reject_mixed_or_active_inventory(targets: Targets, change: str) -> None:
    target = replace(
        _target(targets, DESTINATION), inventory=_inventory(targets, DESTINATION, change)
    )
    with pytest.raises(ValueError, match="Unexpected"):
        target.switch_binding(targets)


def test_contained_routes_match_inventory_without_changing_permissions(targets: Targets) -> None:
    original = _target(targets, DESTINATION)
    target = replace(original, inventory=_inventory(targets, DESTINATION))
    binding = target.switch_binding(targets)
    code = lambda_.Code.from_asset(str(SOURCE_ASSET))
    stack = RehearsalWorkers(App(), targets, target, code, binding=binding)
    routed = Template.from_stack(stack).to_json()
    package = read_package(dumps(routed).encode(), PREFIX, binding=binding)
    plain = RehearsalWorkers(
        App(),
        targets,
        original,
        lambda_.Code.from_asset(str(SOURCE_ASSET)),
        binding=original.switch_binding(targets),
    )
    baseline = Template.from_stack(plain).to_json()
    routes = dict(binding.routes)
    assert set(routes) == {
        "outbox-publisher",
        "reconciler",
        "batch-importer",
        "delivery-worker",
        "authorization-poller",
        "issue-interactive",
        "issue-bulk",
    }
    assert package.binding == binding
    assert len(dict(routes[PUBLISHER])) == 6 and len(dict(routes["reconciler"])) == 5
    assert dict(routes["issue-bulk"])["DISPATCH_LANE"] == "issue-bulk"
    assert dict(routes["delivery-worker"])["EMAIL_SIMULATOR_ARN"].endswith(
        SimulatorNames(SOURCE, DESTINATION).function("email")
    )
    assert sum(
        _remove_routes(resource, routes)
        for resource in routed["Resources"].values()
        if resource["Type"] == "AWS::Lambda::Function"
    ) == len(routes)
    assert routed == baseline


def test_binding_rejects_routes_from_another_run(targets: Targets) -> None:
    first = replace(_target(targets, DESTINATION), inventory=_inventory(targets, DESTINATION))
    binding = first.switch_binding(targets)
    second = UUID(int=3)
    other = replace(_target(targets, second), inventory=_inventory(targets, second))
    with pytest.raises(ValueError, match="Unexpected switch binding"):
        RehearsalWorkers(
            App(), targets, other, lambda_.Code.from_asset(str(SOURCE_ASSET)), binding=binding
        )
    assert DESTINATION.hex not in dumps(other.switch_binding(targets).routes)


def _remove_routes(
    resource: dict[str, dict[str, object]], routes: dict[str, tuple[tuple[str, str], ...]]
) -> int:
    properties = resource["Properties"]
    name = str(properties["FunctionName"]).removeprefix(PREFIX)
    if name not in routes:
        return 0
    environment = properties["Environment"]
    assert isinstance(environment, dict)
    variables = environment["Variables"]
    assert properties["ReservedConcurrentExecutions"] == 0
    if name in {"delivery-worker", "authorization-poller", "issue-bulk", "issue-interactive"}:
        with pytest.raises(ValueError, match="passive rehearsal"):
            _state_target(variables)
    assert all(variables.pop(key) == value for key, value in routes[name])
    return 1


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("consumer", "Unexpected live stream mapping"),
        ("producer", "external rehearsal route"),
        ("failure", "Unexpected live stream mapping"),
        ("foreign_failure", "Unexpected live stream mapping"),
        ("worker_dlq", "Unexpected rehearsal failure destination"),
        ("external_dlq", "Unexpected rehearsal failure destination"),
    ],
)
def test_crossed_routes_block_switch(targets: Targets, change: str, message: str) -> None:
    target = _target(targets, DESTINATION)
    binding = target.switch_binding(targets)
    stack = RehearsalWorkers(
        App(), targets, target, lambda_.Code.from_asset(str(SOURCE_ASSET)), binding=binding
    )
    package = read_package(
        dumps(Template.from_stack(stack).to_json()).encode(), PREFIX, binding=binding
    )
    routes = tuple((name, binding.table, binding.generation) for name in binding.workers)
    publisher = next(route for route in routes if route[0] == PUBLISHER)
    inventory = SwitchInventory(
        routes, ((binding.stream, publisher),), 2, IngressMode.S3_THEN_TABLE, 0, 0, True, True
    )
    names = tuple(PREFIX + name for name in binding.workers | package.stateless)
    client = _live_functions(names, binding.stream, target.variables(targets), binding.staging)
    mappings = client.get_paginator("list_event_source_mappings").paginate.return_value
    mappings[0]["EventSourceMappings"][0]["DestinationConfig"] = {"OnFailure": {}}
    topology = Stage2Topology(client, lambda: names, PREFIX)
    topology.verify(package, binding.source, inventory, WORKER_GENERATION)
    _cross_route(client, change, targets)
    with pytest.raises(ValueError, match=message):
        topology.verify(package, binding.source, inventory, WORKER_GENERATION)


def _cross_route(client: Mock, change: str, targets: Targets) -> None:
    mappings = client.get_paginator("list_event_source_mappings").paginate.return_value
    region, account = targets.write_region, targets.dev_account
    name = f"{PREFIX}{DESTINATION.hex}-issue-bulk"
    queue = f"arn:aws:sqs:{region}:{account}:{name}"
    if change in {"producer", "external_dlq", "worker_dlq"}:
        _cross_function(
            client, change, queue, f"https://sqs.{region}.amazonaws.com/{account}/{name}"
        )
        return
    if change == "failure":
        mappings[0]["EventSourceMappings"][0]["DestinationConfig"] = {
            "OnFailure": {"Destination": "foreign"}
        }
        return
    route = (
        {"EventSourceArn": queue, "FunctionArn": "foreign", "State": "Disabled"}
        if change == "consumer"
        else {
            "EventSourceArn": "external",
            "FunctionArn": "foreign",
            "State": "Enabled",
            "DestinationConfig": {"OnFailure": {"Destination": queue}},
        }
    )
    mappings.append({"EventSourceMappings": [route]})


def _cross_function(client: Mock, change: str, queue: str, url: str) -> None:
    foreign = "invoicing-dev-outbox-publisher"
    if change != "worker_dlq":
        functions = client.get_paginator("list_functions").paginate.return_value[0]["Functions"]
        functions.append({"FunctionName": foreign, "Version": "$LATEST"})
    previous = client.get_function_configuration.side_effect

    def configuration(FunctionName: str, Qualifier: str) -> object:
        observed = previous(FunctionName, Qualifier)
        if change == "worker_dlq" and FunctionName == PREFIX + PUBLISHER:
            observed["DeadLetterConfig"] = {"TargetArn": "foreign"}
        if FunctionName == foreign:
            observed["Environment"]["Variables"] = {"STATE_TABLE": "ordinary"}
            if change == "producer":
                observed["Environment"]["Variables"]["BULK_QUEUE"] = url
            if change == "external_dlq":
                observed["DeadLetterConfig"] = {"TargetArn": queue}
        return observed

    client.get_function_configuration.side_effect = configuration
