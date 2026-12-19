from typing import cast

from aws_cdk import Duration, RemovalPolicy
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_s3 as s3
from constructs import Construct

from infra.storage_kind import StorageKind

FISCAL_RETENTION_YEARS = 7
FISCAL_EXPIRY_DAYS = FISCAL_RETENTION_YEARS * 365 + 2
FISCAL_EXPIRING_PREFIXES = (
    "signed/",
    "attempts/",
    "authorized/",
    "delivered/",
    "deliveries/",
    "signing/",
)


def create_bucket(
    scope: Construct, name: str, key: kms.IKey, purpose: StorageKind, *, replica: bool = False
) -> s3.Bucket:
    locked = purpose in {StorageKind.JOURNAL, StorageKind.FISCAL}
    bucket = s3.Bucket(
        scope,
        purpose.name.title(),
        bucket_name=name,
        encryption=s3.BucketEncryption.KMS,
        encryption_key=key,
        bucket_key_enabled=purpose is not StorageKind.CERTIFICATES,
        object_lock_enabled=locked,
        versioned=True,
        object_ownership=s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
        block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
        enforce_ssl=True,
        lifecycle_rules=_lifecycle(purpose, replica),
        removal_policy=RemovalPolicy.RETAIN,
    )
    if purpose is StorageKind.JOURNAL:
        _protect_retention(bucket, "manifests/*")
        _protect_retention(bucket, "admissions/*")
    if purpose is StorageKind.FISCAL:
        resource = cast(s3.CfnBucket, bucket.node.default_child)
        resource.object_lock_configuration = s3.CfnBucket.ObjectLockConfigurationProperty(
            object_lock_enabled="Enabled",
            rule=s3.CfnBucket.ObjectLockRuleProperty(
                default_retention=s3.CfnBucket.DefaultRetentionProperty(
                    mode="GOVERNANCE", years=FISCAL_RETENTION_YEARS
                )
            ),
        )
        _protect_retention(bucket, "claim/*", "s3:DeleteObject", "s3:DeleteObjectVersion")
    return bucket


def _lifecycle(purpose: StorageKind, replica: bool) -> list[s3.LifecycleRule]:
    match purpose:
        case StorageKind.STAGING:
            return [_expire("staging/", 7), _expire("raw-sensitive/", 1)]
        case StorageKind.JOURNAL:
            rules = [
                _expire("email-events/", 90),
                _expire("manifests/", 1),
                _expire("restores/", 400),
            ]
            if replica:
                rules.append(
                    s3.LifecycleRule(
                        prefix="admissions/",
                        expiration=Duration.days(120),
                        noncurrent_version_expiration=Duration.days(120),
                    )
                )
            return rules
        case StorageKind.FISCAL:
            return [_expire(prefix, FISCAL_EXPIRY_DAYS) for prefix in FISCAL_EXPIRING_PREFIXES]
        case _:
            return []


def _expire(prefix: str, days: int) -> s3.LifecycleRule:
    return s3.LifecycleRule(
        prefix=prefix,
        expiration=Duration.days(days),
        noncurrent_version_expiration=Duration.days(1),
    )


def _protect_retention(bucket: s3.Bucket, prefix: str, *deletions: str) -> None:
    bucket.add_to_resource_policy(
        iam.PolicyStatement(
            effect=iam.Effect.DENY,
            principals=[iam.AnyPrincipal()],
            actions=[*deletions, "s3:BypassGovernanceRetention"],
            resources=[bucket.arn_for_objects(prefix)],
        )
    )
