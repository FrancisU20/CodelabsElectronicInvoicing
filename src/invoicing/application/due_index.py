from datetime import UTC, datetime, timedelta
from hashlib import sha256

from invoicing.ports.services.fiscal_environment import FiscalEnvironment

DUE_SHARDS = 16
DUE_PARTITION = "dueShard"
DUE_TIME = "dueAt"
DUE_ATTRIBUTES = frozenset({DUE_PARTITION, DUE_TIME})
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def due_shard(environment: FiscalEnvironment, identifier: str) -> str:
    shard = int(sha256(identifier.encode()).hexdigest()[:8], 16) % DUE_SHARDS
    return f"DUE#{environment}#{shard:02d}"


def epoch_ms(instant: datetime) -> int:
    return (instant - EPOCH) // timedelta(milliseconds=1)
