from invoicing.adapters.s3.presign_client import PresignClient
from invoicing.ports.objects.upload_url_signer import IF_NONE_MATCH


class S3UploadUrlSigner:
    def __init__(self, client: PresignClient, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    def sign(self, key: str, expires_in: int) -> str:
        return self._client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self._bucket, "Key": key, "IfNoneMatch": IF_NONE_MATCH},
            ExpiresIn=expires_in,
        )
