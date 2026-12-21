from contextlib import ExitStack
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from tests.integration.aws_acceptance import RESOURCE_PREFIX, _create_bucket, _delete_versions

OWNER = "0" * 12
BUCKET = f"{RESOURCE_PREFIX}-{OWNER}-{'a' * 16}"


def test_acceptance_bucket_enables_lock_and_removes_only_its_versions() -> None:
    client = Mock()
    client.head_bucket.side_effect = ClientError(
        {
            "ResponseMetadata": {
                "HTTPStatusCode": 404,
                "RequestId": "synthetic",
                "HostId": "synthetic",
                "HTTPHeaders": {},
                "RetryAttempts": 0,
            }
        },
        "HeadBucket",
    )
    version = {"Key": "synthetic", "VersionId": "first"}
    client.get_paginator.return_value.paginate.return_value = [{"Versions": [version]}]
    client.delete_objects.return_value = {}
    with ExitStack() as cleanup:
        _create_bucket(client, BUCKET, OWNER, cleanup)
    client.create_bucket.assert_called_once_with(Bucket=BUCKET, ObjectLockEnabledForBucket=True)
    client.delete_objects.assert_called_once_with(
        Bucket=BUCKET,
        ExpectedBucketOwner=OWNER,
        BypassGovernanceRetention=True,
        Delete={"Objects": [version], "Quiet": True},
    )


def test_acceptance_bucket_refuses_existing_name_before_registering_cleanup() -> None:
    client = Mock()
    with ExitStack() as cleanup, pytest.raises(ValueError, match="unused"):
        _create_bucket(client, BUCKET, OWNER, cleanup)
    client.create_bucket.assert_not_called()
    client.delete_bucket.assert_not_called()


def test_acceptance_cleanup_rejects_foreign_bucket() -> None:
    client = Mock()
    with pytest.raises(ValueError, match="disposable"):
        _delete_versions(client, BUCKET, "1" * 12, [{"Key": "synthetic", "VersionId": "first"}])
    client.delete_objects.assert_not_called()
