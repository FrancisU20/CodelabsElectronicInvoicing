from infra.certification_boundaries import replica_storage
from infra.certification_execution import ROLE_METADATA
from infra.certification_grants import Grant, allow, document
from infra.certification_statement import CertificationStatement
from infra.foundation_actions import TABLE_ACTIONS, bucket_grants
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

KEY_METADATA = "kms:DescribeKey kms:GetKeyPolicy kms:GetKeyRotationStatus kms:ListResourceTags"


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
    return document(
        *bucket_grants(scope.bucket, replicated=True),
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
