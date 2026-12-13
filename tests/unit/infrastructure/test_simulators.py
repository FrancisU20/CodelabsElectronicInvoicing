from typing import cast

import pytest
from aws_cdk import App, Stack, Stage
from aws_cdk.assertions import Template

from infra.deployment_names import DEV_SIMULATOR_FUNCTIONS, DEV_SIMULATORS
from infra.simulator_bootstrap_policy import simulator_execution_policy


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
