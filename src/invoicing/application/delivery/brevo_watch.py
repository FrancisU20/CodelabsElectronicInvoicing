from datetime import datetime, timedelta

from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.document_effects import ABSENT
from invoicing.application.due_index import epoch_ms
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut

PRODUCTION = FiscalEnvironment.PRODUCTION


def partition(issuer: str) -> str:
    return f"BREVO_REPORT#{PRODUCTION}#{issuer}"


def due_key(issuer: str, instant: datetime, attempt: str) -> StateKey:
    return StateKey(partition(issuer), f"AT#{epoch_ms(instant):016d}#{attempt}")


def watch(
    notice: DeliveryNotice, provider: EmailProvider, started: datetime | None
) -> tuple[StatePut, ...]:
    target = notice.progress.target
    if target.environment != PRODUCTION or provider != EmailProvider.BREVO:
        return ()
    if started is None:
        return ()
    attempt = notice.attempt_id
    due = due_key(target.issuer_id, started + timedelta(minutes=1), attempt)
    attributes = StateItem(
        due,
        {
            "attempt": attempt,
            "intent": notice.intent_id,
            "started": epoch_ms(started),
            "revision": notice.progress.revision,
            "document": notice.progress.identifier,
            "request": notice.request_id,
            "queued": notice.queued_attempt_id,
            "duplicate": notice.possible_duplicate,
        },
    )
    marker = StateItem(StateKey(due.partition_key, f"WATCH#{attempt}"), attributes.attributes)
    return StatePut(marker, (ABSENT,)), StatePut(attributes, (ABSENT,))
