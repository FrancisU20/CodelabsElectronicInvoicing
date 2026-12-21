from dataclasses import dataclass

from infra.deployment_names import CERTIFICATION_FOUNDATION, replication_role_name
from infra.foundation_scope import FoundationScope
from infra.stage2_functions import RIDE_WORKER, WORKERS

ENVIRONMENT = "certification"
PREFIX = "invoicing-certification"
STAGE = f"{PREFIX}-stage2"
READER = f"{PREFIX}-certificate-reader"
REPLICATION = replication_role_name(ENVIRONMENT)
FUNCTIONS = tuple(f"{PREFIX}-{worker.component}" for worker in (*WORKERS, RIDE_WORKER))
STACK_TAG = "aws:ResourceTag/aws:cloudformation:stack-name"
KEY_SCOPE = {"StringEquals": {"aws:ResourceTag/InvoicingScope": PREFIX}}
STAGE_OWNER = {"StringEquals": {STACK_TAG: STAGE}}
WORKER_LIMIT = "InvoicingCertificationWorkers"
READER_LIMIT = "InvoicingCertificationReader"
REPLICA_LIMIT = "InvoicingCertificationReplication"


@dataclass(frozen=True, slots=True)
class CertificationScope(FoundationScope):
    environment = ENVIRONMENT
    stack_name = CERTIFICATION_FOUNDATION
