import pytest
from aws_cdk import App, Stack, Stage
from aws_cdk.assertions import Template

from infra.deployment_names import DEV_SIMULATORS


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
        not candidate.find_resources("AWS::Lambda::Function")
        for candidate in stacks["ProdStage"] + stacks["EvidenceStage"]
    )
