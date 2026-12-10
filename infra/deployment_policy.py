from collections.abc import Sequence

from aws_cdk import Stack
from aws_cdk import aws_iam as iam

from infra.deployment_names import (
    bootstrap_bucket_name,
    bootstrap_version_arn,
    execution_role_arn,
)


def deployment_policy(stack: Stack, stack_names: Sequence[str]) -> iam.PolicyDocument:
    stack_arns = [
        f"arn:{stack.partition}:cloudformation:{stack.region}:{stack.account}:stack/{name}/*"
        for name in stack_names
    ]
    execution_role = execution_role_arn(stack)
    return iam.PolicyDocument(
        statements=[
            iam.PolicyStatement(
                actions=["cloudformation:CreateChangeSet"],
                resources=stack_arns,
                conditions={"ArnEquals": {"cloudformation:RoleArn": execution_role}},
            ),
            iam.PolicyStatement(
                actions=[
                    "cloudformation:DeleteChangeSet",
                    "cloudformation:DescribeChangeSet",
                    "cloudformation:DescribeStackEvents",
                    "cloudformation:DescribeStacks",
                    "cloudformation:ExecuteChangeSet",
                    "cloudformation:GetTemplate",
                ],
                resources=stack_arns,
            ),
            iam.PolicyStatement(
                actions=["iam:PassRole"],
                resources=[execution_role],
                conditions={
                    "StringEquals": {"iam:PassedToService": "cloudformation.amazonaws.com"}
                },
            ),
            *_asset_statements(stack),
        ]
    )


def _asset_statements(stack: Stack) -> list[iam.PolicyStatement]:
    bucket_name = bootstrap_bucket_name(stack.account, stack.region)
    asset_bucket = f"arn:{stack.partition}:s3:::{bucket_name}"
    bootstrap_parameter = bootstrap_version_arn(
        stack.account, stack.region, partition=stack.partition
    )
    return [
        iam.PolicyStatement(
            actions=["s3:GetBucketLocation", "s3:ListBucket"], resources=[asset_bucket]
        ),
        iam.PolicyStatement(
            actions=["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject"],
            resources=[f"{asset_bucket}/*"],
        ),
        iam.PolicyStatement(
            actions=["ssm:GetParameter", "ssm:GetParameters"], resources=[bootstrap_parameter]
        ),
    ]
