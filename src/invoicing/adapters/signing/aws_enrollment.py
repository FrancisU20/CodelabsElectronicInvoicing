import json
from typing import TYPE_CHECKING

from invoicing.domain.hashing.canonical_json import canonical_json_bytes
from invoicing.ports.services.certificate_scope import CertificateScope

if TYPE_CHECKING:
    from boto3.session import Session


class AwsEnrollment:
    def __init__(self, session: "Session", bucket: str, key: str, signer: str) -> None:
        self._objects = session.client("s3")
        self._parameters = session.client("ssm")
        self._functions = session.client("lambda")
        self._bucket = bucket
        self._key = key
        self._signer = signer

    def upload(self, scope: CertificateScope, content: bytes) -> None:
        self._objects.put_object(
            Bucket=self._bucket,
            Key=scope.object_key,
            Body=content,
            IfNoneMatch="*",
            ServerSideEncryption="aws:kms",
            SSEKMSKeyId=self._key,
            ChecksumAlgorithm="SHA256",
        )

    def password(self, scope: CertificateScope, password: str) -> None:
        self._parameters.put_parameter(
            Name=scope.password_for_bucket(self._bucket),
            Value=password,
            Type="SecureString",
            Tier="Standard",
            KeyId=self._key,
            Overwrite=False,
        )

    def confirm(self, scope: CertificateScope, fingerprint: str) -> None:
        reply = self._functions.invoke(
            FunctionName=self._signer,
            InvocationType="RequestResponse",
            Payload=canonical_json_bytes(
                {
                    "confirmVersion": scope.version,
                    "issuerId": scope.issuer_id,
                    "fingerprint": fingerprint,
                }
            ),
        )
        with reply["Payload"] as stream:
            if (
                reply.get("FunctionError")
                or reply["StatusCode"] != 200
                or json.loads(stream.read()) != {"confirmed": True}
            ):
                raise ValueError("Enrollment verification failed")
