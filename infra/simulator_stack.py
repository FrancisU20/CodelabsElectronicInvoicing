from pathlib import Path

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


class SimulatorStack(Stack):
    def __init__(self, scope: Construct, env: Environment) -> None:
        super().__init__(
            scope,
            DEV_SIMULATORS,
            stack_name=DEV_SIMULATORS,
            env=env,
            synthesizer=CliCredentialsStackSynthesizer(),
            termination_protection=True,
        )
        table = dynamodb.Table(
            self,
            "SimulatorState",
            table_name=DEV_SIMULATORS,
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="expiresAt",
            removal_policy=RemovalPolicy.DESTROY,
        )
        sri = self._function(DEV_SRI_SIMULATOR, "simulators.sri.handler.handler", table)
        email = self._function(DEV_EMAIL_SIMULATOR, "simulators.email.handler.handler", table)
        url = sri.add_function_url(auth_type=lambda_.FunctionUrlAuthType.AWS_IAM)
        self.sri = sri
        self.email = email
        self.soap_url = url.url
        self._receipt_bucket(sri)
        CfnOutput(self, "SriSoapUrl", value=url.url)
        CfnOutput(self, "SriControlArn", value=sri.function_arn)
        CfnOutput(self, "EmailSimulatorArn", value=email.function_arn)

    def _receipt_bucket(self, sri: lambda_.Function) -> None:
        bucket = s3.Bucket(
            self,
            "SyntheticReceipts",
            bucket_name=storage_name("dev", "sri-receipts", self.account, self.region),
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

    def _function(self, name: str, handler: str, table: dynamodb.ITable) -> lambda_.Function:
        log_group = logs.LogGroup(
            self,
            f"{name}-logs",
            log_group_name=f"/aws/lambda/{name}",
            retention=logs.RetentionDays.ONE_WEEK,
            removal_policy=RemovalPolicy.DESTROY,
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
            )
        )
        log_group.grant_write(role)
        return lambda_.Function(
            self,
            name,
            function_name=name,
            role=role,
            log_group=log_group,
            handler=handler,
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
