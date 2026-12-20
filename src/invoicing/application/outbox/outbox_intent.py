from dataclasses import dataclass

from invoicing.application.admission.admission_records import BATCH_PREFIX, DOCUMENT_PREFIX
from invoicing.application.document_effects import IMPORT_OPERATION, INVOICE_OPERATION
from invoicing.application.due_index import DUE_TIME
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.messaging.intent_message import IntentMessage
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_value import StateScalar

INTENT_PREFIX = "INTENT#"
PUBLISHING = "publishing"
MISSED_DELIVERIES = "missedDeliveries"
RESUME_AT = "resumeAt"
MAX_BACKOFF_POWER = 3


@dataclass(frozen=True, slots=True)
class OutboxIntent:
    key: StateKey
    message: IntentMessage
    state: IntentStatus
    revision: int
    version: int | None
    due_at: int | None
    publishing: bool
    operation: str = INVOICE_OPERATION
    delivery_request_id: str | None = None
    missed: int = 0
    resume_at: int | None = None
    publish_count: int = 0

    @classmethod
    def read(cls, stored: StateItem, environment: FiscalEnvironment) -> "OutboxIntent | None":
        match stored.attributes:
            case {
                "intentId": str(intent_id),
                "issuerId": str(issuer_id),
                "resourceId": str(resource_id),
                "fiscalEnvironment": current_environment,
                "state": str(state),
                "revision": int(revision),
            } if (
                current_environment == environment
                and type(revision) is int
                and state in IntentStatus
            ):
                operation = stored.attributes.get("operation", INVOICE_OPERATION)
                prefix = BATCH_PREFIX if operation == IMPORT_OPERATION else DOCUMENT_PREFIX
                expected = StateKey(f"{prefix}{resource_id}", f"{INTENT_PREFIX}{intent_id}")
                if stored.key != expected:
                    return None
                version = stored.attributes.get("version")
                deadline = stored.attributes.get(DUE_TIME)
                publishing = stored.attributes.get(PUBLISHING, False)
                if "version" in stored.attributes and type(version) is not int:
                    return None
                missed = stored.attributes.get(MISSED_DELIVERIES, 0)
                resume = stored.attributes.get(RESUME_AT)
                missed = min(MAX_BACKOFF_POWER, max(0, missed)) if type(missed) is int else 0
                resume = resume if type(resume) is int else None
                published = stored.attributes.get("publishCount", 0)
                request_id = stored.attributes.get("deliveryRequestId")
                if not isinstance(publishing, bool) or not isinstance(operation, str):
                    return None
                return cls(
                    stored.key,
                    IntentMessage(issuer_id, intent_id, resource_id),
                    IntentStatus(state),
                    revision,
                    version if type(version) is int else None,
                    deadline if type(deadline) is int else None,
                    publishing,
                    operation,
                    request_id if isinstance(request_id, str) else None,
                    missed,
                    resume,
                    published if type(published) is int else 0,
                )
            case _:
                return None

    def retry_persisted(self, saved: "OutboxIntent") -> bool:
        if saved.version == self.version:
            return False
        if saved.state != IntentStatus.PUBLISHED or saved.version != self.next_version:
            return True
        if self.state == IntentStatus.CLAIMED:
            return False
        return not (self.publishing and saved.publish_count > self.publish_count)

    def condition(self) -> StateCondition:
        expected: dict[str, StateScalar] = {"state": self.state, "revision": self.revision}
        if self.version is None:
            return StateCondition(equal=expected, absent=frozenset({"version"}))
        return StateCondition(equal={**expected, "version": self.version})

    @property
    def next_version(self) -> int:
        return (self.version or 0) + 1
