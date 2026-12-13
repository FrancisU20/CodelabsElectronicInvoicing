import json

import pytest
from aws_cdk import App, Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_s3 as s3
from aws_cdk.assertions import Match, Template

from infra.certificate_access_target import CertificateAccessTarget
from infra.signer_certificate_access import create_certificate_access
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@pytest.mark.arch("P-07")
def test_certificate_access_policy_binds_reads_and_decrypt_to_signer_session_tags() -> None:
    stack = Stack(App(), "SignerAbacTest")
    signer = iam.Role(
        stack, "SignerExecution", assumed_by=iam.ServicePrincipal("lambda.amazonaws.com")
    )
    signer_resource = signer.node.default_child
    assert isinstance(signer_resource, iam.CfnRole)
    signer_logical_id = stack.get_logical_id(signer_resource)
    certificate_key = kms.Key(stack, "CertificateBucketKey")
    parameter_key = kms.Key(stack, "CertificatePasswordKey")
    bucket = s3.Bucket(
        stack, "Certificates", encryption_key=certificate_key, bucket_key_enabled=False
    )
    create_certificate_access(
        stack,
        CertificateAccessTarget(
            signer, bucket, certificate_key, parameter_key, FiscalEnvironment.CERTIFICATION
        ),
    )

    template = Template.from_stack(stack)
    template.has_resource_properties(
        "AWS::IAM::Role",
        {
            "AssumeRolePolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Action": ["sts:AssumeRole", "sts:TagSession"],
                                "Principal": {"AWS": {"Fn::GetAtt": [signer_logical_id, "Arn"]}},
                                "Condition": {
                                    "ForAllValues:StringEquals": {
                                        "aws:TagKeys": [
                                            "IssuerId",
                                            "FiscalEnvironment",
                                            "CertificateVersion",
                                        ]
                                    },
                                    "StringEquals": {
                                        "aws:RequestTag/FiscalEnvironment": "CERTIFICATION"
                                    },
                                    "Null": {
                                        "aws:RequestTag/IssuerId": "false",
                                        "aws:RequestTag/FiscalEnvironment": "false",
                                        "aws:RequestTag/CertificateVersion": "false",
                                    },
                                },
                            }
                        )
                    ]
                ),
            },
        },
    )
    policies = template.find_resources("AWS::IAM::Policy")
    serialized = json.dumps(policies)
    assert (
        "/CERTIFICATION/${aws:PrincipalTag/IssuerId}/${aws:PrincipalTag/CertificateVersion}.p12"
        in serialized
    )
    assert (
        "invoicing/CERTIFICATION/certificates/${aws:PrincipalTag/IssuerId}/${aws:PrincipalTag/CertificateVersion}/password"
        in serialized
    )
    assert "kms:EncryptionContext:aws:s3:arn" in serialized
    assert "kms:EncryptionContext:PARAMETER_ARN" in serialized
    assert '"Resource": "*"' not in serialized
