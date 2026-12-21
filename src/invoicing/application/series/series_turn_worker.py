from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.dispatch.dispatch_invoice import DispatchInvoice
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.series.series_turns import SeriesTurns
from invoicing.application.signing.sign_invoice import SignInvoice
from invoicing.application.stale_fiscal_generation import StaleFiscalGeneration
from invoicing.domain.dispatch.dispatch_lane import DispatchLane, lane_for
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey


class SeriesTurnWorker:
    def __init__(
        self,
        turns: SeriesTurns,
        outbox: OutboxPublisher,
        signing: SignInvoice,
        dispatch: DispatchInvoice,
    ) -> None:
        self._turns = turns
        self._outbox = outbox
        self._signing = signing
        self._dispatch = dispatch

    def process(
        self,
        key: StateKey,
        environment: FiscalEnvironment,
        revision: int,
        *,
        lane: DispatchLane = DispatchLane.INTERACTIVE,
    ) -> OutboxEffectOutcome:
        try:
            return self._outbox.apply_effect(
                key,
                environment,
                revision,
                lambda intent: self._prepare(intent, environment, lane),
                operation=INVOICE_OPERATION,
            )
        except StaleFiscalGeneration:
            return OutboxEffectOutcome.IGNORED

    def _prepare(
        self, intent: OutboxIntent, environment: FiscalEnvironment, lane: DispatchLane
    ) -> OutboxEffect:
        document = self._turns.load(
            DocumentProgress(
                AdmissionTarget(intent.message.issuer_id, environment),
                intent.message.resource_id,
                intent.revision,
            ),
            include_newer=True,
        )
        if document is not None and document.progress.revision > intent.revision:
            return _retire_superseded_turn(document.progress)
        if document is not None and (
            document.status == FiscalStatus.NUMBER_CLAIMED or document.granted_signing
        ):
            return self._signing.prepare(document)
        if document is not None and document.status in {
            FiscalStatus.SIGNED,
            FiscalStatus.SUBMITTING,
        }:
            lane = lane_for(document.progress.identifier, lane)
            return self._dispatch.prepare(document, lane)
        return self._turns.prepare(document)


def _retire_superseded_turn(current: DocumentProgress) -> OutboxEffect:
    condition = StateCondition(
        equal={
            "issuerId": current.target.issuer_id,
            "fiscalEnvironment": current.target.environment,
            "revision": current.revision,
        }
    )
    return OutboxEffect((StateCheck(document_header_key(current.identifier), (condition,)),))
