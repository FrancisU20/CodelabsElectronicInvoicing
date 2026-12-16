from dataclasses import dataclass

from infra.deployment_names import CERTIFICATION_FOUNDATION, replication_role_name, storage_name
from infra.settings import Targets
from infra.stage2_functions import RIDE_WORKER, WORKERS
from infra.storage_kind import StorageKind

ENVIRONMENT = "certification"
PREFIX = "invoicing-certification"
STAGE = f"{PREFIX}-stage2"
READER = f"{PREFIX}-certificate-reader"
REPLICATION = replication_role_name(ENVIRONMENT)
FUNCTIONS = tuple(f"{PREFIX}-{worker.component}" for worker in (*WORKERS, RIDE_WORKER))
STACK_TAG = "aws:ResourceTag/aws:cloudformation:stack-name"
FOUNDATION_OWNER = {"StringEquals": {STACK_TAG: CERTIFICATION_FOUNDATION}}
STAGE_OWNER = {"StringEquals": {STACK_TAG: STAGE}}
WORKER_LIMIT = "InvoicingCertificationWorkers"
READER_LIMIT = "InvoicingCertificationReader"
REPLICA_LIMIT = "InvoicingCertificationReplication"


@dataclass(frozen=True, slots=True)
class CertificationScope:
    targets: Targets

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
        return f"arn:aws:s3:::{storage_name(ENVIRONMENT, purpose, account, region)}"
