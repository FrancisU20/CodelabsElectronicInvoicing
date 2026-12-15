from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from io import BufferedReader, RawIOBase
from typing import TYPE_CHECKING, cast
from urllib.parse import urlencode

from botocore.exceptions import BotoCoreError, ClientError

from invoicing.adapters.s3.evidence_buckets import EvidenceBuckets
from invoicing.application.admission.manifest_lines import manifest_lines
from invoicing.ports.objects.object_page import ObjectPage
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_unavailable import ObjectUnavailable
from invoicing.ports.objects.stored_object import StoredObject
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.write_conflict import WriteConflict

if TYPE_CHECKING:
    from collections.abc import Mapping

    from mypy_boto3_s3 import S3Client
    from mypy_boto3_s3.type_defs import (
        GetObjectRequestTypeDef,
        ListObjectsV2RequestTypeDef,
        PutObjectRequestTypeDef,
    )


class S3ObjectStore:
    def __init__(self, client: "S3Client", buckets: EvidenceBuckets) -> None:
        self._client = client
        self._buckets = buckets

    def put_if_absent(
        self, key: str, content: bytes, *, tags: "Mapping[str, str] | None" = None
    ) -> ObjectRef:
        request: PutObjectRequestTypeDef = {
            "Bucket": self._buckets.select(key),
            "Key": key,
            "Body": content,
            "IfNoneMatch": "*",
            "ChecksumAlgorithm": "SHA256",
        }
        if tags:
            request["Tagging"] = urlencode(tags)
        try:
            response = self._client.put_object(**request)
        except ClientError as error:
            match error.response["Error"].get("Code"):
                case "PreconditionFailed" | "412":
                    raise PreconditionFailed() from None
                case "ConditionalRequestConflict" | "409":
                    raise WriteConflict() from None
                case _:
                    raise
        return ObjectRef(key, _required_version(response.get("VersionId")))

    def get(self, key: str, *, version_id: str | None = None) -> StoredObject | None:
        bucket = self._buckets.select(key)
        request: GetObjectRequestTypeDef = {"Bucket": bucket, "Key": key}
        if version_id is not None:
            request["VersionId"] = version_id
        try:
            item = self._client.get_object(**request)
        except ClientError as error:
            if error.response["Error"].get("Code") in {"NoSuchKey", "NoSuchVersion", "404"}:
                return None
            raise
        with item["Body"] as stream:
            content = stream.read()
        version = _required_version(item.get("VersionId"))
        tags = self._client.get_object_tagging(Bucket=bucket, Key=key, VersionId=version)
        return StoredObject(
            ObjectRef(key, version), content, {tag["Key"]: tag["Value"] for tag in tags["TagSet"]}
        )

    def list_prefix(self, prefix: str, *, limit: int, cursor: str | None = None) -> ObjectPage:
        bucket = self._buckets.select(prefix)
        request: ListObjectsV2RequestTypeDef = {
            "Bucket": bucket,
            "Prefix": prefix,
            "MaxKeys": limit,
        }
        if cursor is not None:
            request["ContinuationToken"] = cursor
        listing = self._client.list_objects_v2(**request)
        return ObjectPage(
            tuple(self._head(bucket, entry["Key"]) for entry in listing.get("Contents", ())),
            listing.get("NextContinuationToken"),
        )

    def set_tags(self, reference: ObjectRef, tags: "Mapping[str, str]") -> None:
        try:
            self._client.put_object_tagging(
                Bucket=self._buckets.select(reference.key),
                Key=reference.key,
                VersionId=reference.version_id,
                Tagging={"TagSet": [{"Key": name, "Value": value} for name, value in tags.items()]},
            )
        except (ClientError, BotoCoreError):
            raise ObjectUnavailable() from None

    def extend_retention(self, reference: ObjectRef, until: datetime) -> None:
        bucket = self._buckets.select(reference.key)
        try:
            current = self._client.get_object_retention(
                Bucket=bucket,
                Key=reference.key,
                VersionId=reference.version_id,
            ).get("Retention", {})
            protected = current.get("RetainUntilDate")
            if current.get("Mode") != "GOVERNANCE" or protected is None:
                raise ObjectUnavailable()
            if protected >= until:
                return
            self._client.put_object_retention(
                Bucket=bucket,
                Key=reference.key,
                VersionId=reference.version_id,
                Retention={"Mode": "GOVERNANCE", "RetainUntilDate": until},
                ChecksumAlgorithm="SHA256",
            )
        except (ClientError, BotoCoreError):
            raise ObjectUnavailable() from None

    def size(self, reference: ObjectRef) -> int:
        with _manifest_access():
            metadata = self._client.head_object(
                Bucket=self._buckets.select(reference.key),
                Key=reference.key,
                VersionId=reference.version_id,
            )
            _check_version(reference, metadata.get("VersionId"))
            return metadata["ContentLength"]

    def lines(self, reference: ObjectRef, *, span: range | None = None) -> Iterator[str]:
        with _manifest_access():
            request: GetObjectRequestTypeDef = {
                "Bucket": self._buckets.select(reference.key),
                "Key": reference.key,
                "VersionId": reference.version_id,
            }
            if span is not None:
                request["Range"] = f"bytes={span.start}-{span.stop - 1}"
            download = self._client.get_object(**request)
            with BufferedReader(cast(RawIOBase, download["Body"])) as stream:
                _check_version(reference, download.get("VersionId"))
                if span is not None and download.get("ContentLength") != len(span):
                    raise ValueError("Unexpected manifest range")
                yield from manifest_lines(stream.readline)

    def copy_manifest(
        self, source: ObjectRef, destination: str, retain_until: datetime
    ) -> ObjectRef:
        with _manifest_access(copying=True):
            copied = self._client.copy_object(
                Bucket=self._buckets.select(destination),
                Key=destination,
                CopySource={
                    "Bucket": self._buckets.select(source.key),
                    "Key": source.key,
                    "VersionId": source.version_id,
                },
                MetadataDirective="REPLACE",
                ObjectLockMode="GOVERNANCE",
                ObjectLockRetainUntilDate=retain_until,
            )
            _check_version(source, copied.get("CopySourceVersionId"))
            return ObjectRef(destination, _required_version(copied.get("VersionId")))

    def _head(self, bucket: str, key: str) -> ObjectRef:
        item = self._client.head_object(Bucket=bucket, Key=key)
        return ObjectRef(key, _required_version(item.get("VersionId")))


def _required_version(version: str | None) -> str:
    if not version or version == "null":
        raise ValueError("Immutable evidence requires S3 versioning")
    return version


def _check_version(reference: ObjectRef, version: str | None) -> None:
    if _required_version(version) != reference.version_id:
        raise ValueError("Object version mismatch")


@contextmanager
def _manifest_access(*, copying: bool = False) -> Iterator[None]:
    try:
        yield
    except ClientError as error:
        if not copying and error.response["Error"].get("Code") in {
            "400",
            "403",
            "404",
            "405",
            "AccessDenied",
            "NoSuchVersion",
            "NoSuchKey",
            "InvalidArgument",
            "MethodNotAllowed",
        }:
            raise ValueError("Inaccessible manifest") from None
        raise ObjectUnavailable() from None
    except BotoCoreError:
        raise ObjectUnavailable() from None
