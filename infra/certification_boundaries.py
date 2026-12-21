from infra.certification_grants import Grant, allow, document
from infra.certification_scope import (
    ENVIRONMENT,
    KEY_SCOPE,
    PREFIX,
    READER,
    READER_LIMIT,
    REPLICA_LIMIT,
    WORKER_LIMIT,
    CertificationScope,
)
from infra.certification_statement import CertificationStatement
from infra.foundation_scope import FoundationScope
from infra.replication import REPLICA_KINDS, REPLICA_WRITES
from infra.storage_kind import StorageKind

OBJECT_ACCESS = (
    "s3:GetObject s3:GetObjectVersion s3:GetObjectTagging s3:GetObjectVersionTagging "
    "s3:PutObject s3:PutObjectTagging s3:PutObjectVersionTagging "
    "s3:GetObjectRetention s3:PutObjectRetention"
)


def boundaries(scope: CertificationScope) -> dict[str, Grant]:
    return {
        WORKER_LIMIT: _workers(scope),
        READER_LIMIT: _reader(scope),
        REPLICA_LIMIT: _replication(scope),
    }


def _workers(scope: CertificationScope) -> Grant:
    table = scope.regional("dynamodb", f"table/{PREFIX}")
    buckets = [scope.bucket(kind) for kind in StorageKind if kind != StorageKind.CERTIFICATES]
    signer = scope.identity(f"role/{PREFIX}-signer")
    return document(
        allow(
            "dynamodb:GetItem dynamodb:PutItem dynamodb:Query dynamodb:UpdateItem "
            "dynamodb:DeleteItem dynamodb:ConditionCheckItem",
            [table, f"{table}/index/*"],
        ),
        allow(
            "dynamodb:DescribeStream dynamodb:GetRecords dynamodb:GetShardIterator",
            f"{table}/stream/*",
        ),
        allow("dynamodb:ListStreams", "*", {"StringEquals": {"aws:RequestedRegion": scope.region}}),
        allow("s3:ListBucket s3:ListBucketVersions", buckets),
        allow(OBJECT_ACCESS, [f"{bucket}/*" for bucket in buckets]),
        allow("s3:DeleteObjectVersion", scope.bucket(StorageKind.JOURNAL) + "/admissions/*"),
        allow("ssm:GetParameter", scope.regional("ssm", f"parameter/invoicing/{ENVIRONMENT}/*")),
        allow(
            "kms:Decrypt kms:Encrypt kms:GenerateDataKey",
            scope.key(),
            KEY_SCOPE,
        ),
        allow("lambda:InvokeFunction", scope.regional("lambda", f"function:{PREFIX}-*")),
        allow(
            "logs:CreateLogStream logs:PutLogEvents",
            scope.regional("logs", f"log-group:/aws/lambda/{PREFIX}-*:*"),
        ),
        allow(
            "sqs:ChangeMessageVisibility sqs:DeleteMessage sqs:GetQueueAttributes "
            "sqs:GetQueueUrl sqs:ReceiveMessage sqs:SendMessage",
            scope.regional("sqs", f"{PREFIX}-*"),
        ),
        allow(
            "sts:AssumeRole sts:TagSession",
            scope.identity(f"role/{READER}"),
            {"ArnEquals": {"aws:PrincipalArn": signer}},
        ),
    )


def _reader(scope: CertificationScope) -> Grant:
    issuer = "${aws:PrincipalTag/IssuerId}"
    version = "${aws:PrincipalTag/CertificateVersion}"
    path = f"CERTIFICATION/{issuer}/{version}.p12"
    parameter = f"parameter/invoicing/CERTIFICATION/certificates/{issuer}/{version}/password"
    return document(
        allow("s3:GetObject", f"{scope.bucket(StorageKind.CERTIFICATES)}/{path}"),
        allow("ssm:GetParameter", scope.regional("ssm", parameter)),
        allow("kms:Decrypt", scope.key(certificate=True), KEY_SCOPE),
    )


def _replication(scope: CertificationScope) -> Grant:
    return document(
        *replica_storage(scope),
        allow("kms:Decrypt", scope.key(), KEY_SCOPE),
        allow("kms:Encrypt kms:Decrypt", scope.targets.certification_key_arn),
    )


def replica_storage(scope: FoundationScope) -> tuple[CertificationStatement, ...]:
    source = [scope.bucket(kind) for kind in REPLICA_KINDS]
    destination = [scope.bucket(kind, replica=True) for kind in REPLICA_KINDS]
    return (
        allow("s3:GetReplicationConfiguration s3:ListBucket", source),
        allow(
            "s3:GetObjectVersionForReplication s3:GetObjectVersionTagging "
            "s3:GetObjectRetention s3:GetObjectLegalHold",
            [f"{bucket}/*" for bucket in source],
        ),
        allow("s3:GetBucketVersioning", destination),
        allow(" ".join(REPLICA_WRITES), [f"{bucket}/*" for bucket in destination]),
    )
