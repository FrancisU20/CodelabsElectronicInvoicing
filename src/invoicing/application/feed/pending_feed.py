from datetime import datetime, timedelta

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.due_index import DUE_PARTITION, DUE_TIME, due_shard, epoch_ms
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.state.state_value import StateValue

PARTITION = "PENDING_FEED#"
GROUP = "GROUP#"
TAIL = "TAIL#"
REPAIR_DELAY = timedelta(minutes=1)
ABSENT = StateCondition(item_exists=False)


def pending_partition(target: AdmissionTarget) -> str:
    return f"{PARTITION}{target.environment}#{target.issuer_id}"


def pending_target(key: StateKey, environment: FiscalEnvironment) -> AdmissionTarget | None:
    prefix = f"{PARTITION}{environment}#"
    if not key.partition_key.startswith(prefix) or not key.sort_key.startswith(GROUP):
        return None
    issuer = key.partition_key.removeprefix(prefix)
    if not issuer or "#" in issuer:
        raise ValueError("Invalid pending feed scope")
    return AdmissionTarget(issuer, environment)


def stage_events(
    store: StateStore,
    target: AdmissionTarget,
    events: tuple[dict[str, StateValue], ...],
    at: datetime,
) -> tuple[StateOperation, ...]:
    partition = pending_partition(target)
    keys = tuple(StateKey(partition, f"{TAIL}{event['documentId']}") for event in events)
    tails = {key: store.get_strong(key) for key in keys}
    predecessors = tuple(_previous(tail) for tail in tails.values() if tail)
    ordinal = max((epoch_ms(at), *(rank + 1 for rank, _ in predecessors)))
    group = f"{GROUP}{ordinal:020d}#{events[0]['eventId']}"
    fields: dict[str, StateValue] = {
        "groupId": group,
        "events": list(events),
        "predecessors": [previous for _, previous in predecessors],
        DUE_PARTITION: due_shard(target.environment, group),
        DUE_TIME: epoch_ms(at + REPAIR_DELAY),
    }
    pending = StatePut(StateItem(StateKey(partition, group), fields), (ABSENT,))
    return pending, *(_advance(key, tail, ordinal, group) for key, tail in tails.items())


def _previous(tail: StateItem) -> tuple[int, str]:
    match tail.attributes:
        case {"ordinal": int(rank), "groupId": str(group)} if type(
            rank
        ) is int and group.startswith(f"{GROUP}{rank:020d}#"):
            return rank, group
    raise ValueError("Invalid feed predecessor")


def _advance(key: StateKey, tail: StateItem | None, ordinal: int, group: str) -> StatePut:
    condition = StateCondition(equal={"groupId": _previous(tail)[1]}) if tail else ABSENT
    return StatePut(StateItem(key, {"ordinal": ordinal, "groupId": group}), (condition,))
