from aws_cdk import App, CliCredentialsStackSynthesizer, Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_

from infra.deployment_names import storage_name
from infra.rehearsal_foundation import NAMESPACE
from infra.rehearsal_target import RehearsalTarget
from infra.settings import Targets
from infra.stage2_functions import create_functions
from infra.storage_kind import StorageKind
from invoicing.application.restore.switch_package import PUBLISHER


class RehearsalWorkers(Stack):
    def __init__(
        self, app: App, targets: Targets, target: RehearsalTarget, code: lambda_.Code
    ) -> None:
        variables = target.variables(targets)
        super().__init__(
            app,
            "invoicing-rehearsal-workers",
            env=targets.dev,
            synthesizer=CliCredentialsStackSynthesizer(),
            termination_protection=True,
        )
        functions = create_functions(self, NAMESPACE, code, variables)
        functions["api"].add_environment(
            "STAGING_BUCKET",
            storage_name(NAMESPACE, StorageKind.STAGING, self.account, self.region),
        )
        self._bind_publisher(functions[PUBLISHER], target.stream)

    def _bind_publisher(self, publisher: lambda_.Function, stream: str) -> None:
        publisher.add_to_role_policy(
            iam.PolicyStatement(
                actions=[
                    "dynamodb:DescribeStream",
                    "dynamodb:GetRecords",
                    "dynamodb:GetShardIterator",
                ],
                resources=[stream],
            )
        )
        mapping = lambda_.CfnEventSourceMapping(
            self,
            "RehearsalStream",
            function_name=publisher.function_name,
            event_source_arn=stream,
            enabled=False,
            starting_position="TRIM_HORIZON",
        )
        mapping.node.add_dependency(publisher)
