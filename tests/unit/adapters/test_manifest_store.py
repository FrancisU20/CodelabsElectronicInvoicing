from datetime import UTC, datetime
from io import BytesIO
from unittest.mock import Mock, call, patch

import pytest
from botocore.exceptions import ClientError
from botocore.response import StreamingBody

from invoicing.adapters.s3.evidence_buckets import EvidenceBuckets
from invoicing.adapters.s3.s3_object_store import S3ObjectStore
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_unavailable import ObjectUnavailable
from invoicing.ports.objects.object_version import ObjectVersion

pytestmark = pytest.mark.arch("§4.1 §7.5")
SOURCE = ObjectRef("staging/upload", "original")
TARGET = ObjectRef("manifests/copy", "immutable")
BUCKETS = EvidenceBuckets("journal", "fiscal", "uploads")
UNTIL = datetime(2026, 1, 2, tzinfo=UTC)


def test_copy_manifest_pins_both_versions_with_governance_and_replaces_upload_metadata() -> None:
    client = Mock()
    client.head_object.return_value = {"ContentLength": 4, "VersionId": SOURCE.version_id}
    client.copy_object.return_value = {
        "CopySourceVersionId": SOURCE.version_id,
        "VersionId": TARGET.version_id,
    }
    store = S3ObjectStore(client, BUCKETS)
    assert store.size(SOURCE) == 4
    client.head_object.assert_called_once_with(
        Bucket="uploads", Key=SOURCE.key, VersionId=SOURCE.version_id
    )
    assert store.copy_manifest(SOURCE, TARGET.key, UNTIL) == TARGET
    client.copy_object.assert_called_once_with(
        Bucket="journal",
        Key=TARGET.key,
        CopySource={"Bucket": "uploads", "Key": SOURCE.key, "VersionId": SOURCE.version_id},
        MetadataDirective="REPLACE",
        ObjectLockMode="GOVERNANCE",
        ObjectLockRetainUntilDate=UNTIL,
    )


@pytest.mark.parametrize("operation", ["head_object", "get_object", "copy_object"])
def test_manifest_version_mismatch_is_rejected(operation: str) -> None:
    client = Mock()
    getattr(client, operation).return_value = {
        "VersionId": "wrong",
        "CopySourceVersionId": "wrong",
        "ContentLength": 0,
        "Body": StreamingBody(BytesIO(), 0),
    }
    store = S3ObjectStore(client, BUCKETS)
    with pytest.raises(ValueError):
        match operation:
            case "head_object":
                store.size(SOURCE)
            case "copy_object":
                store.copy_manifest(SOURCE, TARGET.key, UNTIL)
            case _:
                tuple(store.lines(SOURCE))


def test_lines_streams_versioned_utf8_and_detects_partial_download() -> None:
    client = Mock()
    content = "ñ\r\n{}\n".encode()
    body = StreamingBody(BytesIO(content), len(content))
    client.get_object.return_value = {"VersionId": TARGET.version_id, "Body": body}
    store = S3ObjectStore(client, BUCKETS)
    assert tuple(store.lines(TARGET)) == ("ñ\r\n", "{}\n")
    client.get_object.assert_called_once_with(
        Bucket="journal", Key=TARGET.key, VersionId=TARGET.version_id
    )
    client.get_object.return_value["Body"] = StreamingBody(BytesIO(content), len(content) + 1)
    with pytest.raises(ObjectUnavailable):
        tuple(store.lines(TARGET))


@pytest.mark.parametrize(
    "code,exception",
    [("400", ValueError), ("403", ValueError), ("404", ValueError), ("500", ObjectUnavailable)],
)
def test_size_distinguishes_inaccessible_version_from_storage_failure(
    code: str, exception: type[Exception]
) -> None:
    client = Mock()
    client.head_object.side_effect = ClientError({"Error": {"Code": code}}, "HeadObject")
    with pytest.raises(exception):
        S3ObjectStore(client, BUCKETS).size(SOURCE)


def test_missing_staging_configuration_fails_closed_without_access() -> None:
    client = Mock()
    with pytest.raises(ObjectUnavailable):
        S3ObjectStore(client, EvidenceBuckets("journal", "fiscal")).size(SOURCE)
    client.head_object.assert_not_called()


def test_manifest_copy_denied_is_a_storage_failure() -> None:
    client = Mock()
    client.copy_object.side_effect = ClientError({"Error": {"Code": "AccessDenied"}}, "CopyObject")
    with pytest.raises(ObjectUnavailable):
        S3ObjectStore(client, BUCKETS).copy_manifest(SOURCE, TARGET.key, UNTIL)


def test_extend_retention_guards_version_without_governance_bypass_or_shortening() -> None:
    client = Mock()
    store = S3ObjectStore(client, BUCKETS)
    client.get_object_retention.return_value = {
        "Retention": {"Mode": "GOVERNANCE", "RetainUntilDate": UNTIL}
    }
    assert store.extend_retention(TARGET, UNTIL) is False
    client.get_object_retention.assert_called_once_with(
        Bucket="journal", Key=TARGET.key, VersionId=TARGET.version_id
    )
    client.put_object_retention.assert_not_called()
    later = UNTIL.replace(month=3)
    assert store.extend_retention(TARGET, later) is True
    client.put_object_retention.assert_called_once_with(
        Bucket="journal",
        Key=TARGET.key,
        VersionId=TARGET.version_id,
        Retention={"Mode": "GOVERNANCE", "RetainUntilDate": later},
        ChecksumAlgorithm="SHA256",
    )


@pytest.mark.parametrize("operation", ["get_object_retention", "put_object_retention"])
def test_manifest_protection_errors_become_unavailable(operation: str) -> None:
    client = Mock()
    store = S3ObjectStore(client, BUCKETS)
    client.get_object_retention.return_value = {
        "Retention": {"Mode": "GOVERNANCE", "RetainUntilDate": UNTIL}
    }
    getattr(client, operation).side_effect = ClientError(
        {"Error": {"Code": "AccessDenied"}}, operation
    )
    with pytest.raises(ObjectUnavailable):
        store.extend_retention(TARGET, UNTIL.replace(month=3))


def test_manifest_stream_limits_bytes_before_decoding_or_reading_the_whole_line() -> None:
    client = Mock()
    limit = 1024 * 1024
    content = "ñ".encode() * limit
    stream = StreamingBody(BytesIO(content), len(content))
    client.get_object.return_value = {"VersionId": SOURCE.version_id, "Body": stream}
    with (
        patch.object(stream, "readinto", wraps=stream.readinto) as read,
        pytest.raises(ValueError, match="byte limit"),
    ):
        tuple(S3ObjectStore(client, BUCKETS).lines(SOURCE))
    assert sum(len(call.args[0]) for call in read.call_args_list) < len(content)


def test_pinned_manifest_span_reads_only_the_selected_utf8_row() -> None:
    client = Mock()
    content = "ñ".encode()
    client.get_object.return_value = {
        "VersionId": TARGET.version_id,
        "ContentLength": len(content),
        "Body": StreamingBody(BytesIO(content), len(content)),
    }
    store = S3ObjectStore(client, BUCKETS)
    assert tuple(store.lines(TARGET, span=range(57, 59))) == ("ñ",)
    client.get_object.assert_called_once_with(
        Bucket="journal", Key=TARGET.key, VersionId=TARGET.version_id, Range="bytes=57-58"
    )


def test_manifest_range_rejects_a_short_response() -> None:
    client = Mock()
    client.get_object.return_value = {
        "VersionId": TARGET.version_id,
        "ContentLength": 3,
        "Body": StreamingBody(BytesIO(b"{}\n"), 3),
    }
    store = S3ObjectStore(client, BUCKETS)
    with pytest.raises(ValueError, match="Unexpected manifest range"):
        tuple(store.lines(TARGET, span=range(10, 14)))


def test_versions_resumes_admissions_and_follows_both_pagination_markers() -> None:
    client = Mock()
    prefix = "admissions/CERTIFICATION/"
    cursor = prefix + "previous"
    key = prefix + "fixture/anchor.json"
    entry = {"Key": key, "LastModified": UNTIL}
    client.list_object_versions.side_effect = (
        {
            "IsTruncated": True,
            "NextKeyMarker": key,
            "NextVersionIdMarker": "newer",
            "Versions": [{**entry, "VersionId": "newer"}],
        },
        {"IsTruncated": False, "Versions": [{**entry, "VersionId": "older"}]},
    )

    versions = tuple(S3ObjectStore(client, BUCKETS).versions(prefix, after=cursor))

    assert versions == (
        ObjectVersion(ObjectRef(key, "newer"), UNTIL),
        ObjectVersion(ObjectRef(key, "older"), UNTIL),
    )
    assert client.list_object_versions.call_args_list == [
        call(Bucket="journal", Prefix=prefix, KeyMarker=cursor),
        call(Bucket="journal", Prefix=prefix, KeyMarker=key, VersionIdMarker="newer"),
    ]
