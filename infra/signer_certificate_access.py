from aws_cdk import Stack
from aws_cdk import aws_iam as iam
from constructs import Construct

from infra.certificate_access_target import CertificateAccessTarget
from invoicing.composition.dev_celcer import READER_NAME
from invoicing.ports.services.certificate_scope import password_path

ISSUER_TAG = "IssuerId"
ENVIRONMENT_TAG = "FiscalEnvironment"
VERSION_TAG = "CertificateVersion"
TAG_KEYS = [ISSUER_TAG, ENVIRONMENT_TAG, VERSION_TAG]


def create_certificate_access(scope: Construct, target: CertificateAccessTarget) -> iam.Role:
    conditions = {
        "ForAllValues:StringEquals": {"aws:TagKeys": TAG_KEYS},
        "StringEquals": {f"aws:RequestTag/{ENVIRONMENT_TAG}": target.environment},
        "Null": {f"aws:RequestTag/{tag}": "false" for tag in TAG_KEYS},
    }
    principal = iam.SessionTagsPrincipal(
        iam.ArnPrincipal(target.signer.role_arn).with_conditions(conditions)
    )
    reader = iam.Role(
        scope,
        "ScopedCertificateReader",
        assumed_by=principal,
        role_name=READER_NAME if target.isolated else None,
    )
    target.signer.add_to_principal_policy(
        iam.PolicyStatement(
            actions=["sts:AssumeRole", "sts:TagSession"], resources=[reader.role_arn]
        )
    )
    issuer = "${aws:PrincipalTag/IssuerId}"
    version = "${aws:PrincipalTag/CertificateVersion}"
    path = f"{target.environment}/{issuer}/{version}.p12"
    stack = Stack.of(scope)
    parameter = stack.format_arn(
        service="ssm",
        resource="parameter",
        resource_name=password_path(
            target.environment, issuer, version, isolated=target.isolated
        ).lstrip("/"),
    )
    _grant_scoped_read(reader, "s3:GetObject", target.certificates.arn_for_objects(path))
    _grant_scoped_read(reader, "ssm:GetParameter", parameter)
    _grant_decryption(reader, target, parameter, path)
    return reader


def _grant_scoped_read(reader: iam.Role, action: str, resource: str) -> None:
    reader.add_to_policy(iam.PolicyStatement(actions=[action], resources=[resource]))


def _grant_decryption(
    reader: iam.Role,
    target: CertificateAccessTarget,
    parameter: str,
    path: str,
) -> None:
    stack = Stack.of(reader)
    reader.add_to_policy(
        iam.PolicyStatement(
            actions=["kms:Decrypt"],
            resources=[target.object_key.key_arn],
            conditions={
                "StringEquals": {
                    "kms:ViaService": f"s3.{stack.region}.{stack.url_suffix}",
                    "kms:EncryptionContext:aws:s3:arn": target.certificates.arn_for_objects(path),
                }
            },
        )
    )
    reader.add_to_policy(
        iam.PolicyStatement(
            actions=["kms:Decrypt"],
            resources=[target.parameter_key.key_arn],
            conditions={
                "StringEquals": {
                    "kms:ViaService": f"ssm.{stack.region}.{stack.url_suffix}",
                    "kms:EncryptionContext:PARAMETER_ARN": parameter,
                }
            },
        )
    )
