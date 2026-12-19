from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from io import BufferedReader, RawIOBase
from typing import TYPE_CHECKING, cast
from urllib.parse import urlencode

from botocore.exceptions import BotoCoreError, ClientError

from invoicing.adapters.s3.evidence_buckets import EvidenceBuckets
from invoicing.application.admission.manifest_lines import manifest_lines
from invoicing.ports.objects.listing_view import ListingView
from invoicing.ports.objects.object_page import ObjectPage
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_unavailable import ObjectUnavailable
from invoicing.ports.objects.object_version import ObjectVersion
from invoicing.ports.objects.stored_object import StoredObject
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.write_conflict import WriteConflict

if TYPE_CHECKING:
    from collections.abc import Mapping

    from mypy_boto3_s3 import S3Client
    from mypy_boto3_s3.type_defs import (
        GetObjectRequestTypeDef,
        ListObjectsV2RequestTypeDef,
        ListObjectVersionsOutputTypeDef,
        ListObjectVersionsRequestTypeDef,
        PutObjectRequestTypeDef,
    )


class S3ObjectStore:
    def __init__(self, client: "S3Client", buckets: EvidenceBuckets) -> None:
        self._client = client
        self._buckets = buckets

    def put_if_absent(
        self,
        key: str,
        content: bytes,
        *,
        tags: "Mapping[str, str] | None" = None,
        retain_until: datetime | None = None,
    ) -> ObjectRef:
        request = self._request(key, content)
        request["IfNoneMatch"] = "*"
        if retain_until is not None:
            request["ObjectLockMode"] = "GOVERNANCE"
            request["ObjectLockRetainUntilDate"] = retain_until
        if tags:
            request["Tagging"] = urlencode(tags)
        return self._put(request)

    def put_if_match(self, key: str, content: bytes, etag: str) -> ObjectRef:
        if not etag or etag == "*":
            raise ValueError("Expected a specific entity tag")
        request = self._request(key, content)
        request["IfMatch"] = etag
        return self._put(request)

    def _request(self, key: str, content: bytes) -> "PutObjectRequestTypeDef":
        return {
            "Bucket": self._buckets.select(key),
            "Key": key,
            "Body": content,
            "ChecksumAlgorithm": "SHA256",
        }

    def _put(self, request: "PutObjectRequestTypeDef") -> ObjectRef:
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
        return ObjectRef(request["Key"], _required_version(response.get("VersionId")))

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
        if key.startswith("restores/") or key.endswith("/decision.json"):
            return StoredObject(ObjectRef(key, version), content, etag=item.get("ETag"))
        tags = self._client.get_object_tagging(Bucket=bucket, Key=key, VersionId=version)
        return StoredObject(
            ObjectRef(key, version),
            content,
            {tag["Key"]: tag["Value"] for tag in tags["TagSet"]},
            item.get("ETag"),
        )

    def list_prefix(
        self,
        prefix: str,
        *,
        limit: int,
        cursor: str | None = None,
        view: ListingView = ListingView.REFERENCES,
    ) -> ObjectPage:
        bucket = self._buckets.select(prefix)
        request: ListObjectsV2RequestTypeDef = {
            "Bucket": bucket,
            "Prefix": prefix,
            "MaxKeys": limit,
        }
        if cursor is not None:
            request["ContinuationToken"] = cursor
        if view == ListingView.PREFIXES:
            request["Delimiter"] = "/"
        listing = self._client.list_objects_v2(**request)
        if listing.get("IsTruncated") and not listing.get("NextContinuationToken"):
            raise ValueError("Incomplete listing")
        entries = listing.get("Contents", ())
        return ObjectPage(
            ()
            if view != ListingView.REFERENCES
            else tuple(self._head(bucket, entry["Key"]) for entry in entries),
            listing.get("NextContinuationToken"),
            tuple(entry["Prefix"] for entry in listing.get("CommonPrefixes", ())),
            {entry["Key"]: entry["LastModified"] for entry in entries}
            if view == ListingView.MODIFIED
            else {},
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

    def versions(self, prefix: str, after: str = "") -> Iterator[ObjectVersion]:
        request: ListObjectVersionsRequestTypeDef = {
            "Bucket": self._buckets.select(prefix),
            "Prefix": prefix,
        }
        if after:
            request["KeyMarker"] = after
        exhausted = False

        def read_page() -> "ListObjectVersionsOutputTypeDef | None":
            nonlocal exhausted
            if exhausted:
                return None
            listing = self._client.list_object_versions(**request)
            exhausted = not listing["IsTruncated"]
            if not exhausted:
                request["KeyMarker"] = listing["NextKeyMarker"]
                request["VersionIdMarker"] = listing["NextVersionIdMarker"]
            return listing

        pages = iter(read_page, None)
        return (
            ObjectVersion(ObjectRef(entry["Key"], entry["VersionId"]), entry["LastModified"])
            for page in pages
            for entry in page.get("Versions", [])
        )

    def protected_until(self, reference: ObjectRef) -> datetime | None:
        try:
            retention = self._client.get_object_retention(
                Bucket=self._buckets.select(reference.key),
                Key=reference.key,
                VersionId=reference.version_id,
            ).get("Retention", {})
        except ClientError as error:
            if error.response["Error"].get("Code") == "NoSuchObjectLockConfiguration":
                return None
            raise
        if retention and retention.get("Mode") != "GOVERNANCE":
            raise ObjectUnavailable()
        return retention.get("RetainUntilDate")

    def delete_version(self, reference: ObjectRef) -> None:
        self._client.delete_object(
            Bucket=self._buckets.select(reference.key),
            Key=reference.key,
            VersionId=reference.version_id,
        )

    def extend_retention(self, reference: ObjectRef, until: datetime) -> bool:
        bucket = self._buckets.select(reference.key)
        try:
            protected = self.protected_until(reference)
            if protected is None and not reference.key.startswith("admissions/"):
                raise ObjectUnavailable()
            if protected is not None and protected >= until:
                return False
            self._client.put_object_retention(
                Bucket=bucket,
                Key=reference.key,
                VersionId=reference.version_id,
                Retention={"Mode": "GOVERNANCE", "RetainUntilDate": until},
                ChecksumAlgorithm="SHA256",
            )
            return True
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
