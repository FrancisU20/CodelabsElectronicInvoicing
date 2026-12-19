from collections.abc import Iterable
from json import dumps
from typing import TypedDict

from infra.certification_statement import CertificationStatement, Conditions


class Grant(TypedDict):
    Version: str
    Statement: tuple[CertificationStatement, ...]


MANAGED_POLICY_LIMIT = 6144


def allow(
    actions: str, resources: str | Iterable[str], conditions: Conditions | None = None
) -> CertificationStatement:
    paths = [resources] if isinstance(resources, str) else list(resources)
    statement = CertificationStatement(Effect="Allow", Action=actions.split(), Resource=paths)
    if conditions:
        statement["Condition"] = conditions
    return statement


def document(*statements: CertificationStatement) -> Grant:
    policy: Grant = {"Version": "2012-10-17", "Statement": statements}
    if len(dumps(policy, separators=(",", ":"))) > MANAGED_POLICY_LIMIT:
        raise ValueError("Certification policy exceeds the IAM managed policy limit")
    return policy
