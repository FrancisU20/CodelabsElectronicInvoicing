from dataclasses import replace
from json import dumps
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import pytest
from aws_cdk import App
from aws_cdk import aws_lambda as lambda_
from aws_cdk.assertions import Template

from infra.rehearsal_target import RehearsalTarget
from infra.rehearsal_workers import RehearsalWorkers
from infra.runtime_asset import SOURCE_ASSET
from infra.settings import SETTINGS_VARIABLE, Targets
from invoicing.adapters.dynamodb.rehearsal_writer import RehearsalWriter
from invoicing.adapters.recovery.stage2_package import STATELESS, read_package
from invoicing.adapters.recovery.stage2_topology import Stage2Topology
from invoicing.application.restore.mail_reopening import MailReopening
from invoicing.application.restore.rehearsal_binding import WORKER_GENERATION
from invoicing.application.restore.switch_inventory import SwitchInventory
from invoicing.application.restore.switch_package import PUBLISHER, SwitchPackage
from invoicing.application.restore.switch_plan import SwitchPlan
from invoicing.composition.runtime import _state_target
from invoicing.ports.services.ingress_mode import IngressMode
from tests.acceptance import test_restore_ingress
from tests.acceptance.test_restore_orchestrator import APPROVAL, RUN
from tests.acceptance.test_restore_reopen import restore as restore

pytestmark = pytest.mark.arch("§7.4")
SOURCE = UUID(int=1)
DESTINATION = UUID(int=2)
PREFIX = "invoicing-rehearsal-"


@pytest.fixture
def targets(monkeypatch: pytest.MonkeyPatch) -> Targets:
    example = Path(__file__).resolve().parents[3] / "infra" / "targets.example.json"
    monkeypatch.setenv(SETTINGS_VARIABLE, example.read_text())
    return Targets.from_environment()


def _target(targets: Targets, run: UUID) -> RehearsalTarget:
    table = f"{PREFIX}restore-{SOURCE.hex}"
    if run != SOURCE:
        table += f"-restore-{run.hex}"
    stream = (
        f"arn:aws:dynamodb:{targets.write_region}:{targets.dev_account}:"
        f"table/{table}/stream/2026-12-19T12:00:00.000"
    )
    return RehearsalTarget(SOURCE, RehearsalWriter(table, "a" * 64, run, 7), stream)


@pytest.mark.parametrize("run", [SOURCE, DESTINATION])
def test_passive_workers_share_one_guarded_route_and_never_enable_traffic(
    targets: Targets, run: UUID
) -> None:
    target = _target(targets, run)
    stack = RehearsalWorkers(App(), targets, target, lambda_.Code.from_asset(str(SOURCE_ASSET)))
    template = Template.from_stack(stack)
    assert stack.account == targets.dev_account and stack.termination_protection
    template.resource_properties_count_is(
        "AWS::Lambda::Function", {"ReservedConcurrentExecutions": 0}, 20
    )
    template.resource_count_is("AWS::IAM::Role", 20)
    functions = {
        key: row["Properties"]
        for key, row in template.find_resources("AWS::Lambda::Function").items()
    }
    assert len(functions) == 20
    names = {worker["FunctionName"].removeprefix(PREFIX) for worker in functions.values()}
    assert STATELESS | {"custody", "template-publisher", "admission-sweeper"} <= names
    assert all(
        _bound(worker["FunctionName"], worker.get("Environment", {}).get("Variables", {}), target)
        for worker in functions.values()
    )
    (publisher,) = (
        key
        for key, worker in functions.items()
        if worker["FunctionName"] == PREFIX + "outbox-publisher"
    )
    template.resource_count_is("AWS::Lambda::EventSourceMapping", 1)
    template.has_resource_properties(
        "AWS::Lambda::EventSourceMapping",
        {"EventSourceArn": target.stream, "FunctionName": {"Ref": publisher}, "Enabled": False},
    )
    _require_passive_roles(template, target)
    with pytest.raises(ValueError, match="Unrecognized event source"):
        read_package(dumps(template.to_json()).encode(), PREFIX)


def _bound(name: str, variables: dict[str, str], target: RehearsalTarget) -> bool:
    if not name.startswith(PREFIX):
        return False
    if name.removeprefix(PREFIX) in STATELESS:
        return not variables
    settings = {**variables, "AWS_LAMBDA_FUNCTION_NAME": name, "AWS_REGION": "us-east-1"}
    return _state_target(settings) == target.writer


def _require_passive_roles(template: Template, target: RehearsalTarget) -> None:
    assert {row["Type"] for row in template.to_json()["Resources"].values()} == {
        "AWS::IAM::Role",
        "AWS::IAM::Policy",
        "AWS::Logs::LogGroup",
        "AWS::Lambda::Function",
        "AWS::Lambda::EventSourceMapping",
    }
    grants = [
        entry
        for policy in template.find_resources("AWS::IAM::Policy").values()
        for entry in policy["Properties"]["PolicyDocument"]["Statement"]
        if set(entry["Action"]) != {"logs:CreateLogStream", "logs:PutLogEvents"}
    ]
    (grant,) = grants
    assert grant["Resource"] == target.stream
    assert set(grant["Action"]) == {
        "dynamodb:GetRecords",
        "dynamodb:GetShardIterator",
        "dynamodb:DescribeStream",
    }


@pytest.mark.parametrize("change", ["source", "region", "account", "label"])
def test_worker_binding_rejects_mixed_stream_identity(targets: Targets, change: str) -> None:
    target = _target(targets, DESTINATION)
    changes = {
        "source": replace(target, source=UUID(int=3)),
        "region": replace(target, stream=target.stream.replace(targets.write_region, "us-west-2")),
        "account": replace(
            target, stream=target.stream.replace(targets.dev_account, targets.prod_account)
        ),
        "label": replace(target, stream=target.stream + "*"),
    }
    with pytest.raises(ValueError, match="Unexpected rehearsal"):
        changes[change].variables(targets)


def test_switch_package_requires_the_independently_bound_copy(targets: Targets) -> None:
    with pytest.raises(ValueError, match="binding"):
        _target(targets, SOURCE).switch_binding(targets)
    target = _target(targets, DESTINATION)
    binding = target.switch_binding(targets)
    stack = RehearsalWorkers(App(), targets, target, lambda_.Code.from_asset(str(SOURCE_ASSET)))
    template = Template.from_stack(stack).to_json()
    resources = template["Resources"]
    mapping = resources["RehearsalStream"]["Properties"]
    with pytest.raises(ValueError, match="stream mapping"):
        read_package(dumps(template).encode(), PREFIX, binding=binding)
    mapping["Enabled"] = True
    with pytest.raises(ValueError, match="stream mapping"):
        read_package(dumps(template).encode(), PREFIX, binding=binding)
    mapping["FunctionResponseTypes"] = ["ReportBatchItemFailures"]
    package = read_package(dumps(template).encode(), PREFIX, binding=binding)
    assert package.workers == binding.workers and package.stateless == STATELESS
    with pytest.raises(ValueError, match="worker binding"):
        read_package(dumps(template).encode(), PREFIX, binding=replace(binding, generation=8))
    mapping["EventSourceArn"] = _target(targets, SOURCE).stream
    with pytest.raises(ValueError, match="stream mapping"):
        read_package(dumps(template).encode(), PREFIX, binding=binding)
    mapping["EventSourceArn"] = {"Fn::ImportValue": "SourceStreamArn"}
    with pytest.raises(ValueError, match="Missing rehearsal"):
        read_package(dumps(template).encode(), PREFIX)


def test_live_worker_must_match_the_copy_even_after_rebinding(targets: Targets) -> None:
    target = _target(targets, DESTINATION)
    binding = target.switch_binding(targets)
    package = SwitchPackage("b" * 64, binding.workers, STATELESS, binding)
    routes = tuple((name, binding.table, binding.generation) for name in binding.workers)
    publisher = next(route for route in routes if route[0] == PUBLISHER)
    inventory = SwitchInventory(
        routes, ((binding.stream, publisher),), 2, IngressMode.S3_THEN_TABLE, 0, 0, True, True
    )
    names = tuple(PREFIX + name for name in binding.workers | STATELESS)
    variables = target.variables(targets)
    client = _live_functions(names, binding.stream, variables, binding.staging)
    topology = Stage2Topology(client, lambda: names, PREFIX)
    topology.verify(package, binding.source, inventory, WORKER_GENERATION)
    with pytest.raises(ValueError, match="generation key"):
        topology.verify(package, binding.source, inventory, "OTHER")
    with pytest.raises(ValueError, match="routes"):
        package.require_routes(replace(inventory, streams=(("other", publisher),)))
    _reject_extra_mapping(client, topology, package, inventory)
    _reject_mapping_and_version_drift(client, topology, package, inventory)
    variables["JOURNAL_BUCKET"] = "other"
    with pytest.raises(ValueError, match="worker binding"):
        topology.verify(package, binding.source, inventory, WORKER_GENERATION)
    variables.update(target.variables(targets))
    variables["REHEARSAL_IDENTITY"] = "c" * 64
    with pytest.raises(ValueError, match="worker binding"):
        topology.verify(package, binding.source, inventory, WORKER_GENERATION)


def _reject_extra_mapping(
    client: Mock, topology: Stage2Topology, package: SwitchPackage, inventory: SwitchInventory
) -> None:
    binding = package.binding
    assert binding
    mappings = client.get_paginator("list_event_source_mappings").paginate.return_value[0][
        "EventSourceMappings"
    ]
    mappings.append(
        {
            "EventSourceArn": "source-stream",
            "FunctionArn": PREFIX + "admission-sweeper:old",
            "State": "Enabled",
        }
    )
    with pytest.raises(ValueError, match="stream mapping"):
        topology.verify(package, binding.source, inventory, WORKER_GENERATION)
    mappings.pop()


def _live_functions(
    names: tuple[str, ...], stream: str, variables: dict[str, str], staging: str
) -> Mock:
    client = Mock()
    client.get_function_concurrency.return_value = {"ReservedConcurrentExecutions": 0}
    workers = Mock()
    workers.paginate.return_value = [
        {"Functions": [{"FunctionName": name, "Version": "$LATEST"} for name in names]}
    ]
    mappings = Mock()
    mappings.paginate.return_value = [
        {
            "EventSourceMappings": [
                {
                    "EventSourceArn": stream,
                    "FunctionArn": PREFIX + PUBLISHER,
                    "State": "Enabled",
                    "FunctionResponseTypes": ["ReportBatchItemFailures"],
                    "StartingPosition": "TRIM_HORIZON",
                }
            ]
        }
    ]
    client.get_paginator.side_effect = {
        "list_functions": workers,
        "list_event_source_mappings": mappings,
    }.__getitem__
    client.get_function_configuration.side_effect = lambda FunctionName, Qualifier: {
        "FunctionName": FunctionName,
        "FunctionArn": FunctionName,
        "Version": Qualifier,
        "State": "Active",
        "LastUpdateStatus": "Successful",
        "Environment": {
            "Variables": {}
            if FunctionName.removeprefix(PREFIX) in STATELESS
            else {
                **variables,
                **({"STAGING_BUCKET": staging} if FunctionName == PREFIX + "api" else {}),
            }
        },
    }
    return client


@pytest.fixture
def rehearsal_plan(targets: Targets, monkeypatch: pytest.MonkeyPatch) -> SwitchPlan:
    original = _target(targets, DESTINATION)
    writer = original.writer
    source = f"{PREFIX}restore-{DESTINATION.hex}"
    table = RUN.table_name(source)
    stream = original.stream.replace(writer.table, table)
    target = RehearsalTarget(
        DESTINATION, replace(writer, run_id=RUN.run_id, table=table, generation=8), stream
    )
    binding = target.switch_binding(targets)
    monkeypatch.setattr(test_restore_ingress, "SOURCE", source)
    routes = tuple((name, table, binding.generation) for name in binding.workers)
    publisher = next(route for route in routes if route[0] == PUBLISHER)
    inventory = SwitchInventory(
        routes,
        ((stream, publisher),),
        RUN.generation + 1,
        IngressMode.S3_THEN_TABLE,
        0,
        0,
        True,
        True,
    )
    package = SwitchPackage("b" * 64, binding.workers, STATELESS, binding)
    return SwitchPlan(package, inventory, WORKER_GENERATION, Mock())


def test_replacement_revokes_writers_before_switch_on_resume_and_return(
    rehearsal_plan: SwitchPlan, restore: tuple[test_restore_ingress.IngressRig, MailReopening]
) -> None:
    rig, mail = restore
    worker = rig.worker()
    worker.reopen(mail)
    recovery = rig.cut.recovery
    plan = rehearsal_plan
    rig.tables.stream = plan.expected.streams[0][0]
    with pytest.raises(ValueError, match="generation key"):
        worker.switch(
            recovery, replace(plan, generation_key="OTHER"), Mock(), approval_digest=APPROVAL
        )
    with pytest.raises(ValueError, match="table identity"):
        worker.switch(recovery, plan, Mock(), approval_digest=APPROVAL)
    assert worker.evidence.read("switch/approval") is None
    rig.tables.identity = plan.package.identity
    worker.switch(recovery, plan, lambda: plan.expected, approval_digest=APPROVAL)
    writer = rig.tables.state(recovery.destination)
    rig.tables.identity = "d" * 64
    with pytest.raises(ValueError, match="table identity"):
        worker.switch(recovery, plan, Mock(), approval_digest=APPROVAL)
    with pytest.raises(PermissionError, match="Inactive"):
        writer.transact(())
    with pytest.raises(ValueError, match="table identity"):
        worker.verify_return(recovery, plan, Mock(), approval_digest=APPROVAL)
    with pytest.raises(PermissionError, match="Missing physical"):
        rig.tables.state(recovery.destination)


def _reject_mapping_and_version_drift(
    client: Mock, topology: Stage2Topology, package: SwitchPackage, inventory: SwitchInventory
) -> None:
    binding = package.binding
    assert binding
    mapping = client.get_paginator("list_event_source_mappings").paginate.return_value[0][
        "EventSourceMappings"
    ][0]
    partial = mapping.pop("FunctionResponseTypes")
    with pytest.raises(ValueError, match="stream mapping"):
        topology.verify(package, binding.source, inventory, WORKER_GENERATION)
    mapping["FunctionResponseTypes"] = partial
    functions = client.get_paginator("list_functions").paginate.return_value[0]["Functions"]
    functions.append({"FunctionName": PREFIX + "ride-generator", "Version": "1"})
    with pytest.raises(ValueError, match="function version"):
        topology.verify(package, binding.source, inventory, WORKER_GENERATION)
    functions.pop()
