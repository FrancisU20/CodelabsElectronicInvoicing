from dataclasses import dataclass
from typing import ClassVar
from uuid import UUID

from infra.deployment_names import storage_name
from infra.settings import Targets
from infra.storage_kind import StorageKind


@dataclass(frozen=True, slots=True)
class FoundationScope:
    environment: ClassVar[str]
    stack_name: ClassVar[str]
    targets: Targets
    data_key_id: str = ""
    certificate_key_id: str = ""

    def key(self, *, certificate: bool = False) -> str:
        identifiers = (self.data_key_id, self.certificate_key_id)
        if len(set(identifiers)) != 2 or any(str(UUID(key)) != key for key in identifiers):
            raise ValueError("Expected two distinct foundation keys")
        identifier = self.certificate_key_id if certificate else self.data_key_id
        return self.regional("kms", f"key/{identifier}")

    @property
    def account(self) -> str:
        return self.targets.prod_account

    @property
    def region(self) -> str:
        return self.targets.write_region

    def regional(self, service: str, path: str) -> str:
        return f"arn:aws:{service}:{self.region}:{self.account}:{path}"

    def identity(self, path: str) -> str:
        return f"arn:aws:iam::{self.account}:{path}"

    def bucket(self, purpose: StorageKind, *, replica: bool = False) -> str:
        account = self.targets.evidence_account if replica else self.account
        region = self.targets.evidence_region if replica else self.region
        return f"arn:aws:s3:::{storage_name(self.environment, purpose, account, region)}"
