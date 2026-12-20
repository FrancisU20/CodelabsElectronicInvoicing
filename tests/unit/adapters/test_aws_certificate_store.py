from unittest.mock import Mock

import pytest

from invoicing.adapters.signing.aws_certificate_store import AwsCertificateStore
from invoicing.adapters.signing.aws_enrollment import AwsEnrollment
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.ports.services.certificate_scope import CertificateScope
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@pytest.mark.arch("§9")
@pytest.mark.parametrize(
    "bucket", ["test-certs", "invoicing-dev-celcer-certs-111111111111-us-east-1"]
)
def test_certificate_store_does_not_accept_a_plaintext_parameter(
    monkeypatch: pytest.MonkeyPatch,
    bucket: str,
) -> None:
    scope = CertificateScope("issuer-test", FiscalEnvironment.CERTIFICATION, "v1")
    sts = Mock()
    sts.assume_role.return_value = {
        "Credentials": {
            "AccessKeyId": "fixture-access",
            "SecretAccessKey": "fixture-secret",
            "SessionToken": "fixture-token",
        }
    }
    session = Mock()
    session.client.return_value.get_parameter.return_value = {
        "Parameter": {"Type": "String", "Value": "fixture-pin"}
    }
    monkeypatch.setattr(
        "invoicing.adapters.signing.aws_certificate_store.Session", Mock(return_value=session)
    )
    store = AwsCertificateStore(
        sts, "arn:aws:iam::111111111111:role/test-reader", bucket, "us-east-1"
    )

    with pytest.raises(SigningError, match=SigningErrorCode.CERTIFICATE_NOT_ACTIVE):
        store.read(scope)

    session.client.assert_called_once_with("ssm")
    session.client.return_value.get_parameter.assert_called_once_with(
        Name=scope.password_parameter
        if bucket == "test-certs"
        else "/invoicing/dev-celcer/CERTIFICATION/certificates/issuer-test/v1/password",
        WithDecryption=True,
    )
    assert sts.assume_role.call_args.kwargs["Tags"] == [
        {"Key": "FiscalEnvironment", "Value": "CERTIFICATION"},
        {"Key": "IssuerId", "Value": "issuer-test"},
        {"Key": "CertificateVersion", "Value": "v1"},
    ]


@pytest.mark.arch("§1.1 §9")
def test_celcer_enrollment_uses_the_isolated_parameter() -> None:
    scope = CertificateScope("issuer-test", FiscalEnvironment.CERTIFICATION, "v1")
    bucket = "invoicing-dev-celcer-certs-111111111111-us-east-1"
    expected = "/invoicing/dev-celcer/CERTIFICATION/certificates/issuer-test/v1/password"
    session = Mock()
    enrollment = AwsEnrollment(session, bucket, "test-key", "test-signer")
    enrollment.password(scope, "fixture-pin")
    assert session.client.return_value.put_parameter.call_args.kwargs["Name"] == expected
