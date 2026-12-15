from dataclasses import dataclass

from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_patch import StatePatch


@dataclass(frozen=True, slots=True)
class BatchCheckpoint:
    batch_id: str
    target: AdmissionTarget
    admission_key: str
    position: int
    count: int

    def advance(self, through: int) -> StatePatch:
        if type(through) is not int or not self.position < through <= self.count:
            raise ValueError("Invalid batch progress")
        expected = StateCondition(
            equal={
                "importedThrough": self.position,
                "rowCount": self.count,
                "admissionKey": self.admission_key,
                "fiscalStatus": FiscalStatus.ACCEPTED,
                "issuerId": self.target.issuer_id,
                "fiscalEnvironment": self.target.environment,
            }
        )
        return StatePatch(
            batch_header_key(self.batch_id),
            StateChanges(assign={"importedThrough": through}),
            (expected,),
        )
