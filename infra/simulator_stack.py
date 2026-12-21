from pathlib import Path
from typing import Literal

from aws_cdk import (
    CfnOutput,
    CliCredentialsStackSynthesizer,
    Duration,
    Environment,
    IgnoreMode,
    RemovalPolicy,
    Stack,
)
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from constructs import Construct

from infra.deployment_names import (
    DEV_EMAIL_SIMULATOR,
    DEV_SIMULATORS,
    DEV_SRI_SIMULATOR,
    storage_name,
)
from infra.simulator_names import SimulatorNames


class SimulatorStack(Stack):
    def __init__(
        self,
        scope: Construct,
        env: Environment,
        *,
        namespace: Literal["dev", "rehearsal"] | SimulatorNames = "dev",
    ) -> None:
        if not isinstance(namespace, SimulatorNames) and namespace not in ("dev", "rehearsal"):
            raise ValueError("Unexpected simulator namespace")
        self._rehearsal = namespace != "dev"
        self._namespace = namespace
        name = "invoicing-rehearsal-simulators" if self._rehearsal else DEV_SIMULATORS
        if isinstance(namespace, SimulatorNames):
            name = namespace.stack
        super().__init__(
            scope,
            name,
            stack_name=name,
            env=env,
            synthesizer=CliCredentialsStackSynthesizer(),
            termination_protection=True,
        )
        table = self._state()
        sri = self._function("sri", table)
        email = self._function("email", table)
        url = sri.add_function_url(auth_type=lambda_.FunctionUrlAuthType.AWS_IAM)
        self.sri = sri
        self.email = email
        self.soap_url = url.url
        self._receipt_bucket(sri)
        CfnOutput(self, "SriSoapUrl", value=url.url)
        CfnOutput(self, "SriControlArn", value=sri.function_arn)
        CfnOutput(self, "EmailSimulatorArn", value=email.function_arn)

    def _state(self) -> dynamodb.Table:
        return dynamodb.Table(
            self,
            "SimulatorState",
            table_name=self.stack_name,
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="expiresAt",
            deletion_protection=True if self._rehearsal else None,
            removal_policy=self._removal(),
        )

    def _removal(self) -> RemovalPolicy:
        return RemovalPolicy.RETAIN if self._rehearsal else RemovalPolicy.DESTROY

    def _receipt_bucket(self, sri: lambda_.Function) -> None:
        bucket = s3.Bucket(
            self,
            "SyntheticReceipts",
            bucket_name=self._namespace.receipts
            if isinstance(self._namespace, SimulatorNames)
            else storage_name(self._namespace, "sri-receipts", self.account, self.region),
            versioned=True,
            encryption=s3.BucketEncryption.S3_MANAGED,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            lifecycle_rules=[
                s3.LifecycleRule(
                    expiration=Duration.days(7),
                    noncurrent_version_expiration=Duration.days(7),
                )
            ],
            removal_policy=RemovalPolicy.RETAIN,
        )
        sri.add_environment("SIMULATOR_RECEIPT_BUCKET", bucket.bucket_name)
        if sri.role is None:
            raise ValueError("Expected the simulator execution role")
        sri.role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=["s3:PutObject", "s3:GetObject", "s3:GetObjectVersion"],
                resources=[bucket.arn_for_objects("synthetic-receipts/*")],
            )
        )

    def _execution(
        self, name: str, table: dynamodb.ITable, prefix: str
    ) -> tuple[iam.Role, logs.LogGroup]:
        log_group = logs.LogGroup(
            self,
            f"{name}-logs",
            log_group_name=f"/aws/lambda/{name}",
            retention=logs.RetentionDays.ONE_WEEK,
            removal_policy=self._removal(),
        )
        role = iam.Role(
            self,
            f"{name}-execution",
            role_name=name,
            assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
        )
        role.add_to_policy(
            iam.PolicyStatement(
                actions=["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:Query"],
                resources=[table.table_arn],
                conditions={
                    "ForAllValues:StringLike": {"dynamodb:LeadingKeys": [prefix]},
                    "Null": {"dynamodb:LeadingKeys": "false"},
                }
                if self._rehearsal
                else None,
            )
        )
        log_group.grant_write(role)
        return role, log_group

    def _function(
        self, channel: Literal["sri", "email"], table: dynamodb.ITable
    ) -> lambda_.Function:
        name = DEV_SRI_SIMULATOR if channel == "sri" else DEV_EMAIL_SIMULATOR
        if isinstance(self._namespace, SimulatorNames):
            name = self._namespace.function(channel)
        elif self._rehearsal:
            name = f"invoicing-rehearsal-{channel}-simulator"
        role, log_group = self._execution(
            name, table, "ISSUER#00*" if channel == "sri" else "RUN#*"
        )
        return lambda_.Function(
            self,
            name,
            function_name=name,
            role=role,
            log_group=log_group,
            handler=f"simulators.{channel}.handler.handler",
            reserved_concurrent_executions=0 if self._rehearsal else None,
            architecture=lambda_.Architecture.ARM_64,
            runtime=lambda_.Runtime.PYTHON_3_12,
            timeout=Duration.seconds(30),
            environment={"SIMULATOR_TABLE": table.table_name},
            code=lambda_.Code.from_asset(
                str(Path(__file__).resolve().parents[1]),
                ignore_mode=IgnoreMode.GIT,
                exclude=[
                    "/*",
                    "!/simulators/",
                    "**/__pycache__/",
                    "**/*.pyc",
                    "**/.gitkeep",
                ],
            ),
        )
