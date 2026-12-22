import json
from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock, patch

import pytest
from lxml import etree

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.close_rejected_case import CloseRejectedCase
from invoicing.application.admission.credit_note_limit import RESERVED_CREDIT_CENTS
from invoicing.application.admission.credit_tax_bases import INVOICE_VAT_BASE, RESERVED_VAT_BASE
from invoicing.application.admission.family_gate import CREDIT_NOTE_ENABLED
from invoicing.application.admission.invoice_request import MODIFIED_DOCUMENT_ID
from invoicing.application.admission.retention_window import FINAL_AT
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_worker import DeliveryWorker
from invoicing.application.dispatch.rejection_monitor import CORRECTION_DEADLINE, RejectionMonitor
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.series.grant_state import GrantState
from invoicing.application.series.series_document import SeriesDocument
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.composition import close_rejected_case
from invoicing.domain.dispatch.correction_class import CorrectionClass
from invoicing.domain.dispatch.return_code import ReturnCode
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from tests.acceptance.test_authorization_poller import _authorize_queue, _start
from tests.acceptance.test_credit_note import (
    CREDIT_BUYER,
    SOURCE,
    _authorized_invoice,
    _delivery_source,
    _fifteen_percent_line,
    _intent_for,
    _note_payload,
    _post_note,
    _process_fiscal,
)
from tests.acceptance.test_delivery_guards import GuardRig
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_series_turn import CUT, SERIES
from tests.acceptance.test_sign_invoice import PAYLOAD, SigningTestRig
from tests.acceptance.test_soap_dispatch import _signed
from tests.acceptance.test_soap_dispatch import rig as rig
from tests.fakes.authorized_document import authorize_received as _authorize_received
from tests.fakes.authorized_document import authorizer as _authorizer
from tests.fakes.authorized_document import entry as _entry
from tests.fakes.authorized_document import poller as _poller
from tests.fakes.authorized_document import ready as _ready
from tests.fakes.authorized_document import revision_xml as _revision_xml
from tests.fakes.authorized_document import signed_xml as _signed_xml
from tests.fakes.authorized_document import soap as _soap
from tests.fakes.soap_receiver import reception_sequence

CORRECTION_ID = "correction-01"
VAT_FIFTEEN: dict[str, JsonValue] = {"codigo": "2", "codigoPorcentaje": "4", "tarifa": "15"}
ZERO_TAX: dict[str, JsonValue] = {"codigo": "2", "codigoPorcentaje": "0", "tarifa": "0"}
EXTRA_TAX: dict[str, JsonValue] = {"codigo": "3", "codigoPorcentaje": "1", "tarifa": "0"}
ZERO_RATE_LINE: dict[str, JsonValue] = {**_fifteen_percent_line(), "impuestos": [ZERO_TAX]}


@pytest.mark.arch("§4.1 §6.2 P-09")
def test_correction_replay_returns_the_same_revision_with_same_and_new_idempotency_key(
    rig: SigningTestRig,
) -> None:
    document = _returned(rig)
    initial = _correct(rig, document, "retry-same")
    rig.series.clock.advance(timedelta(days=31))
    repeated = _correct(rig, document, "retry-same")
    second_key = _correct(rig, document, "retry-different")

    assert initial.status_code == 202 and json.loads(initial.body)["revision"] == 2
    assert repeated.status_code == second_key.status_code == 202
    assert (
        repeated.headers["Idempotent-Replay"] == second_key.headers["Idempotent-Replay"] == "true"
    )
    assert initial.body == repeated.body == second_key.body


@pytest.mark.arch("§6.2 P-09")
def test_correction_with_changed_content_conflicts_on_correction_id(rig: SigningTestRig) -> None:
    document = _returned(rig)
    assert _correct(rig, document, "before").status_code == 202
    changed = _correct(rig, document, "after", {"razonSocialComprador": "COMPRADOR CORREGIDO"})
    assert (changed.status_code, json.loads(changed.body)["code"]) == (409, "BUSINESS_KEY_CONFLICT")


@pytest.mark.arch("§2.2 §7.2")
@pytest.mark.parametrize(
    "overrides",
    [
        {"secuencial": "000001043"},
        {"fechaEmision": "11/12/2026"},
        {"estab": "002"},
    ],
)
def test_correction_cannot_change_access_key_sequential_or_issue_date(
    rig: SigningTestRig, overrides: dict[str, JsonValue]
) -> None:
    document = _returned(rig)
    rejected = _correct(rig, document, "changes-identity", overrides)
    assert (rejected.status_code, json.loads(rejected.body)["code"]) == (
        422,
        "DOCUMENT_NOT_CORRECTABLE",
    )


@pytest.mark.arch("§5.1 §6")
@pytest.mark.parametrize(("enabled", "code"), [(False, "35"), (True, "65")])
def test_correction_is_rejected_when_the_profile_or_cause_is_not_enabled(
    rig: SigningTestRig, enabled: bool, code: str
) -> None:
    document = _returned(rig, code=code, enabled=enabled)
    rejected = _correct(rig, document, "policy-denied")
    assert (rejected.status_code, json.loads(rejected.body)["code"]) == (
        422,
        "CORRECTION_NOT_ENABLED",
    )


@pytest.mark.arch("§7.2 §7.3 P-05")
def test_nat_52_corrects_and_authorizes_with_its_original_key(
    rig: SigningTestRig,
) -> None:
    document, receiver = _nat_52(rig)
    access_key = rig.access_key(document)
    assert _correct(rig, document, "nat-52").status_code == 202

    receiver.receive.side_effect = None
    receiver.receive.return_value = SriReception(ReceptionStatus.RECEIVED)
    _process_revision(rig, document)
    authorized = _revision_intent(rig, document, "AUTHORIZATION")
    _ready(rig, authorized)
    signed = _revision_xml(rig, access_key)
    poller = _poller(rig, _authorizer(_soap(access_key, _entry(signed))))
    assert poller.process(authorized, SCOPE.environment, 2) is OutboxEffectOutcome.APPLIED

    assert rig.access_key(document) == access_key
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1043
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.AUTHORIZED
    )
    assert _revision_intent(rig, document, DeliveryOperation.INITIAL)


@pytest.mark.arch("§4.1 §6 §7.2")
def test_invoice_correction_replaces_the_vat_bases_of_the_previous_revision(
    rig: SigningTestRig,
) -> None:
    with patch.dict(PAYLOAD, CREDIT_BUYER):
        document, receiver = _nat_52(rig)
        corrected = _correct(
            rig,
            document,
            "change-vat",
            {
                "detalles": [ZERO_RATE_LINE],
                "total": "1.00",
                "pagos": [{"formaPago": "01", "total": "1.00"}],
            },
        )
    assert corrected.status_code == 202
    receiver.receive.side_effect = None
    receiver.receive.return_value = SriReception(ReceptionStatus.RECEIVED)
    _process_revision(rig, document)
    _authorize_received(rig, document, 2)

    rig.patch_profile(StateChanges(assign={CREDIT_NOTE_ENABLED: True}))
    header = rig.series.attributes(document_header_key(document))
    taxed_line = {**_fifteen_percent_line(), "cantidad": "0.50"}
    rejected = _post_note(rig, document, detalles=[taxed_line], total="0.58")
    assert rejected.status_code == 422
    assert json.loads(rejected.body)["code"] == "MODIFIED_DOCUMENT_TAX_RATE_MISMATCH"
    assert f"{INVOICE_VAT_BASE}4#15" not in header
    assert f"{RESERVED_VAT_BASE}4#15" not in header
    assert _post_note(rig, document, detalles=[ZERO_RATE_LINE], total="1.00").status_code == 202


@pytest.mark.arch("§7.2 §7.3 P-05")
def test_signer_rejects_a_correction_revision_before_its_grant_is_held(
    rig: SigningTestRig,
) -> None:
    document = _returned(rig)
    assert _correct(rig, document, "signing-grant").status_code == 202
    grant = SERIES.grant(1042, 2)
    assert rig.series.attributes(grant)["state"] == GrantState.PENDING
    request = replace(rig.request(document), revision=2)

    with pytest.raises(SigningError) as rejected:
        rig.signer.sign(request)
    assert rejected.value.code == SigningErrorCode.SIGNING_SCOPE_MISMATCH

    turn = _revision_intent(rig, document, INVOICE_OPERATION)
    assert rig.series.outbox.publish_pending(turn, SCOPE.environment)
    assert rig.series.worker.process(turn, SCOPE.environment, 2) is OutboxEffectOutcome.APPLIED
    assert rig.series.attributes(grant)["state"] == GrantState.HELD
    assert rig.signer.sign(request)


@pytest.mark.arch("§4.1 §6 §7.2")
@pytest.mark.parametrize("change", ["total", "rate", MODIFIED_DOCUMENT_ID])
def test_credit_note_correction_cannot_change_amount_rates_or_modified_invoice(
    rig: SigningTestRig, change: str
) -> None:
    original = _authorized_invoice(rig)
    line = _fifteen_percent_line()
    details: list[JsonValue] = [{**line, "impuestos": [VAT_FIFTEEN, EXTRA_TAX]}]
    note = _returned_credit_note(rig, original, details)
    invoice = document_header_key(original)
    before = _credit_balance(rig, invoice)
    assert before == {RESERVED_CREDIT_CENTS: 115, f"{RESERVED_VAT_BASE}4#15": 100}

    overrides = _credit_correction_change(change)
    corrected = {**_note_payload(original), "detalles": details, **overrides}
    rejected = _submit_correction(rig, note, "change-credit-note", corrected)

    assert rejected.status_code == 422
    assert json.loads(rejected.body)["code"] == "DOCUMENT_NOT_CORRECTABLE"
    assert _credit_balance(rig, invoice) == before


@pytest.mark.arch("§7.3 P-05")
def test_previous_revision_worker_cannot_sign_submit_authorize_or_deliver_after_a_correction(
    rig: SigningTestRig,
) -> None:
    document = _returned(rig)
    stale = rig.request(document)
    assert _correct(rig, document, "retire-revision").status_code == 202
    delivery = next(
        key
        for key in rig.series.intents(document)
        if rig.series.attributes(key)["operation"] == DeliveryOperation.INITIAL
    )
    progress = DocumentProgress(SCOPE.target, document, 1)
    with pytest.raises(SigningError):
        rig.signer.sign(replace(stale, revision=1))
    assert SeriesDocument.load(rig.series.state, progress) is None
    assert progress.current_header(rig.series.state) is None
    observer = Mock()
    journal = GuardRig().journal
    outbox = rig.series.outbox
    worker = DeliveryWorker(outbox, _delivery_source(rig), journal, observer, rig.series.clock)
    assert (
        worker._prepare(
            _old_intent(rig, delivery), SCOPE.environment, DeliveryOperation.INITIAL
        ).operations
        == ()
    )
    observer.prepare.assert_not_called()
    assert rig.series.attributes(delivery)["revision"] == 1


@pytest.mark.arch("§7.2 §7.3 P-05")
def test_correction_of_1042_is_dispatched_after_1044_without_moving_the_cursor(
    rig: SigningTestRig,
) -> None:
    document = _returned(rig)
    _authorize_queue(rig)
    reception_sequence(rig, *([SriReception(ReceptionStatus.RECEIVED)] * 3))
    tuple(map(lambda number: _dispatch_ordinary(rig, number), (1043, 1044)))
    before = rig.series.attributes(SERIES.counter)

    assert _correct(rig, document, "after-later-numbers").status_code == 202
    _process_revision(rig, document)
    after = rig.series.attributes(SERIES.counter)

    assert after["nextToDispatch"] == before["nextToDispatch"] == 1045
    assert after["lastDispatchedDate"] == before["lastDispatchedDate"]
    _authorize_received(rig, document, 2)
    assert rig.series.attributes(document_header_key(document))["fiscalStatus"] == (
        FiscalStatus.AUTHORIZED
    )


@pytest.mark.arch("§6 §7.2")
def test_closing_a_case_without_correction_releases_the_credit_note_reservation_once(
    rig: SigningTestRig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = _authorized_invoice(rig)
    accepted = _post_note(rig, original)
    assert accepted.status_code == 202
    note = json.loads(accepted.body)["id"]
    header = document_header_key(note)
    rig.series.state.transact(
        (StatePatch(header, StateChanges(assign={"fiscalStatus": FiscalStatus.RETURNED}), ()),)
    )
    runtime = Mock(environment=SCOPE.environment, store=rig.series.state, clock=rig.series.clock)
    monkeypatch.setattr(close_rejected_case, "Runtime", lambda: runtime)
    event = {
        "issuerId": SCOPE.issuer_id,
        "documentId": note,
        "cause": CorrectionClass.NOT_CORRECTABLE,
        "evidenceRef": "case-synthetic",
    }

    with pytest.raises(ValueError, match="Invalid administrative"):
        close_rejected_case.handler(event, None)
    expected = {**event, "operatorRef": "operator-synthetic"}
    assert close_rejected_case.handler(expected, None) == {"closed": True}
    assert close_rejected_case.handler(expected, None) == {"closed": False}
    audit = rig.series.attributes(StateKey(header.partition_key, "CLOSE#rev-1"))
    assert audit["operatorRef"] == "operator-synthetic"
    assert rig.series.attributes(header)["fiscalStatus"] == FiscalStatus.RETURNED
    assert rig.series.attributes(document_header_key(original))[RESERVED_CREDIT_CENTS] == 0


@pytest.mark.arch("§5.1 §15")
def test_deadline_alert_and_incident_use_the_first_rejection_and_do_not_block_correction(
    rig: SigningTestRig,
) -> None:
    document = _returned(rig)
    header = document_header_key(document)
    warning = StateKey(header.partition_key, f"{CORRECTION_DEADLINE}WARNING")
    expired = StateKey(header.partition_key, f"{CORRECTION_DEADLINE}EXPIRED")
    first = rig.series.attributes(header)["firstRejectedAt"]
    due = rig.series.attributes(expired)["dueAt"]
    assert type(first) is int and type(due) is int and due - first == 86_400_000
    monitor_observer = Mock()
    monitor = RejectionMonitor(rig.series.state, monitor_observer)
    rig.series.clock.advance(timedelta(hours=25))

    assert monitor.reconcile(warning, SCOPE.environment)
    assert monitor.reconcile(expired, SCOPE.environment)
    assert not monitor.reconcile(expired, SCOPE.environment)
    assert [call.args[0] for call in monitor_observer.increment.call_args_list] == [
        "CorrectionDeadlineWarning",
        "CorrectionDeadlineExpired",
    ]
    assert _correct(rig, document, "after-deadline").status_code == 202


@pytest.mark.arch("§5.1 §7.3")
def test_code_50_keeps_the_key_and_queries_before_a_second_send_could_return_43(
    rig: SigningTestRig,
) -> None:
    _authorize_queue(rig)
    receiver = reception_sequence(
        rig,
        SriReception(ReceptionStatus.RETURNED, (ReturnCode.INTERNAL_ERROR,)),
        SriReception(ReceptionStatus.RETURNED, (ReturnCode.ACCESS_KEY_REGISTERED,)),
    )
    document, dispatch = _signed(rig)
    access_key = rig.access_key(document)
    assert rig.series.process(dispatch) is OutboxEffectOutcome.APPLIED
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.RECONCILING
    )
    intent = next(
        key
        for key in rig.series.intents(document)
        if rig.series.attributes(key)["operation"] == "AUTHORIZATION"
    )
    signed = _signed_xml(rig, document)
    _ready(rig, intent)
    authority = _authorizer(_soap(access_key, _entry(signed)))

    assert (
        _poller(rig, authority).process(intent, SCOPE.environment, 1) is OutboxEffectOutcome.APPLIED
    )
    assert rig.series.process(dispatch) is OutboxEffectOutcome.ALREADY_DONE
    assert rig.access_key(document) == access_key
    receiver.receive.assert_called_once()
    authority.authorize.assert_called_once()


def _nat_52(rig: SigningTestRig) -> tuple[str, Mock]:
    document, authorization, receiver = _start(rig, received=True)
    rejected = _entry(_signed_xml(rig, document), "NO AUTORIZADO")
    messages = etree.SubElement(rejected, "mensajes")
    etree.SubElement(etree.SubElement(messages, "mensaje"), "identificador").text = "52"
    access_key = rig.access_key(document)
    _ready(rig, authorization)
    poller = _poller(rig, _authorizer(_soap(access_key, rejected)))
    assert poller.process(authorization, SCOPE.environment, 1) is OutboxEffectOutcome.APPLIED
    rig.patch_profile(StateChanges(assign={"correctionEnabled": True}))
    return document, receiver


def _credit_correction_change(change: str) -> dict[str, JsonValue]:
    line = _fifteen_percent_line()
    match change:
        case "total":
            return {"total": "2.15", "detalles": [line, {**line, "impuestos": [EXTRA_TAX]}]}
        case "rate":
            reduced_rate = {**VAT_FIFTEEN, "tarifa": "14.90"}
            return {"detalles": [{**line, "impuestos": [reduced_rate, EXTRA_TAX]}]}
        case _:
            return {MODIFIED_DOCUMENT_ID: SOURCE}


def _returned_credit_note(rig: SigningTestRig, original: str, details: list[JsonValue]) -> str:
    series = replace(SERIES, document_type=DocumentFamily.CREDIT_NOTE)
    rig.series.initializer.execute(series, CUT)
    reception_sequence(rig, SriReception(ReceptionStatus.RETURNED, ("35",)))
    accepted = _post_note(rig, original, detalles=details)
    assert accepted.status_code == 202
    document = accepted.headers["Location"].rsplit("/", 1)[-1]
    (initial,) = rig.series.intents(document)
    _process_fiscal(rig, initial)
    signing = _intent_for(rig, document, INVOICE_OPERATION, skip=initial)
    _process_fiscal(rig, signing)
    dispatch = next(
        key
        for key in rig.series.intents(document)
        if rig.series.attributes(key)["state"] == IntentStatus.PENDING
        and rig.series.attributes(key)["operation"] == INVOICE_OPERATION
    )
    rig.series.clock.advance(timedelta(seconds=2))
    _process_fiscal(rig, dispatch)
    fields = rig.series.attributes(document_header_key(document))
    assert fields["fiscalStatus"] == FiscalStatus.RETURNED
    rig.patch_profile(StateChanges(assign={"correctionEnabled": True}))
    return document


def _credit_balance(rig: SigningTestRig, invoice: StateKey) -> dict[str, object]:
    return {
        field: value
        for field, value in rig.series.attributes(invoice).items()
        if field == RESERVED_CREDIT_CENTS or field.startswith(RESERVED_VAT_BASE)
    }


def _dispatch_ordinary(rig: SigningTestRig, sequential: int) -> None:
    identifier = rig.series.admit(sequential)
    rig.series.clock.advance(timedelta(seconds=2))

    def process(_stage: int) -> None:
        key = next(
            key
            for key in rig.series.intents(identifier)
            if rig.series.attributes(key)["operation"] == INVOICE_OPERATION
            and rig.series.attributes(key)["state"] != IntentStatus.DONE
        )
        assert rig.series.outbox.publish_pending(key, SCOPE.environment)
        assert rig.series.worker.process(key, SCOPE.environment, 1) is OutboxEffectOutcome.APPLIED

    tuple(map(process, range(3)))
    _authorize_received(rig, identifier, 1)


def _old_intent(rig: SigningTestRig, key: StateKey) -> OutboxIntent:
    row = rig.series.state.get_strong(key)
    assert row is not None
    intent = OutboxIntent.read(row, SCOPE.environment)
    assert intent is not None
    return intent


def _returned(rig: SigningTestRig, *, code: str = "35", enabled: bool = True) -> str:
    reception_sequence(rig, SriReception(ReceptionStatus.RETURNED, (code,)))
    document, dispatch = _signed(rig)
    assert rig.series.process(dispatch) is OutboxEffectOutcome.APPLIED
    rig.patch_profile(StateChanges(assign={"correctionEnabled": enabled}))
    return document


def _correct(
    rig: SigningTestRig, document: str, key: str, overrides: dict[str, JsonValue] | None = None
) -> HttpResponse:
    return _submit_correction(rig, document, key, {**PAYLOAD, **(overrides or {})})


def _submit_correction(
    rig: SigningTestRig, document: str, key: str, payload: dict[str, JsonValue]
) -> HttpResponse:
    body = {
        "correctionId": CORRECTION_ID,
        "baseRevision": 1,
        "document": payload,
    }
    request = HttpRequest(
        "POST",
        f"/v1/documents/{document}/corrections",
        {"Idempotency-Key": key},
        json.dumps(body),
    )
    return rig.series.invoice.correct(SCOPE, document, request)


def _revision_intent(rig: SigningTestRig, document: str, operation: str) -> StateKey:
    return next(
        key
        for key in rig.series.intents(document)
        if rig.series.attributes(key)["revision"] == 2
        and rig.series.attributes(key)["operation"] == operation
        and rig.series.attributes(key)["state"] != IntentStatus.DONE
    )


def _process_revision(rig: SigningTestRig, document: str) -> None:
    def process(_stage: int) -> None:
        key = _revision_intent(rig, document, INVOICE_OPERATION)
        assert rig.series.outbox.publish_pending(key, SCOPE.environment)
        assert rig.series.worker.process(key, SCOPE.environment, 2) is OutboxEffectOutcome.APPLIED

    tuple(map(process, range(3)))


@pytest.mark.arch("§7.4 §7.5")
@pytest.mark.parametrize("transition", ["authorized", "not_authorized", "conflict", "closed"])
def test_terminal_transitions_record_final_at(rig: SigningTestRig, transition: str) -> None:
    series = rig.series
    match transition:
        case "authorized":
            document = _authorized_invoice(rig)
        case "not_authorized":
            document, _receiver = _nat_52(rig)
        case "conflict":
            document = series.admit(1042)
            later = StateChanges(assign={"lastDispatchedDate": "2026-12-11"})
            series.state.transact((StatePatch(SERIES.counter, later),))
            assert series.start(document) == OutboxEffectOutcome.APPLIED
        case "closed":
            document = _returned(rig)
            assert CloseRejectedCase(series.state, series.clock).execute(
                SCOPE.target,
                document,
                CorrectionClass.NOT_CORRECTABLE,
                "synthetic-case",
                operator="synthetic-operator",
            )
        case _:
            pytest.fail("Unknown transition")
    assert (
        series.attributes(document_header_key(document))[FINAL_AT] == series.clock.now().isoformat()
    )


@pytest.mark.arch("§7.4 §7.5")
def test_correction_clears_final_at(rig: SigningTestRig) -> None:
    document, _receiver = _nat_52(rig)
    header = document_header_key(document)
    assert FINAL_AT in rig.series.attributes(header)
    assert _correct(rig, document, "retention").status_code == 202
    assert FINAL_AT not in rig.series.attributes(header)
