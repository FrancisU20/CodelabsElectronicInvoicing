from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from os import environ
from re import fullmatch
from threading import Event
from time import monotonic
from typing import TYPE_CHECKING
from uuid import uuid4

from boto3 import Session
from botocore.exceptions import ClientError

from invoicing.adapters.dynamodb.dynamo_state_store import DUE_INDEX, DynamoStateStore
from invoicing.adapters.s3.evidence_buckets import EvidenceBuckets
from invoicing.adapters.s3.s3_object_store import S3ObjectStore
from tests.integration.acceptance_stores import AcceptanceStores

if TYPE_CHECKING:
    from mypy_boto3_dynamodb import DynamoDBClient
    from mypy_boto3_s3 import S3Client
    from mypy_boto3_s3.type_defs import ObjectIdentifierTypeDef

DEV_PROFILE = "codelabs-invoicing-dev"
DEV_REGION = "us-east-1"
RESOURCE_PREFIX = "invoicing-t212"


def dev_session() -> Session:
    expected = environ.get("INVOICING_DEV_ACCEPTANCE_ACCOUNT", "")
    if len(expected) != 12 or not expected.isdecimal():
        raise ValueError("Set INVOICING_DEV_ACCEPTANCE_ACCOUNT to the dev account from inventory")
    session = Session(profile_name=DEV_PROFILE, region_name=DEV_REGION)
    if session.client("sts").get_caller_identity()["Account"] != expected:
        raise ValueError("The dev SSO profile does not match the acceptance account")
    return session


@contextmanager
def isolated_stores(session: Session) -> Iterator[AcceptanceStores]:
    account = session.client("sts").get_caller_identity()["Account"]
    dynamo, s3 = session.client("dynamodb"), session.client("s3")
    resource = f"{RESOURCE_PREFIX}-{account}-{uuid4().hex[:16]}"
    with ExitStack() as cleanup:
        _create_table(dynamo, resource)
        cleanup.callback(_remove_table, dynamo, resource)
        _create_bucket(s3, resource, account, cleanup)
        _await_table(dynamo, resource)
        _await_bucket_versions(s3, resource, account)
        yield AcceptanceStores(
            DynamoStateStore(dynamo, resource),
            S3ObjectStore(s3, EvidenceBuckets(resource, resource)),
        )


def _create_table(client: "DynamoDBClient", table: str) -> None:
    client.create_table(
        TableName=table,
        AttributeDefinitions=[
            {"AttributeName": "PK", "AttributeType": "S"},
            {"AttributeName": "SK", "AttributeType": "S"},
            {"AttributeName": "dueShard", "AttributeType": "S"},
            {"AttributeName": "dueAt", "AttributeType": "N"},
        ],
        KeySchema=[
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": DUE_INDEX,
                "KeySchema": [
                    {"AttributeName": "dueShard", "KeyType": "HASH"},
                    {"AttributeName": "dueAt", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "KEYS_ONLY"},
            }
        ],
        BillingMode="PAY_PER_REQUEST",
        Tags=[{"Key": "Purpose", "Value": RESOURCE_PREFIX}],
    )


def _create_bucket(client: "S3Client", name: str, account: str, cleanup: ExitStack) -> None:
    _require_disposable(name, account)
    try:
        client.head_bucket(Bucket=name)
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
            raise
    else:
        raise ValueError("Expected an unused acceptance bucket")
    client.create_bucket(Bucket=name, ObjectLockEnabledForBucket=True)
    cleanup.callback(_remove_bucket, client, name, account)
    client.put_public_access_block(
        Bucket=name,
        ExpectedBucketOwner=account,
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        },
    )
    client.put_bucket_versioning(
        Bucket=name, ExpectedBucketOwner=account, VersioningConfiguration={"Status": "Enabled"}
    )


def _await_table(client: "DynamoDBClient", name: str) -> None:
    client.get_waiter("table_exists").wait(
        TableName=name, WaiterConfig={"Delay": 1, "MaxAttempts": 60}
    )


def _await_bucket_versions(client: "S3Client", name: str, account: str) -> None:
    probe = "t212/versioning-probe"

    def wait(deadline: float) -> None:
        saved = client.put_object(
            Bucket=name, Key=probe, Body=b"versioning probe", ExpectedBucketOwner=account
        )
        version = saved.get("VersionId")
        if version and version != "null" and _version_exists(client, name, probe, version):
            return
        if monotonic() >= deadline:
            raise TimeoutError("The disposable bucket did not make a versioned object available")
        Event().wait(1)
        wait(deadline)

    wait(monotonic() + 120)


def _version_exists(client: "S3Client", name: str, key: str, version: str) -> bool:
    try:
        found = client.head_object(Bucket=name, Key=key, VersionId=version)
    except ClientError as error:
        if error.response["Error"]["Code"] in {"404", "NoSuchVersion", "NoSuchKey"}:
            return False
        raise
    return found.get("VersionId") == version


def _remove_table(client: "DynamoDBClient", name: str) -> None:
    _await_table(client, name)
    client.delete_table(TableName=name)
    client.get_waiter("table_not_exists").wait(
        TableName=name, WaiterConfig={"Delay": 1, "MaxAttempts": 60}
    )


def _remove_bucket(client: "S3Client", name: str, account: str) -> None:
    _require_disposable(name, account)
    pages = client.get_paginator("list_object_versions").paginate(
        Bucket=name, ExpectedBucketOwner=account
    )
    tuple(
        map(
            lambda page: _delete_versions(
                client,
                name,
                account,
                [
                    {"Key": entry["Key"], "VersionId": entry["VersionId"]}
                    for entry in (*page.get("Versions", ()), *page.get("DeleteMarkers", ()))
                ],
            ),
            pages,
        )
    )
    client.delete_bucket(Bucket=name, ExpectedBucketOwner=account)


def _delete_versions(
    client: "S3Client", name: str, account: str, versions: "list[ObjectIdentifierTypeDef]"
) -> None:
    _require_disposable(name, account)
    if versions:
        deletion = client.delete_objects(
            Bucket=name,
            ExpectedBucketOwner=account,
            BypassGovernanceRetention=True,
            Delete={"Objects": versions, "Quiet": True},
        )
        if deletion.get("Errors"):
            raise RuntimeError("Could not remove all versions from the disposable bucket")


def _require_disposable(name: str, account: str) -> None:
    if not fullmatch("[0-9]{12}", account) or not fullmatch(
        rf"{RESOURCE_PREFIX}-{account}-[0-9a-f]{{16}}", name
    ):
        raise ValueError("Expected a disposable acceptance bucket")
