from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from invoicing.domain.batch_row import is_batch_row
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.bulk_recovery_groups import GROUP_COUNT, BulkRecoveryGroups
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation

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


def _segment(operation: StatePut | StatePatch, groups: BulkRecoveryGroups, suffix: str) -> str:
    if not groups.slots:
        return f"B{suffix}"
    match operation:
        case StatePut(state_item=record):
            issuer = record.attributes.get("issuerId")
        case StatePatch(any_condition=(guard,)):
            issuer = guard.equal.get("issuerId")
        case _:
            raise ValueError("Expected a single issuer condition")
    if not isinstance(issuer, str) or not issuer:
        raise ValueError("Missing issuer for bulk recovery")
    group = groups.group(issuer)
    if group is None:
        return f"B{suffix}"
    shard = group + GROUP_COUNT * (int(suffix) % (DUE_SHARDS // GROUP_COUNT))
    return f"B{shard:02d}"


def isolate_due(operation: StateOperation, *, groups: BulkRecoveryGroups) -> StateOperation:
    if isinstance(operation, StatePut):
        fields = operation.state_item.attributes
    elif isinstance(operation, StatePatch):
        fields = operation.changes.assign
    else:
        return operation
    partition = fields.get(DUE_PARTITION)
    if not isinstance(partition, str):
        return operation
    owner = operation.key.partition_key
    if not (
        owner.startswith("BATCH#")
        or is_batch_row(owner.removeprefix("DOC#"))
        or fields.get("operation") == "BATCH"
    ):
        return operation
    prefix, _, suffix = partition.rpartition("#")
    if not suffix.isdecimal():
        return operation
    segment = _segment(operation, groups, suffix)
    updated = {**fields, DUE_PARTITION: f"{prefix}#{segment}"}
    if isinstance(operation, StatePut):
        return replace(operation, state_item=replace(operation.state_item, attributes=updated))
    return replace(operation, changes=replace(operation.changes, assign=updated))
