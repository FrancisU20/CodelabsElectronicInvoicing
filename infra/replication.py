from typing import cast

from aws_cdk import Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_s3 as s3
from constructs import Construct

from infra.deployment_names import replication_role_name, storage_name
from infra.production_scope import ENVIRONMENT as PRODUCTION
from infra.replication_target import ReplicationTarget
from infra.storage_kind import StorageKind

REPLICA_KINDS = (StorageKind.JOURNAL, StorageKind.FISCAL)
REPLICA_WRITES = ("s3:ReplicateObject", "s3:ReplicateTags")


def create_replication_role(
    scope: Construct, evidence: ReplicationTarget, source_key: kms.IKey
) -> iam.Role:
    stack = Stack.of(scope)
    source_buckets = [
        f"arn:aws:s3:::{storage_name(evidence.environment, kind, stack.account, stack.region)}"
        for kind in REPLICA_KINDS
    ]
    destination_buckets = [evidence.bucket_arn(kind) for kind in REPLICA_KINDS]
    return iam.Role(
        scope,
        "EvidenceReplication",
        role_name=replication_role_name(evidence.environment),
        assumed_by=iam.ServicePrincipal("s3.amazonaws.com"),
        inline_policies={
            "ReplicateJournalAndFiscalEvidence": iam.PolicyDocument(
                statements=[
                    *_replication_statements(
                        source_buckets, destination_buckets, evidence.environment
                    ),
                    _kms_replication_policy(
                        source_key.key_arn, stack.region, source_buckets, ["kms:Decrypt"]
                    ),
                    _kms_replication_policy(
                        evidence.key_arn,
                        evidence.region,
                        destination_buckets,
                        ["kms:Encrypt", "kms:Decrypt"],
                    ),
                ]
            )
        },
    )


def attach_replication(
    bucket: s3.Bucket, role: iam.Role, evidence: ReplicationTarget, purpose: StorageKind
) -> None:
    bucket_resource = cast(s3.CfnBucket, bucket.node.default_child)
    bucket_resource.replication_configuration = s3.CfnBucket.ReplicationConfigurationProperty(
        role=role.role_arn,
        rules=[
            s3.CfnBucket.ReplicationRuleProperty(
                id="ReplicateAllVersions",
                priority=1,
                status="Enabled",
                filter=s3.CfnBucket.ReplicationRuleFilterProperty(prefix=""),
                delete_marker_replication=s3.CfnBucket.DeleteMarkerReplicationProperty(
                    status="Disabled"
                ),
                source_selection_criteria=s3.CfnBucket.SourceSelectionCriteriaProperty(
                    sse_kms_encrypted_objects=s3.CfnBucket.SseKmsEncryptedObjectsProperty(
                        status="Enabled"
                    )
                ),
                destination=s3.CfnBucket.ReplicationDestinationProperty(
                    bucket=evidence.bucket_arn(purpose),
                    account=evidence.account,
                    storage_class="STANDARD",
                    encryption_configuration=s3.CfnBucket.EncryptionConfigurationProperty(
                        replica_kms_key_id=evidence.key_arn
                    ),
                ),
            )
        ],
    )


def authorize_replication_destination(
    bucket: s3.Bucket, source_account: str, environment: str
) -> None:
    role_arn = f"arn:aws:iam::{source_account}:role/{replication_role_name(environment)}"
    identity = iam.AccountPrincipal(source_account).with_conditions(
        {"ArnEquals": {"aws:PrincipalArn": role_arn}}
    )
    bucket.add_to_resource_policy(
        iam.PolicyStatement(
            principals=[identity], actions=["s3:GetBucketVersioning"], resources=[bucket.bucket_arn]
        )
    )
    bucket.add_to_resource_policy(
        iam.PolicyStatement(
            principals=[identity],
            actions=list(REPLICA_WRITES),
            resources=[bucket.arn_for_objects("*")],
        )
    )


def authorize_replica_key(
    key: kms.Key, source_account: str, environment: str, bucket_arns: list[str]
) -> None:
    role_arn = f"arn:aws:iam::{source_account}:role/{replication_role_name(environment)}"
    key.add_to_resource_policy(
        iam.PolicyStatement(
            principals=[iam.AccountPrincipal(source_account)],
            actions=["kms:Encrypt", "kms:Decrypt"],
            resources=["*"],
            conditions={
                "ArnEquals": {"aws:PrincipalArn": role_arn},
                **_kms_conditions(Stack.of(key).region, bucket_arns),
            },
        )
    )


def replica_version_actions(environment: str) -> list[str]:
    actions = [
        "s3:GetObjectVersionForReplication",
        "s3:GetObjectVersionTagging",
        "s3:GetObjectRetention",
        "s3:GetObjectLegalHold",
    ]
    if environment == PRODUCTION:
        actions.append("s3:GetObjectVersionAcl")
    return actions


def _replication_statements(
    source_buckets: list[str], destination_buckets: list[str], environment: str
) -> list[iam.PolicyStatement]:
    return [
        iam.PolicyStatement(
            actions=["s3:GetReplicationConfiguration", "s3:ListBucket"],
            resources=source_buckets,
        ),
        iam.PolicyStatement(
            actions=replica_version_actions(environment),
            resources=[f"{bucket}/*" for bucket in source_buckets],
        ),
        iam.PolicyStatement(actions=["s3:GetBucketVersioning"], resources=destination_buckets),
        iam.PolicyStatement(
            actions=list(REPLICA_WRITES),
            resources=[f"{bucket}/*" for bucket in destination_buckets],
        ),
    ]


def _kms_replication_policy(
    key_arn: str, region: str, buckets: list[str], actions: list[str]
) -> iam.PolicyStatement:
    return iam.PolicyStatement(
        actions=actions, resources=[key_arn], conditions=_kms_conditions(region, buckets)
    )


def _kms_conditions(region: str, buckets: list[str]) -> dict[str, dict[str, str | list[str]]]:
    return {
        "StringEquals": {
            "kms:ViaService": f"s3.{region}.amazonaws.com",
            "kms:EncryptionContext:aws:s3:arn": buckets,
        }
    }
