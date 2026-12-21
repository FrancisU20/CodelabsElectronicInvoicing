from infra.certification_boundaries import replica_storage
from infra.certification_execution import BUCKET_ACTIONS, ROLE_METADATA, TABLE_ACTIONS
from infra.certification_grants import Grant, allow, document
from infra.certification_statement import CertificationStatement
from infra.production_scope import (
    CERTIFICATE_PURPOSE,
    DATA_PURPOSE,
    PREFIX,
    PURPOSE_TAG,
    REPLICA_LIMIT,
    REPLICATION,
    SCOPE_TAG,
    ProductionScope,
)
from infra.replication import REPLICA_KINDS
from infra.storage_kind import StorageKind

KEY_METADATA = "kms:DescribeKey kms:GetKeyPolicy kms:GetKeyRotationStatus kms:ListResourceTags"
REPLICA_CONFIGURATION = "s3:GetReplicationConfiguration s3:PutReplicationConfiguration"
LOCK_CONFIGURATION = "s3:GetBucketObjectLockConfiguration s3:PutBucketObjectLockConfiguration"
LIFECYCLE_WRITE = "s3:PutLifecycleConfiguration"


def key_access(scope: ProductionScope, *, importing: bool) -> Grant:
    actions = KEY_METADATA + " kms:TagResource" if importing else KEY_METADATA
    return document(
        *(
            allow(
                actions,
                resource,
                {
                    "StringEquals": {
                        f"aws:ResourceTag/{SCOPE_TAG}": PREFIX,
                        f"aws:ResourceTag/{PURPOSE_TAG}": purpose,
                    }
                },
            )
            for resource, purpose in (
                (scope.key(), DATA_PURPOSE),
                (scope.key(certificate=True), CERTIFICATE_PURPOSE),
            )
        )
    )


def foundation_access(scope: ProductionScope) -> Grant:
    reserved = {LIFECYCLE_WRITE, *REPLICA_CONFIGURATION.split(), *LOCK_CONFIGURATION.split()}
    common = " ".join(action for action in BUCKET_ACTIONS.split() if action not in reserved)
    return document(
        allow(common, [scope.bucket(kind) for kind in StorageKind]),
        allow(
            LIFECYCLE_WRITE, [scope.bucket(kind) for kind in (*REPLICA_KINDS, StorageKind.STAGING)]
        ),
        allow(
            f"{LOCK_CONFIGURATION} {REPLICA_CONFIGURATION}",
            [scope.bucket(kind) for kind in REPLICA_KINDS],
        ),
        allow(TABLE_ACTIONS, scope.regional("dynamodb", f"table/{PREFIX}")),
        *key_access(scope, importing=False)["Statement"],
    )


def foundation_identities(scope: ProductionScope) -> Grant:
    replica = scope.identity(f"role/{REPLICATION}")
    boundary = scope.identity(f"policy/{REPLICA_LIMIT}")
    return document(
        allow(ROLE_METADATA, replica),
        allow(
            "iam:CreateRole iam:PutRolePolicy iam:DeleteRolePolicy iam:DeleteRole",
            replica,
            {"ArnEquals": {"iam:PermissionsBoundary": boundary}},
        ),
        allow(
            "iam:PassRole", replica, {"StringEquals": {"iam:PassedToService": "s3.amazonaws.com"}}
        ),
        allow(
            "iam:CreatePolicy iam:GetPolicy iam:GetPolicyVersion iam:ListPolicyVersions "
            "iam:ListEntitiesForPolicy iam:ListPolicyTags iam:TagPolicy iam:DeletePolicy",
            scope.identity(f"policy/{scope.stack_name}-RestoreInventoryAccess*"),
        ),
    )


def _replication_key(
    scope: ProductionScope, *, destination: bool
) -> tuple[CertificationStatement, ...]:
    region = scope.targets.evidence_region if destination else scope.region
    resource = scope.targets.production_key_arn if destination else scope.key()
    actions = "kms:Encrypt kms:Decrypt" if destination else "kms:Decrypt"
    return tuple(
        allow(
            actions,
            resource,
            {
                "StringEquals": {
                    "kms:ViaService": f"s3.{region}.amazonaws.com",
                    "kms:EncryptionContext:aws:s3:arn": scope.bucket(kind, replica=destination),
                }
            },
        )
        for kind in REPLICA_KINDS
    )


def replication_limit(scope: ProductionScope) -> Grant:
    return document(
        *replica_storage(scope),
        *_replication_key(scope, destination=False),
        *_replication_key(scope, destination=True),
    )
