from collections.abc import Sequence
from dataclasses import replace

from infra import certification_policy
from infra.production_scope import (
    CERTIFICATE_PURPOSE,
    DATA_PURPOSE,
    EXECUTOR,
    PREFIX,
    PURPOSE_TAG,
    SCOPE_TAG,
    ProductionScope,
)


def verified_keys(
    scope: ProductionScope, receipts: Sequence[str], *, importing: bool
) -> ProductionScope:
    if len(receipts) != 2:
        raise ValueError("Expected two production provisioning records")
    if importing:
        certification_policy._verify_account(scope)
        verified = replace(
            scope,
            data_key_id=receipts[0].rsplit("/", 1)[-1],
            certificate_key_id=receipts[1].rsplit("/", 1)[-1],
        )
        if list(receipts) != [verified.key(), verified.key(certificate=True)]:
            raise ValueError("Unexpected production key location")
    else:
        verified = certification_policy.imported_keys(scope, receipts)
        _verify_stack(verified)
    _verify_key(verified, verified.key(), DATA_PURPOSE)
    _verify_key(verified, verified.key(certificate=True), CERTIFICATE_PURPOSE)
    return verified


def _verify_stack(scope: ProductionScope) -> None:
    operation = [
        "cloudformation",
        "describe-stacks",
        "--stack-name",
        scope.stack_name,
        "--query",
        "Stacks[0].[RoleARN,StackStatus,EnableTerminationProtection]",
    ]
    values = certification_policy._read(scope, operation).split()
    if len(values) != 3 or values[0] != scope.identity(f"role/{EXECUTOR}"):
        raise ValueError("Unexpected production execution role")
    if values[1] not in {"IMPORT_COMPLETE", "UPDATE_COMPLETE"} or values[2] != "True":
        raise ValueError("Expected a stable protected production foundation")


def _verify_key(scope: ProductionScope, resource: str, purpose: str) -> None:
    def metadata(operation: str, query: str) -> str:
        return certification_policy._read(
            scope, ["kms", operation, "--key-id", resource, "--query", query]
        )

    query = "KeyMetadata.[Arn,KeyState,KeyManager,KeyUsage,KeySpec,Origin,MultiRegion]"
    expected = [
        resource,
        "Enabled",
        "CUSTOMER",
        "ENCRYPT_DECRYPT",
        "SYMMETRIC_DEFAULT",
        "AWS_KMS",
        "False",
    ]
    if metadata("describe-key", query).split() != expected:
        raise ValueError("Unexpected production key properties")
    if metadata("get-key-rotation-status", "KeyRotationEnabled") != "True":
        raise ValueError("Production key rotation is required")
    ownership = f"Tags[?TagKey=='{SCOPE_TAG}' || TagKey=='{PURPOSE_TAG}'].[TagKey,TagValue]"
    tags = metadata("list-resource-tags", ownership).splitlines()
    if sorted(tags) != sorted([f"{SCOPE_TAG}\t{PREFIX}", f"{PURPOSE_TAG}\t{purpose}"]):
        raise ValueError("Unexpected production key scope or purpose")
