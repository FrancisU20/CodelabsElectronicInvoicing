from collections.abc import Callable

from infra.certification_grants import allow
from infra.certification_statement import CertificationStatement
from infra.replication import REPLICA_KINDS
from infra.storage_kind import StorageKind

TABLE_ACTIONS = (
    "dynamodb:CreateTable dynamodb:DescribeTable dynamodb:UpdateTable "
    "dynamodb:UpdateTimeToLive "
    "dynamodb:DescribeTimeToLive dynamodb:DescribeContinuousBackups "
    "dynamodb:UpdateContinuousBackups "
    "dynamodb:TagResource dynamodb:UntagResource dynamodb:ListTagsOfResource "
    "dynamodb:DescribeContributorInsights "
    "dynamodb:DescribeKinesisStreamingDestination dynamodb:DescribeTableReplicaAutoScaling "
    "dynamodb:GetResourcePolicy"
)
BUCKET_ACTIONS = (
    "s3:CreateBucket s3:GetBucketLocation s3:ListBucket s3:GetBucketAcl s3:GetBucketPolicy "
    "s3:PutBucketPolicy s3:DeleteBucketPolicy s3:GetBucketVersioning s3:PutBucketVersioning "
    "s3:GetBucketOwnershipControls s3:PutBucketOwnershipControls s3:GetBucketPublicAccessBlock "
    "s3:PutBucketPublicAccessBlock s3:GetBucketObjectLockConfiguration "
    "s3:PutBucketObjectLockConfiguration "
    "s3:GetBucketTagging s3:PutBucketTagging s3:GetEncryptionConfiguration "
    "s3:PutEncryptionConfiguration "
    "s3:GetLifecycleConfiguration s3:PutLifecycleConfiguration "
    "s3:GetReplicationConfiguration s3:PutReplicationConfiguration"
)
REPLICA_CONFIGURATION = "s3:GetReplicationConfiguration s3:PutReplicationConfiguration"
LOCK_CONFIGURATION = "s3:GetBucketObjectLockConfiguration s3:PutBucketObjectLockConfiguration"
LIFECYCLE_WRITE = "s3:PutLifecycleConfiguration"


def bucket_grants(
    bucket: Callable[[StorageKind], str], *, replicated: bool
) -> tuple[CertificationStatement, ...]:
    reserved = {LIFECYCLE_WRITE, *REPLICA_CONFIGURATION.split(), *LOCK_CONFIGURATION.split()}
    if not replicated:
        reserved.add("s3:ListBucket")
    common = " ".join(action for action in BUCKET_ACTIONS.split() if action not in reserved)
    protected = (
        f"{LOCK_CONFIGURATION} {REPLICA_CONFIGURATION}" if replicated else LOCK_CONFIGURATION
    )
    return (
        allow(common, [bucket(kind) for kind in StorageKind]),
        allow(LIFECYCLE_WRITE, [bucket(kind) for kind in (*REPLICA_KINDS, StorageKind.STAGING)]),
        allow(protected, [bucket(kind) for kind in REPLICA_KINDS]),
    )
