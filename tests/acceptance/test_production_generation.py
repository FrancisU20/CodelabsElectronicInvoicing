import json
from dataclasses import replace
from datetime import timedelta
from enum import StrEnum
from unittest.mock import Mock

import pytest

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.authorization.authorization_settings import AUTHORIZATION_OPERATION
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.signing_request import SigningRequest
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_authorization_poller import _authorize_queue
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_series_turn import CUT, SERIES
from tests.acceptance.test_sign_invoice import CERTIFICATE, ISSUER, PAYLOAD, PROFILE, SigningTestRig
from tests.acceptance.test_soap_dispatch import rig as rig
from tests.fakes.authorized_document import poller as _poller
from tests.fakes.soap_receiver import reception_sequence

PRODUCTION = FiscalEnvironment.PRODUCTION
PRODUCTION_SCOPE = replace(SCOPE, environment=PRODUCTION)
PRODUCTION_PROFILE = StateKey(PROFILE.partition_key, f"PROFILE#{PRODUCTION}")
STALE_WORK = "StaleGenerationWork"


class Stage(StrEnum):
    SIGN = "sign"
    DISPATCH = "dispatch"
    AUTHORIZE = "authorize"


@pytest.mark.arch("§1.1 P-06")
@pytest.mark.parametrize("stage", tuple(Stage))
def test_previous_generation_production_work_cannot_sign_dispatch_or_authorize(
    rig: SigningTestRig, stage: Stage
) -> None:
    _authorize_queue(rig)
    receiver = reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    document = _admit_number_claimed(rig)
    if stage != Stage.SIGN:
        _process(rig, _pending(rig, document, INVOICE_OPERATION))
    if stage == Stage.AUTHORIZE:
        _process(rig, _pending(rig, document, INVOICE_OPERATION))
    receiver.reset_mock()
    authorizer = Mock()
    authorizer.authorize.return_value = None
    _promote(rig)

    _assert_blocked(rig, document, stage, authorizer)

    receiver.receive.assert_not_called()
    authorizer.authorize.assert_not_called()
    assert rig.series.observer.metrics.count(STALE_WORK) == 1


def _assert_blocked(rig: SigningTestRig, document: str, stage: Stage, authorizer: Mock) -> None:
    if stage == Stage.SIGN:
        xml = rig.xml.render(ISSUER, rig.access_key(document), PAYLOAD)
        request = SigningRequest(document, SCOPE.issuer_id, PRODUCTION, xml, revision=1)
        with pytest.raises(SigningError) as rejected:
            rig.signer.sign(request)
        assert rejected.value.code == SigningErrorCode.SIGNING_SCOPE_MISMATCH
        return
    operation = AUTHORIZATION_OPERATION if stage == Stage.AUTHORIZE else INVOICE_OPERATION
    intent = _pending(rig, document, operation)
    assert rig.series.outbox.publish_pending(intent, PRODUCTION)
    if stage == Stage.DISPATCH:
        assert rig.series.worker.process(intent, PRODUCTION, 1) is OutboxEffectOutcome.IGNORED
        return
    rig.series.clock.advance(timedelta(seconds=10))
    poller = _poller(rig, authorizer)
    assert poller.process(intent, PRODUCTION, 1) is OutboxEffectOutcome.IGNORED


def _admit_number_claimed(rig: SigningTestRig) -> str:
    state = rig.series.state
    profile = state.get_strong(PROFILE)
    assert profile is not None
    state.transact(
        (
            StatePut(
                StateItem(
                    PRODUCTION_PROFILE,
                    {**profile.attributes, "activationGeneration": SCOPE.activation_generation},
                )
            ),
        )
    )
    rig.certificates.material[replace(CERTIFICATE, environment=PRODUCTION)] = (
        rig.certificates.material[CERTIFICATE]
    )
    rig.series.initializer.execute(replace(SERIES, environment=PRODUCTION), CUT)
    answer = rig.series.invoice.post(PRODUCTION_SCOPE, "invoice-production", json.dumps(PAYLOAD))
    assert answer.status_code == 202
    document = answer.headers["Location"].rsplit("/", 1)[-1]
    _process(rig, _pending(rig, document, INVOICE_OPERATION))
    assert rig.series.attributes(document_header_key(document))["activationGeneration"] == (
        SCOPE.activation_generation
    )
    return document


def _pending(rig: SigningTestRig, document: str, operation: str) -> StateKey:
    return next(
        key
        for key in rig.series.intents(document)
        if rig.series.attributes(key)["operation"] == operation
        and rig.series.attributes(key)["state"] == IntentStatus.PENDING
    )


def _process(rig: SigningTestRig, intent: StateKey) -> None:
    assert rig.series.outbox.publish_pending(intent, PRODUCTION)
    assert rig.series.worker.process(intent, PRODUCTION, 1) is OutboxEffectOutcome.APPLIED


def _promote(rig: SigningTestRig) -> None:
    rig.series.state.transact(
        (
            StatePatch(
                PRODUCTION_PROFILE,
                StateChanges(assign={"activationGeneration": SCOPE.activation_generation + 1}),
                (),
            ),
        )
    )
