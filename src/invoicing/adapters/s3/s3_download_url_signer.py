from invoicing.adapters.s3.presign_client import PresignClient
from invoicing.ports.objects.object_ref import ObjectRef


class S3DownloadUrlSigner:
    def __init__(self, client: PresignClient, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    def sign(self, reference: ObjectRef, expires_in: int) -> str:
        return self._client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self._bucket,
                "Key": reference.key,
                "VersionId": reference.version_id,
                "ResponseCacheControl": "no-store",
            },
            ExpiresIn=expires_in,
        )
