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
from constructs import Construct

from infra.deployment_names import DEV_EMAIL_SIMULATOR, DEV_SIMULATORS, DEV_SRI_SIMULATOR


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
        CfnOutput(self, "SriSoapUrl", value=url.url)
        CfnOutput(self, "SriControlArn", value=sri.function_arn)
        CfnOutput(self, "EmailSimulatorArn", value=email.function_arn)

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
                    "**/dev_dispatcher.py",
                    "**/simulated_email_sender.py",
                ],
            ),
        )
