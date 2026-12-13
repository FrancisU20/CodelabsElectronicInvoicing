from dataclasses import dataclass

from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.state.state_value import StateScalar


@dataclass(frozen=True, slots=True)
class ArchivedAuthorization:
    status: FiscalStatus
    reference: ObjectRef
    digest: str
    number: str | None
    timestamp: str
    sri_timestamp: str | None = None
    rejection_codes: tuple[str, ...] = ()

    def fields(self) -> dict[str, StateScalar]:
        return {
            "authorizedKey": self.reference.key,
            "authorizedVersionId": self.reference.version_id,
            "authorizedSha256": self.digest,
            "authorizationNumber": self.number,
            "authorizedAt": self.timestamp,
            "sriAuthorizedAt": self.sri_timestamp,
        }
