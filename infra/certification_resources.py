from aws_cdk import CfnOutput, Stack, Tags
from aws_cdk import aws_apigatewayv2 as gateway
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_iam as iam

from infra.certification_scope import (
    PREFIX,
    READER,
    READER_LIMIT,
    REPLICA_LIMIT,
    WORKER_LIMIT,
)


def reserve_endpoint(stage: Stack) -> None:
    pool = cognito.UserPool(stage, "MachineIdentity", self_sign_up_enabled=False)
    api = gateway.CfnApi(stage, "PilotApi", protocol_type="HTTP", name=PREFIX)
    CfnOutput(stage, "InvoicingApiUrl", value=api.attr_api_endpoint)
    CfnOutput(stage, "PilotUserPoolId", value=pool.user_pool_id)


def restrict_certification(foundation: Stack, stage: Stack) -> None:
    Tags.of(foundation.node.find_child("DataKey")).add("InvoicingScope", PREFIX)
    Tags.of(foundation.node.find_child("CertificateKey")).add("InvoicingScope", PREFIX)
    Tags.of(stage.node.find_child("MachineIdentity")).add("InvoicingScope", PREFIX)
    _bind(foundation, REPLICA_LIMIT)
    _bind(stage, WORKER_LIMIT)
    reader = stage.node.find_child("ScopedCertificateReader")
    if not isinstance(reader, iam.Role):
        raise ValueError("Missing certification certificate reader")
    _bind(reader, READER_LIMIT)
    resource = reader.node.default_child
    if not isinstance(resource, iam.CfnRole):
        raise ValueError("Missing certificate reader role")
    resource.role_name = READER


def _bind(scope: Stack | iam.Role, name: str) -> None:
    stack = Stack.of(scope)
    policy = iam.ManagedPolicy.from_managed_policy_arn(
        scope, name, f"arn:aws:iam::{stack.account}:policy/{name}"
    )
    iam.PermissionsBoundary.of(scope).apply(policy)
