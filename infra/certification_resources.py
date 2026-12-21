from aws_cdk import Stack, Tags
from aws_cdk import aws_iam as iam

from infra.certification_scope import (
    PREFIX,
    READER,
    READER_LIMIT,
    REPLICA_LIMIT,
    WORKER_LIMIT,
)
from infra.production_scope import CERTIFICATE_PURPOSE, DATA_PURPOSE, PURPOSE_TAG, SCOPE_TAG
from infra.production_scope import PREFIX as PRODUCTION_PREFIX
from infra.production_scope import REPLICA_LIMIT as PRODUCTION_LIMIT


def restrict_production(foundation: Stack) -> None:
    bind_foundation(foundation, PRODUCTION_PREFIX, PRODUCTION_LIMIT)
    Tags.of(foundation.node.find_child("DataKey")).add(PURPOSE_TAG, DATA_PURPOSE)
    Tags.of(foundation.node.find_child("CertificateKey")).add(PURPOSE_TAG, CERTIFICATE_PURPOSE)


def bind_foundation(foundation: Stack, prefix: str, boundary: str) -> None:
    Tags.of(foundation.node.find_child("DataKey")).add(SCOPE_TAG, prefix)
    Tags.of(foundation.node.find_child("CertificateKey")).add(SCOPE_TAG, prefix)
    _bind(foundation, boundary)


def restrict_certification(foundation: Stack, stage: Stack) -> None:
    bind_foundation(foundation, PREFIX, REPLICA_LIMIT)
    Tags.of(stage.node.find_child("MachineIdentity")).add("InvoicingScope", PREFIX)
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
