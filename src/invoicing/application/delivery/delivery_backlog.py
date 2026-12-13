from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.document_effects import ABSENT
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore

DEFERRED_PREFIX = "WAIT#"


class DeliveryBacklog:
    def __init__(self, store: StateStore) -> None:
        self._store = store

    def has_earlier(self, notice: DeliveryNotice) -> bool:
        waiting = self._store.query_strong(
            StateRange(_partition(notice), DEFERRED_PREFIX, f"{DEFERRED_PREFIX}~"), limit=1
        )
        return bool(
            waiting.items
            and waiting.items[0].attributes.get("intentId") != notice.queued_attempt_id
        )

    def update(
        self, notice: DeliveryNotice, current: StateItem | None, deferred_at: int | None
    ) -> tuple[StatePut | StateDelete, ...]:
        attempt = notice.queued_attempt_id
        if deferred_at is not None:
            return (
                StatePut(StateItem(_key(notice, deferred_at), {"intentId": attempt}), (ABSENT,)),
            )
        previous = current.attributes.get("deferredAt") if current is not None else None
        if type(previous) is int:
            condition = StateCondition(equal={"intentId": attempt})
            return (StateDelete(_key(notice, previous), (condition,)),)
        return ()


def _partition(notice: DeliveryNotice) -> str:
    target = notice.progress.target
    return f"DEFERRED_EMAIL#{target.environment}#{target.issuer_id}"


def _key(notice: DeliveryNotice, deferred_at: int) -> StateKey:
    return StateKey(
        _partition(notice), f"{DEFERRED_PREFIX}{deferred_at:020d}#{notice.queued_attempt_id}"
    )
