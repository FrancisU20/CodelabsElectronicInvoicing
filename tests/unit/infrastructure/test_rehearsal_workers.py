from dataclasses import replace
from json import dumps
from pathlib import Path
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
from invoicing.composition.runtime import _state_target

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
