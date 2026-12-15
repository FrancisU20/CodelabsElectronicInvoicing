from dataclasses import dataclass

from invoicing.application.dispatch.attempt_result import AttemptResult
from invoicing.application.dispatch.dispatch_attempt import DispatchAttempt
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_value import StateValue


@dataclass(frozen=True, slots=True)
class VerifiedDispatch:
    attempt: DispatchAttempt
    receipt: AttemptResult
    signed: StateItem
    fields: dict[str, StateValue]
