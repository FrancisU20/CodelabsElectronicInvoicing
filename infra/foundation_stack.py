import json

from aws_cdk import CliCredentialsStackSynthesizer, RemovalPolicy, Stack
from aws_cdk import aws_kms as kms
from aws_cdk import aws_ssm as ssm
from constructs import Construct

from infra.deployment_names import storage_name
from infra.foundation_table import create_table
from infra.foundation_target import FoundationTarget
from infra.replication import attach_replication, create_replication_role
from infra.replication_target import ReplicationTarget
from infra.storage import create_bucket
from infra.storage_kind import StorageKind

INITIAL_EMAIL_CONTROL = {
    "mode": "OPEN",
    "ses": False,
    "brevo": False,
    "ingressGeneration": 1,
    "ingressMode": "S3_THEN_TABLE",
}


class FoundationStack(Stack):
    def __init__(self, scope: Construct, target: FoundationTarget) -> None:
        super().__init__(
            scope,
            target.stack_name,
            env=target.deployment,
            stack_name=target.stack_name,
            synthesizer=CliCredentialsStackSynthesizer(),
            termination_protection=True,
        )
        create_table(self, target.environment)
        self._create_storage(target.environment, target.evidence)
        control = ssm.StringParameter(
            self,
            "EmailControl",
            parameter_name=f"/invoicing/{target.environment}/email/control",
            string_value=json.dumps(INITIAL_EMAIL_CONTROL, separators=(",", ":")),
        )
        control.apply_removal_policy(RemovalPolicy.RETAIN)

    def _create_storage(self, environment: str, evidence: ReplicationTarget | None) -> None:
        storage_key = kms.Key(
            self, "DataKey", enable_key_rotation=True, removal_policy=RemovalPolicy.RETAIN
        )
        certificate_key = kms.Key(
            self, "CertificateKey", enable_key_rotation=True, removal_policy=RemovalPolicy.RETAIN
        )
        buckets = {
            purpose: create_bucket(
                self,
                storage_name(environment, purpose, self.account, self.region),
                certificate_key if purpose is StorageKind.CERTIFICATES else storage_key,
                purpose,
            )
            for purpose in StorageKind
        }
        if evidence is not None:
            replication = create_replication_role(self, evidence, storage_key)
            attach_replication(
                buckets[StorageKind.JOURNAL], replication, evidence, StorageKind.JOURNAL
            )
            attach_replication(
                buckets[StorageKind.FISCAL], replication, evidence, StorageKind.FISCAL
            )
