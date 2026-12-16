from aws_cdk import Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_s3 as s3


def restore_access(stack: Stack, environment: str, journal: s3.IBucket, key: kms.IKey) -> None:
    role = stack.format_arn(
        service="iam",
        region="",
        resource="role",
        resource_name=f"invoicing-{environment}-restore-orchestrator",
    )
    only_coordinator = {"ArnEquals": {"aws:PrincipalArn": role}}
    prefixes = ["admissions/*", "restores/*"]
    statements = [
        iam.PolicyStatement(
            actions=["s3:ListBucket"],
            resources=[journal.bucket_arn],
            conditions={**only_coordinator, "StringLike": {"s3:prefix": prefixes}},
        ),
        iam.PolicyStatement(
            actions=["s3:GetObject"],
            resources=list(map(journal.arn_for_objects, prefixes)),
            conditions=only_coordinator,
        ),
        iam.PolicyStatement(
            actions=["s3:PutObject"],
            resources=[journal.arn_for_objects("restores/*")],
            conditions=only_coordinator,
        ),
        iam.PolicyStatement(
            actions=["kms:Decrypt", "kms:GenerateDataKey"],
            resources=[key.key_arn],
            conditions={
                **only_coordinator,
                "StringEquals": {
                    "kms:ViaService": f"s3.{stack.region}.{stack.url_suffix}",
                    "kms:EncryptionContext:aws:s3:arn": journal.bucket_arn,
                },
            },
        ),
    ]
    iam.ManagedPolicy(stack, "RestoreInventoryAccess", statements=statements)
