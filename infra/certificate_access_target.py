from dataclasses import dataclass

from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_s3 as s3

from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@dataclass(frozen=True, slots=True)
class CertificateAccessTarget:
    signer: iam.IRole
    certificates: s3.IBucket
    object_key: kms.IKey
    parameter_key: kms.IKey
    environment: FiscalEnvironment
    isolated: bool = False
