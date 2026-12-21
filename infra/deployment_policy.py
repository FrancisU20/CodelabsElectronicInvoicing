from aws_cdk import Stack
from aws_cdk import aws_iam as iam

from infra.deployment_names import bootstrap_version_arn


def deployment_policy(stack: Stack) -> iam.PolicyDocument:
    parameter = bootstrap_version_arn(stack.account, stack.region, partition=stack.partition)
    read_version = iam.PolicyStatement(
        actions=["ssm:GetParameter", "ssm:GetParameters"], resources=[parameter]
    )
    return iam.PolicyDocument(statements=[read_version])
