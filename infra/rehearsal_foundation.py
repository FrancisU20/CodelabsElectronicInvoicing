from uuid import UUID

from aws_cdk import App, CliCredentialsStackSynthesizer, RemovalPolicy, Stack
from aws_cdk import aws_kms as kms

from infra.deployment_names import storage_name
from infra.foundation_table import create_table
from infra.settings import Targets
from infra.storage import create_bucket
from infra.storage_kind import StorageKind

STACK_NAME = "invoicing-rehearsal-foundation"
NAMESPACE = "rehearsal"


class RehearsalFoundation(Stack):
    def __init__(self, app: App, targets: Targets, source: UUID) -> None:
        if not source.int:
            raise ValueError("Missing rehearsal source identity")
        super().__init__(
            app,
            STACK_NAME,
            stack_name=STACK_NAME,
            env=targets.dev,
            synthesizer=CliCredentialsStackSynthesizer(),
            termination_protection=True,
        )
        self.table = create_table(self, f"{NAMESPACE}-restore-{source.hex}")
        key = kms.Key(
            self, "DataKey", enable_key_rotation=True, removal_policy=RemovalPolicy.RETAIN
        )
        self.buckets = {
            purpose: create_bucket(
                self, storage_name(NAMESPACE, purpose, self.account, self.region), key, purpose
            )
            for purpose in (StorageKind.JOURNAL, StorageKind.FISCAL, StorageKind.STAGING)
        }


if __name__ == "__main__":
    application = App()
    source_id = application.node.try_get_context("rehearsalSource")
    if not isinstance(source_id, str):
        raise ValueError("Missing rehearsal source identity")
    RehearsalFoundation(application, Targets.from_environment(), UUID(source_id))
    application.synth()
