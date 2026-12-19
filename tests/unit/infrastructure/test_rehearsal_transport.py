from pathlib import Path
from uuid import UUID

import pytest
from aws_cdk import App
from aws_cdk.assertions import Template

from infra.rehearsal_transport import RehearsalTransport
from infra.settings import SETTINGS_VARIABLE, Targets
from infra.stage2_queues import QUEUE_NAMES

pytestmark = pytest.mark.arch("§7.4")
SOURCE = UUID(int=1)


@pytest.fixture
def targets(monkeypatch: pytest.MonkeyPatch) -> Targets:
    example = Path(__file__).resolve().parents[3] / "infra" / "targets.example.json"
    monkeypatch.setenv(SETTINGS_VARIABLE, example.read_text())
    return Targets.from_environment()


def test_transport_segregates_each_run_without_consumers_or_grants(targets: Targets) -> None:
    first = _inventory(targets, UUID(int=2))
    second = _inventory(targets, UUID(int=3))
    assert first.isdisjoint(second)


def _inventory(targets: Targets, run: UUID) -> set[str]:
    stack = RehearsalTransport(App(), targets, SOURCE, run)
    assert stack.account == targets.dev_account and stack.termination_protection
    template = Template.from_stack(stack)
    assert len(template.to_json()["Resources"]) == 28
    queues = template.find_resources("AWS::SQS::Queue")
    policies = template.find_resources("AWS::SQS::QueuePolicy")
    alarms = template.find_resources("AWS::CloudWatch::Alarm")
    assert len(queues) == len(policies) == 11 and len(alarms) == 6
    names = {key: entry["Properties"]["QueueName"] for key, entry in queues.items()}
    assert len(set(names.values())) == 11
    assert all(entry["Properties"]["SqsManagedSseEnabled"] for entry in queues.values())
    assert all(
        entry["DeletionPolicy"] == "Retain" for entry in (*queues.values(), *policies.values())
    )
    assert {entry["Properties"]["AlarmName"] for entry in alarms.values()} == {
        name + "-visible" for name in names.values() if name.endswith("-dlq")
    }
    assert all("AlarmActions" not in entry["Properties"] for entry in alarms.values())
    assert {_sealed(entry["Properties"]) for entry in policies.values()} == set(queues)
    prefix = f"invoicing-rehearsal-{run.hex}-"
    assert {name for name in names.values() if not name.endswith("-dlq")} == {
        prefix + label for label in QUEUE_NAMES
    }
    assert all(_paired(entry["Properties"], names, prefix) for entry in queues.values())
    return set(names.values())


def _sealed(policy: dict[str, object]) -> str:
    queues = policy["Queues"]
    document = policy["PolicyDocument"]
    assert isinstance(queues, list) and isinstance(document, dict)
    (queue,) = queues
    logical = queue["Ref"]
    assert isinstance(logical, str)
    transport, blocked = document["Statement"]
    assert transport["Condition"] == {"Bool": {"aws:SecureTransport": "false"}}
    assert transport["Action"] == "sqs:*"
    assert set(blocked["Action"]) == {
        "sqs:SendMessage",
        "sqs:ReceiveMessage",
        "sqs:ChangeMessageVisibility",
        "sqs:DeleteMessage",
        "sqs:PurgeQueue",
        "sqs:StartMessageMoveTask",
    }
    assert "Condition" not in blocked
    assert all(
        statement["Effect"] == "Deny"
        and statement["Principal"] == {"AWS": "*"}
        and statement["Resource"] == {"Fn::GetAtt": [logical, "Arn"]}
        for statement in (transport, blocked)
    )
    return logical


def _paired(properties: dict[str, object], names: dict[str, str], prefix: str) -> bool:
    name = properties["QueueName"]
    assert isinstance(name, str) and name.startswith(prefix) and len(name) <= 80
    allowed = properties["RedriveAllowPolicy"]
    assert isinstance(allowed, dict)
    if name.endswith("-dlq") and name != prefix + "outbox-dlq":
        (source,) = allowed["sourceQueueArns"]
        suffix = source["Fn::Join"][1][-1]
        assert isinstance(suffix, str) and allowed["redrivePermission"] == "byQueue"
        return suffix.endswith(":" + name.removesuffix("-dlq"))
    assert allowed == {"redrivePermission": "denyAll"}
    if name == prefix + "outbox-dlq":
        return "RedrivePolicy" not in properties
    redrive = properties["RedrivePolicy"]
    assert isinstance(redrive, dict)
    target, attribute = redrive["deadLetterTargetArn"]["Fn::GetAtt"]
    return names[target] == name + "-dlq" and attribute == "Arn" and redrive["maxReceiveCount"] == 5


@pytest.mark.parametrize(
    "source,run", [(SOURCE, SOURCE), (UUID(int=0), SOURCE), (SOURCE, UUID(int=0))]
)
def test_transport_rejects_missing_or_reused_identity(
    targets: Targets, source: UUID, run: UUID
) -> None:
    with pytest.raises(ValueError, match="distinct"):
        RehearsalTransport(App(), targets, source, run)
