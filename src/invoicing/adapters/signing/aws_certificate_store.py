from typing import TYPE_CHECKING

from boto3.session import Session
from botocore.exceptions import BotoCoreError, ClientError

from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.ports.services.certificate_material import CertificateMaterial
from invoicing.ports.services.certificate_scope import CertificateScope

if TYPE_CHECKING:
    from mypy_boto3_sts import STSClient


class AwsCertificateStore:
    def __init__(self, sts: "STSClient", role_arn: str, bucket: str, region: str) -> None:
        self._sts = sts
        self._role = role_arn
        self._bucket = bucket
        self._region = region

    def read(self, scope: CertificateScope) -> CertificateMaterial:
        try:
            session = self._session(scope)
            parameter = session.client("ssm").get_parameter(
                Name=scope.password_for_bucket(self._bucket),
                WithDecryption=True,
            )
            retrieved = parameter["Parameter"]
            if retrieved["Type"] != "SecureString":
                raise SigningError(SigningErrorCode.CERTIFICATE_NOT_ACTIVE)
            password = retrieved["Value"].encode("utf-8")
            stored = session.client("s3").get_object(Bucket=self._bucket, Key=scope.object_key)
            with stored["Body"] as stream:
                pkcs12 = stream.read()
        except BotoCoreError:
            raise SigningError(SigningErrorCode.SIGNER_UNAVAILABLE) from None
        except (ClientError, KeyError):
            raise SigningError(SigningErrorCode.CERTIFICATE_NOT_ACTIVE) from None
        return CertificateMaterial(pkcs12, password)

    def _session(self, scope: CertificateScope) -> Session:
        access = self._sts.assume_role(
            RoleArn=self._role,
            RoleSessionName="invoice-certificate",
            DurationSeconds=900,
            Tags=[{"Key": name, "Value": value} for name, value in scope.session_tags.items()],
        )["Credentials"]
        return Session(
            aws_access_key_id=access["AccessKeyId"],
            aws_secret_access_key=access["SecretAccessKey"],
            aws_session_token=access["SessionToken"],
            region_name=self._region,
        )
