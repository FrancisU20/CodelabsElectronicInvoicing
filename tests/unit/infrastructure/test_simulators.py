from json import dumps
from pathlib import Path
from typing import cast
from uuid import UUID

import pytest
from aws_cdk import App, Stack, Stage
from aws_cdk.assertions import Template

from infra.deployment_names import DEV_SIMULATOR_FUNCTIONS, DEV_SIMULATORS
from infra.rehearsal_simulators import create_rehearsal_simulators
from infra.settings import SETTINGS_VARIABLE, Targets
from infra.simulator_bootstrap_policy import simulator_execution_policy
from infra.simulator_names import SimulatorNames


@pytest.mark.arch("§1.1")
def test_simulators_exist_only_in_dev(infrastructure: App) -> None:
    stacks = {
        stage.node.id: [
            Template.from_stack(stack) for stack in stage.node.children if isinstance(stack, Stack)
        ]
        for stage in infrastructure.node.children
        if isinstance(stage, Stage)
    }
    dev = infrastructure.node.find_child("DevStage").node.find_child(DEV_SIMULATORS)
    assert isinstance(dev, Stack)
    template = Template.from_stack(dev)
    template.resource_count_is("AWS::Lambda::Function", 2)
    template.resource_count_is("AWS::Lambda::Url", 1)
    template.resource_count_is("AWS::Lambda::Permission", 0)
    template.has_resource_properties("AWS::Lambda::Url", {"AuthType": "AWS_IAM"})
    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "TableName": DEV_SIMULATORS,
            "BillingMode": "PAY_PER_REQUEST",
            "TimeToLiveSpecification": {"AttributeName": "expiresAt", "Enabled": True},
        },
    )
    assert all(
        not candidate.find_resources("AWS::Lambda::Url")
        for candidate in stacks["ProdStage"] + stacks["EvidenceStage"]
    )
    assert all(
        resource["Properties"].get("FunctionName") not in DEV_SIMULATOR_FUNCTIONS
        for candidate in stacks["ProdStage"] + stacks["EvidenceStage"]
        for resource in candidate.find_resources("AWS::Lambda::Function").values()
    )


@pytest.mark.arch("§1.2")
def test_simulator_role_requires_only_regional_log_discovery_at_global_scope() -> None:
    policy = simulator_execution_policy("111111111111", "us-east-1")
    statements = cast(list[dict[str, object]], policy["Statement"])
    assert [statement for statement in statements if statement["Resource"] == ["*"]] == [
        {
            "Effect": "Allow",
            "Resource": ["*"],
            "Action": [
                "logs:DescribeLogGroups",
                "logs:DescribeIndexPolicies",
                "logs:DescribeResourcePolicies",
            ],
            "Condition": {"StringEquals": {"aws:RequestedRegion": "us-east-1"}},
        }
    ]
    assert all(
        "lambda:InvokeFunction" not in cast(list[str], statement["Action"])
        for statement in statements
    )


@pytest.mark.arch("§9")
def test_simulator_receipt_bucket_is_private_versioned_and_short_lived(infrastructure: App) -> None:
    stack = infrastructure.node.find_child("DevStage").node.find_child(DEV_SIMULATORS)
    assert isinstance(stack, Stack)
    template = Template.from_stack(stack)
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "VersioningConfiguration": {"Status": "Enabled"},
            "BucketEncryption": {
                "ServerSideEncryptionConfiguration": [
                    {"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}
                ]
            },
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            },
            "LifecycleConfiguration": {
                "Rules": [
                    {
                        "Status": "Enabled",
                        "ExpirationInDays": 7,
                        "NoncurrentVersionExpiration": {"NoncurrentDays": 7},
                    },
                ]
            },
        },
    )


@pytest.mark.arch("§1.1 §7.4")
def test_rehearsal_simulators_are_disconnected_and_partitioned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    example = Path(__file__).resolve().parents[3] / "infra" / "targets.example.json"
    monkeypatch.setenv(SETTINGS_VARIABLE, example.read_text())
    targets = Targets.from_environment()
    app = create_rehearsal_simulators(targets)
    stack = app.node.find_child("invoicing-rehearsal-simulators")
    assert isinstance(stack, Stack) and stack.account == targets.dev_account
    template = Template.from_stack(stack)
    serialized = dumps(template.to_json())
    assert "invoicing-dev" not in serialized and "Fn::ImportValue" not in serialized
    template.resource_count_is("AWS::Lambda::Permission", 0)
    template.has_resource_properties("AWS::Lambda::Url", {"AuthType": "AWS_IAM"})
    template.resource_properties_count_is(
        "AWS::Lambda::Function", {"ReservedConcurrentExecutions": 0}, 2
    )
    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "TableName": stack.stack_name,
            "DeletionProtectionEnabled": True,
        },
    )
    policies = template.find_resources("AWS::IAM::Policy")
    assert len(policies) == 2
    assert all(_isolated_policy(name, dumps(policy)) for name, policy in policies.items())


def _isolated_policy(name: str, policy: str) -> bool:
    sri = "sri" in name.lower()
    expected = "ISSUER#00*" if sri else "RUN#*"
    return (
        expected in policy
        and "dynamodb:LeadingKeys" in policy
        and "ForAllValues:StringLike" in policy
        and "Null" in policy
        and ("s3:PutObject" in policy) == sri
        and "lambda:InvokeFunction" not in policy
    )


@pytest.mark.arch("§1.2 §7.4")
def test_simulator_rehearsal_execution_is_scoped_to_the_reviewed_package() -> None:
    asset = "a" * 64 + ".zip"
    policy = simulator_execution_policy("1" * 12, "us-east-1", rehearsal_asset=asset)
    statements = cast(list[dict[str, object]], policy["Statement"])
    actions = {action for entry in statements for action in cast(list[str], entry["Action"])}
    serialized = dumps(policy)
    assert "invoicing-dev-" not in serialized
    assert "dynamodb:*" not in actions and "lambda:PutFunctionConcurrency" in actions
    assert not any(":Delete" in action or ":Invoke" in action for action in actions)
    (package,) = (
        entry for entry in statements if "s3:GetObject" in cast(list[str], entry["Action"])
    )
    (bucket_object,) = cast(list[str], package["Resource"])
    assert bucket_object.endswith("/" + asset) and "*" not in bucket_object
    (create_url,) = (
        entry
        for entry in statements
        if "lambda:CreateFunctionUrlConfig" in cast(list[str], entry["Action"])
    )
    assert create_url["Condition"] == {"StringEquals": {"lambda:FunctionUrlAuthType": "AWS_IAM"}}
    assert "sri-simulator" in dumps(create_url) and "email-simulator" not in dumps(create_url)


@pytest.mark.arch("§1.2 §7.4")
@pytest.mark.parametrize("asset", ["", "*", "../package.zip", "a" * 64 + "xzip"])
def test_simulator_execution_rejects_invalid_rehearsal_asset(asset: str) -> None:
    with pytest.raises(ValueError, match="package"):
        simulator_execution_policy("1" * 12, "us-east-1", rehearsal_asset=asset)


@pytest.mark.arch("§1.1 §7.4")
@pytest.mark.parametrize(("source", "run"), [(0, 1), (1, 0), (1, 1)])
def test_rehearsal_rejects_missing_or_reused_simulator_identity(source: int, run: int) -> None:
    with pytest.raises(ValueError, match="distinct simulator run"):
        SimulatorNames(UUID(int=source), UUID(int=run))


@pytest.mark.arch("§1.1 §7.4")
def test_same_cut_simulators_separate_state_receipts_and_writers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    example = Path(__file__).resolve().parents[3] / "infra" / "targets.example.json"
    monkeypatch.setenv(SETTINGS_VARIABLE, example.read_text())
    targets = Targets.from_environment()
    first, second = UUID(int=2), UUID(int=3)

    def inventory(run: UUID, other: UUID) -> None:
        names = SimulatorNames(UUID(int=1), run)
        app = create_rehearsal_simulators(targets, names=names)
        stack = app.node.find_child(names.stack)
        assert isinstance(stack, Stack) and stack.account == targets.dev_account
        template = Template.from_stack(stack)
        contents = dumps(template.to_json())
        assert all(
            value not in contents
            for value in (
                other.hex,
                "invoicing-dev",
                "Fn::ImportValue",
                "invoicing-rehearsal-simulators",
            )
        )
        template.resource_count_is("AWS::Lambda::Permission", 0)
        template.resource_count_is("AWS::Lambda::EventSourceMapping", 0)
        template.has_resource_properties("AWS::Lambda::Url", {"AuthType": "AWS_IAM"})
        template.has_resource_properties(
            "AWS::DynamoDB::Table", {"TableName": names.stack, "DeletionProtectionEnabled": True}
        )
        template.has_resource_properties("AWS::S3::Bucket", {"BucketName": names.receipts})
        assert run.hex in names.receipts and len(names.receipts) <= 63
        _assert_passive_channels(template, names)

    inventory(first, second)
    inventory(second, first)


def _assert_passive_channels(template: Template, names: SimulatorNames) -> None:
    def check(name: str) -> None:
        assert names.run.hex in name and len(name) <= 64
        template.has_resource_properties("AWS::IAM::Role", {"RoleName": name})
        template.has_resource_properties(
            "AWS::Logs::LogGroup", {"LogGroupName": f"/aws/lambda/{name}"}
        )
        template.has_resource_properties(
            "AWS::Lambda::Function", {"FunctionName": name, "ReservedConcurrentExecutions": 0}
        )

    check(names.function("email"))
    check(names.function("sri"))
    policies = template.find_resources("AWS::IAM::Policy")
    assert len(policies) == 2
    assert all(_isolated_policy(name, dumps(policy)) for name, policy in policies.items())
