from dataclasses import dataclass

from aws_cdk import Environment

from infra.replication_target import ReplicationTarget


@dataclass(frozen=True, slots=True)
class FoundationTarget:
    stack_name: str
    environment: str
    deployment: Environment
    evidence: ReplicationTarget | None = None
