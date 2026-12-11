from typing import TYPE_CHECKING
from urllib.parse import urlencode

from botocore.exceptions import ClientError

from invoicing.adapters.s3.evidence_buckets import EvidenceBuckets
from invoicing.ports.objects.object_page import ObjectPage
from invoicing.ports.objects.object_ref import ObjectRef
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
        self._client.put_object_tagging(
            Bucket=self._buckets.select(reference.key),
            Key=reference.key,
            VersionId=reference.version_id,
            Tagging={"TagSet": [{"Key": name, "Value": value} for name, value in tags.items()]},
        )

    def _head(self, bucket: str, key: str) -> ObjectRef:
        item = self._client.head_object(Bucket=bucket, Key=key)
        return ObjectRef(key, _required_version(item.get("VersionId")))


def _required_version(version: str | None) -> str:
    if not version or version == "null":
        raise ValueError("Immutable evidence requires S3 versioning")
    return version
