from datetime import datetime, timedelta

from invoicing.application.delivery.recipient_cipher import RecipientCipher
from invoicing.application.document_effects import ABSENT
from invoicing.application.due_index import (
    DUE_ATTRIBUTES,
    DUE_PARTITION,
    DUE_TIME,
    due_shard,
    epoch_ms,
)
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore

PENDING_BARRIER = "PENDING_BARRIER"
ACTIVE = "ACTIVE"
GLOBAL = "SCOPE#GLOBAL"
BARRIER_RECHECK = timedelta(minutes=2)


class SuppressionStore:
    def __init__(self, store: StateStore, cipher: RecipientCipher) -> None:
        self._store = store
        self._cipher = cipher

    def blocked(self, issuer: str, recipient: str) -> bool:
        partition = _partition(self.fingerprint(recipient))
        return any(
            self._store.get_strong(StateKey(partition, scope)) is not None
            for scope in (GLOBAL, f"SCOPE#ISSUER#{issuer}")
        )

    def fingerprint(self, recipient: str) -> str:
        return self._cipher.fingerprint(recipient)

    def put_barrier(
        self,
        fingerprint: str,
        event_id: str,
        key: str,
        now: datetime,
        *,
        environment: FiscalEnvironment,
    ) -> None:
        target = StateKey(_partition(fingerprint), GLOBAL)
        if self.applied(fingerprint, event_id):
            return
        condition = StateCondition(equal={"state": ACTIVE})
        existing = self._store.get_strong(target)
        if existing is not None and existing.attributes.get("eventId") == event_id:
            return
        record = StateItem(
            target,
            {
                "state": PENDING_BARRIER,
                "eventId": event_id,
                "evidenceKey": key,
                "createdAt": epoch_ms(now),
                DUE_PARTITION: due_shard(environment, event_id),
                DUE_TIME: epoch_ms(now + BARRIER_RECHECK),
            },
        )
        try:
            self._store.transact(
                (
                    StateCheck(_marker(fingerprint, event_id), (ABSENT,)),
                    StatePut(record, (ABSENT, condition)),
                )
            )
        except PreconditionFailed:
            if not self.applied(fingerprint, event_id):
                raise

    def apply(self, fingerprint: str, event_id: str) -> None:
        marker = _marker(fingerprint, event_id)
        if self._store.get_strong(marker) is not None:
            return
        target = StateKey(_partition(fingerprint), GLOBAL)
        guard = StateCondition(equal={"state": PENDING_BARRIER, "eventId": event_id})
        try:
            self._store.transact(
                (
                    StatePatch(
                        target,
                        StateChanges(assign={"state": ACTIVE}, remove=DUE_ATTRIBUTES),
                        (guard,),
                    ),
                    StatePut(StateItem(marker, {"eventId": event_id}), (ABSENT,)),
                )
            )
        except PreconditionFailed:
            if self._store.get_strong(marker) is None:
                raise

    def applied(self, fingerprint: str, event_id: str) -> bool:
        return self._store.get_strong(_marker(fingerprint, event_id)) is not None


def _partition(fingerprint: str) -> str:
    return f"SUPPRESSION#{fingerprint}"


def _marker(fingerprint: str, event_id: str) -> StateKey:
    return StateKey(_partition(fingerprint), f"EVENT#{event_id}")
