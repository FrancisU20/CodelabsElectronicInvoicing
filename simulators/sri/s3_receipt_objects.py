from typing import TYPE_CHECKING

from botocore.exceptions import ClientError

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


class S3ReceiptObjects:
    def __init__(self, client: "S3Client", bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    def put(self, key: str, content: bytes) -> str:
        try:
            response = self._client.put_object(
                Bucket=self._bucket, Key=key, Body=content, IfNoneMatch="*"
            )
            version = response.get("VersionId")
        except ClientError as error:
            if error.response["Error"].get("Code") not in {"PreconditionFailed", "412"}:
                raise
            version = self._client.head_object(Bucket=self._bucket, Key=key).get("VersionId")
        if not version or version == "null":
            raise RuntimeError("Simulator receipt requires a versioned bucket")
        return version

    def get(self, key: str, version: str) -> bytes | None:
        try:
            item = self._client.get_object(Bucket=self._bucket, Key=key, VersionId=version)
        except ClientError as error:
            if error.response["Error"].get("Code") in {"NoSuchKey", "NoSuchVersion", "404"}:
                return None
            raise
        with item["Body"] as stream:
            return stream.read() if item.get("VersionId") == version else None
