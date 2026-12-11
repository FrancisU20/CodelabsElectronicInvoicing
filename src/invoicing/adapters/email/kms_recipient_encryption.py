from base64 import b64decode, b64encode
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mypy_boto3_kms import KMSClient


class KmsRecipientEncryption:
    def __init__(self, client: "KMSClient", key_arn: str) -> None:
        if ":kms:" not in key_arn or ":key/" not in key_arn:
            raise ValueError("Recipient encryption requires a fixed KMS key ARN")
        self._client = client
        self._key = key_arn

    def seal(self, recipient: str, binding: str) -> str:
        output = self._client.encrypt(
            KeyId=self._key,
            Plaintext=recipient.encode(),
            EncryptionContext={"deliveryRequest": binding},
        )
        return b64encode(output["CiphertextBlob"]).decode("ascii")

    def open(self, sealed: str, binding: str) -> str:
        output = self._client.decrypt(
            KeyId=self._key,
            CiphertextBlob=b64decode(sealed, validate=True),
            EncryptionContext={"deliveryRequest": binding},
        )
        return output["Plaintext"].decode("utf-8")
