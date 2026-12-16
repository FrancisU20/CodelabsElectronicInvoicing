from aws_cdk import CfnOutput, Environment, RemovalPolicy, Stack
from aws_cdk import aws_kms as kms
from constructs import Construct

from infra.deployment_names import storage_name
from infra.replication import (
    REPLICA_KINDS,
    authorize_replica_key,
    authorize_replication_destination,
)
from infra.storage import create_bucket

EVIDENCE_STACK_NAME = "invoicing-evidence"


class EvidenceStack(Stack):
    def __init__(self, scope: Construct, env: Environment, prod_account: str) -> None:
        super().__init__(
            scope,
            EVIDENCE_STACK_NAME,
            env=env,
            stack_name=EVIDENCE_STACK_NAME,
            termination_protection=True,
        )
        self._create_destination("certification", prod_account)
        self._create_destination("production", prod_account)

    def _create_destination(self, environment: str, prod_account: str) -> None:
        scope = Construct(self, environment.title())
        key = kms.Key(
            scope, "ReplicaKey", enable_key_rotation=True, removal_policy=RemovalPolicy.RETAIN
        )
        buckets = tuple(
            create_bucket(
                scope,
                storage_name(environment, purpose, self.account, self.region),
                key,
                purpose,
                replica=True,
            )
            for purpose in REPLICA_KINDS
        )
        journal, fiscal = buckets
        authorize_replication_destination(journal, prod_account, environment)
        authorize_replication_destination(fiscal, prod_account, environment)
        authorize_replica_key(
            key,
            prod_account,
            environment,
            [
                f"arn:aws:s3:::{storage_name(environment, purpose, self.account, self.region)}"
                for purpose in REPLICA_KINDS
            ],
        )
        CfnOutput(scope, "ReplicaKeyArn", value=key.key_arn)
