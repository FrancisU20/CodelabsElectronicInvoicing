from dataclasses import dataclass

from infra.deployment_names import PRODUCTION_FOUNDATION, replication_role_name
from infra.foundation_scope import FoundationScope

ENVIRONMENT = "production"
PREFIX = "invoicing-production"
REPLICA_LIMIT = "InvoicingProductionReplication"
REPLICATION = replication_role_name(ENVIRONMENT)
EXECUTOR = "InvoicingProductionFoundationExecution"
DATA_PURPOSE = "data"
CERTIFICATE_PURPOSE = "certificates"
SCOPE_TAG = "InvoicingScope"
PURPOSE_TAG = "InvoicingPurpose"


@dataclass(frozen=True, slots=True)
class ProductionScope(FoundationScope):
    environment = ENVIRONMENT
    stack_name = PRODUCTION_FOUNDATION
