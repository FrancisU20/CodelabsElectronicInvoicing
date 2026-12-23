import json
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from typing import cast
from unittest.mock import Mock, patch

import pytest
from lxml import etree

from invoicing.adapters.email.signed_invoice_fields import signed_invoice_fields
from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_reconciler import AdmissionReconciler
from invoicing.application.admission.admission_records import (
    admission_state_key,
    document_header_key,
)
from invoicing.application.admission.admission_service import AFTER_RESERVATION
from invoicing.application.admission.admission_state import ADMISSION_TIMEOUT
from invoicing.application.admission.credit_note_limit import RESERVED_CREDIT_CENTS
from invoicing.application.admission.family_gate import CREDIT_NOTE_ENABLED
from invoicing.application.admission.invoice_request import CREDIT_NOTE_OPERATION, InvoiceRequest
from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_source import DeliverySource
from invoicing.application.delivery.delivery_worker import DeliveryWorker
from invoicing.application.delivery.guarded_email_sender import GuardedEmailSender
from invoicing.application.delivery.notice_email_template import NoticeEmailTemplate
from invoicing.application.delivery.ride_archive import RideArchive
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.templates.template_archive import TemplateArchive
from invoicing.application.templates.template_revision import TemplateRevision
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.application.templates.template_snapshot import TemplateSnapshot
from invoicing.domain.access_key import AccessKey
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.admission_key import AdmissionKey
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.ports.services.certificate_material import CertificateMaterial
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation
from tests.acceptance.test_authorization_poller import _start
from tests.acceptance.test_delivery_guards import GuardRig
from tests.acceptance.test_delivery_safety import RECIPIENT
from tests.acceptance.test_invoice_admission import SCOPE, _client
from tests.acceptance.test_series_turn import CUT, SERIES
from tests.acceptance.test_sign_invoice import ISSUER, PAYLOAD, SigningTestRig
from tests.acceptance.test_sign_invoice import identity as identity
from tests.fakes.authorized_document import authorizer as _authorizer
from tests.fakes.authorized_document import entry as _entry
from tests.fakes.authorized_document import poller as _poller
from tests.fakes.authorized_document import ready as _ready
from tests.fakes.authorized_document import signed_xml as _signed_xml
from tests.fakes.authorized_document import soap as _soap
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_queue import MemoryQueue
from tests.fakes.memory_state_store import MemoryStateStore
from tests.integration.acceptance_stores import AcceptanceStores
from tools.preview_delivery_templates import ride_template

SOURCE = "00000000000000000000000001"
SEQUENCE = "000001042"
BRANDED_PDF = b"%PDF-branded"
CREDIT_BUYER: dict[str, JsonValue] = {
    "tipoIdentificacionComprador": "06",
    "identificacionComprador": "TEST-BUYER-01",
    "razonSocialComprador": "COMPRADOR SINTETICO",
}
CERTIFICATION_DATE = "10/12/2026"
NUMERIC_CODE = "12345678"
CREDIT_SCOPE = "credit-note"
INVOICE_FIXTURE_HASH = (
    "d58cb94d6b2bfe74473f964f23eeae5d4481d10038cbbe3aadedcb08aaf7dd5c",
    "c14n-v1:16e21edba92503617cfcbbd8205292132d23d9b80e4acbe91bc385504885e9e7",
    "7c2e888b7eb7e6c2ef5ec5723fde29eb3769f4e7e7cf0ea2336fce38705aa9b8",
)


@pytest.mark.arch("§4.1")
def test_invoice_admission_key_digest_xml_and_replay_keep_original_contract(
    identity: tuple[CertificateMaterial, str],
) -> None:
    invoice = InvoiceRequest.from_payload(
        SCOPE, "invoice-signing", cast("dict[str, PayloadValue]", PAYLOAD)
    )
    xml = SriInvoiceXml().render(ISSUER, invoice.number.access_key(NUMERIC_CODE), invoice.payload)
    assert (invoice.admission_key, invoice.digest, sha256(xml).hexdigest()) == INVOICE_FIXTURE_HASH
    assert _provider_rucs(xml) == [ISSUER.provider_ruc]
    rig = SigningTestRig(identity)
    admitted, _ = rig.admit()
    replay = rig.series.invoice.post(SCOPE, "invoice-signing", json.dumps(PAYLOAD))
    assert replay.status_code == 202 and replay.headers["Idempotent-Replay"] == "true"
    assert json.loads(replay.body)["id"] == admitted


@pytest.mark.arch("§2.2 §7.3")
@pytest.mark.parametrize("provider_ruc", ["", "123", "999999999900X"])
def test_invoice_render_rejects_an_invalid_provider_ruc(provider_ruc: str) -> None:
    invoice = InvoiceRequest.from_payload(
        SCOPE, "invoice-signing", cast("dict[str, PayloadValue]", PAYLOAD)
    )
    issuer = replace(ISSUER, provider_ruc=provider_ruc)

    with pytest.raises(SigningError):
        SriInvoiceXml().render(issuer, invoice.number.access_key(NUMERIC_CODE), invoice.payload)


def _provider_rucs(xml: bytes) -> list[str | None]:
    fields = etree.fromstring(xml).findall('infoAdicional/campoAdicional[@nombre="RUC Proveedor"]')
    return [field.text for field in fields]


@pytest.mark.arch("§6 §9 P-07")
@pytest.mark.parametrize(
    ("variant", "status", "code"),
    [
        ("disabled", 403, "CREDIT_NOTE_DISABLED"),
        ("missing", 404, "MODIFIED_DOCUMENT_NOT_FOUND"),
        ("issuer", 404, "MODIFIED_DOCUMENT_NOT_FOUND"),
        ("environment", 404, "MODIFIED_DOCUMENT_NOT_FOUND"),
        ("unsigned", 422, "MODIFIED_DOCUMENT_NOT_AUTHORIZED"),
        ("legacy", 503, "ADMISSION_UNAVAILABLE"),
    ],
)
def test_credit_note_rejects_disabled_or_ineligible_documents(
    identity: tuple[CertificateMaterial, str], variant: str, status: int, code: str
) -> None:
    rig = SigningTestRig(identity)
    if variant != "disabled":
        rig.patch_profile(StateChanges(assign={CREDIT_NOTE_ENABLED: True}))
    if variant != "missing":
        _source(rig, variant)
    response = _post_note(rig)
    assert (response.status_code, json.loads(response.body)["code"]) == (status, code)
    assert rig.series.objects.list_prefix("admissions/", limit=1).objects == ()


@pytest.mark.arch("§4.1 §6 §7.2")
@pytest.mark.parametrize(
    "buyer",
    [
        {"tipoIdentificacionComprador": "08"},
        {"identificacionComprador": "TEST-BUYER-02"},
    ],
)
def test_credit_note_rejects_a_buyer_different_from_the_modified_invoice(
    identity: tuple[CertificateMaterial, str], buyer: dict[str, JsonValue]
) -> None:
    rig = SigningTestRig(identity)
    original = _authorized_invoice(rig)
    _assert_note_rejected_before_reservation(
        rig, original, "MODIFIED_DOCUMENT_BUYER_MISMATCH", buyer
    )


@pytest.mark.arch("§4.1 §6 §7.2")
def test_credit_note_rejects_a_value_above_the_modified_invoice_total(
    identity: tuple[CertificateMaterial, str],
) -> None:
    rig = SigningTestRig(identity)
    original = _authorized_invoice(rig)
    details = PAYLOAD["detalles"]
    assert isinstance(details, list) and isinstance(details[0], dict)
    _assert_note_rejected_before_reservation(
        rig,
        original,
        "MODIFIED_DOCUMENT_VALUE_EXCEEDED",
        {"total": "2.30", "detalles": [{**details[0], "cantidad": "2.00"}]},
    )


@pytest.mark.arch("§4.1 §6 §7.5")
def test_credit_note_validates_against_the_header_after_the_admission_anchor_expires(
    identity: tuple[CertificateMaterial, str],
) -> None:
    objects = MemoryObjectStore()
    rig = SigningTestRig(identity, AcceptanceStores(MemoryStateStore(), objects))
    original = _authorized_invoice(rig)
    header = rig.series.attributes(document_header_key(original))
    objects.expire(
        f"admissions/{SCOPE.environment}/{SCOPE.issuer_id}/{header['admissionKey']}/anchor.json",
        at=max(objects.retention.values()),
    )

    mismatch = _post_note(rig, original, identificacionComprador="TEST-BUYER-02")
    assert (mismatch.status_code, json.loads(mismatch.body)["code"]) == (
        422,
        "MODIFIED_DOCUMENT_BUYER_MISMATCH",
    )
    accepted = _post_note(rig, original)
    assert accepted.status_code == 202


@pytest.mark.arch("§4.1 §6.2")
def test_credit_note_limit_is_atomic_when_two_admissions_compete(
    identity: tuple[CertificateMaterial, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = SigningTestRig(identity)
    original = _authorized_invoice(rig)
    competing = _competing_note(monkeypatch, rig, original, {})
    rejected = _post_note(rig, original)
    assert len(competing) == 1 and competing[0].status_code == 202
    assert (rejected.status_code, json.loads(rejected.body)["code"]) == (
        422,
        "MODIFIED_DOCUMENT_VALUE_EXCEEDED",
    )
    replay = _post_note(
        rig,
        original,
        transport_key="replayed-note",
        externalId="second-note",
        secuencial="000001043",
    )
    assert replay.status_code == 202 and replay.headers["Idempotent-Replay"] == "true"
    assert rig.series.attributes(document_header_key(original))[RESERVED_CREDIT_CENTS] == 115


@pytest.mark.arch("§4.1")
def test_credit_note_reconciler_releases_an_abandoned_reservation_once(
    identity: tuple[CertificateMaterial, str],
) -> None:
    rig = SigningTestRig(identity)
    original = _authorized_invoice(rig)
    series = rig.series
    normal_handler = series.invoice
    series.invoice = _client(
        series.objects,
        series.state,
        MemoryFaultInjector(frozenset({AFTER_RESERVATION})),
        series.clock,
    )
    with pytest.raises(InjectedFault):
        _post_note(rig, original)
    series.invoice = normal_handler
    series.clock.advance(ADMISSION_TIMEOUT + timedelta(seconds=1))
    reconciler = AdmissionReconciler(
        series.state, series.objects, series.clock, MemoryFaultInjector(), observer=series.observer
    )
    admission = AdmissionKey(
        SCOPE.environment, SCOPE.issuer_id, SCOPE.client_id, CREDIT_NOTE_OPERATION, CREDIT_SCOPE
    )
    key = admission_state_key(admission.encode())

    assert reconciler.reconcile(key, SCOPE.environment)
    assert not reconciler.reconcile(key, SCOPE.environment)
    assert series.attributes(document_header_key(original))[RESERVED_CREDIT_CENTS] == 0
    assert _post_note(rig, original, transport_key="new-admission").status_code == 202


@pytest.mark.arch("§6.2")
def test_credit_note_reusing_an_invoice_external_id_conflicts(
    identity: tuple[CertificateMaterial, str],
) -> None:
    rig = SigningTestRig(identity)
    original = _authorized_invoice(rig)
    response = _post_note(rig, original, externalId=PAYLOAD["externalId"])
    assert (response.status_code, json.loads(response.body)["code"]) == (
        409,
        "BUSINESS_KEY_CONFLICT",
    )


@pytest.mark.arch("§4.1 §6")
def test_credit_note_rejects_a_final_consumer_invoice(
    identity: tuple[CertificateMaterial, str],
) -> None:
    rig = SigningTestRig(identity)
    original = _authorized_invoice(
        rig,
        {field: PAYLOAD[field] for field in CREDIT_BUYER},
    )
    _assert_note_rejected_before_reservation(rig, original, "MODIFIED_DOCUMENT_NOT_CREDITABLE", {})


@pytest.mark.arch("§4.1 §6")
def test_credit_note_rejects_a_tax_rate_absent_from_the_invoice(
    identity: tuple[CertificateMaterial, str],
) -> None:
    rig = SigningTestRig(identity)
    original = _authorized_invoice(rig, _historical_invoice())
    _assert_note_rejected_before_reservation(
        rig,
        original,
        "MODIFIED_DOCUMENT_TAX_RATE_MISMATCH",
        {"detalles": [{**_fifteen_percent_line(), "cantidad": "0.50"}], "total": "0.58"},
    )
    accepted = _post_note(rig, original, detalles=[_historical_line()], total="1.12")
    assert accepted.status_code == 202


@pytest.mark.arch("§4.1 §6.2")
def test_credit_note_limit_is_enforced_per_tax_rate_under_concurrency(
    identity: tuple[CertificateMaterial, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = SigningTestRig(identity)
    invoice = _historical_invoice()
    invoice.update(
        detalles=[_historical_line(), _fifteen_percent_line()],
        total="2.27",
        pagos=[{"formaPago": "01", "total": "2.27"}],
    )
    original = _authorized_invoice(rig, invoice)
    note: dict[str, JsonValue] = {"detalles": [_historical_line()], "total": "1.12"}
    competing = _competing_note(monkeypatch, rig, original, note)

    rejected = _post_note(rig, original, transport_key=CREDIT_SCOPE, **note)

    assert [accepted.status_code for accepted in competing] == [202]
    assert (rejected.status_code, json.loads(rejected.body)["code"]) == (
        422,
        "MODIFIED_DOCUMENT_VALUE_EXCEEDED",
    )
    assert rig.series.attributes(document_header_key(original))[RESERVED_CREDIT_CENTS] == 112


@pytest.mark.arch("§4.1 §7.2")
def test_credit_note_conflict_releases_its_reserved_amount_once(
    identity: tuple[CertificateMaterial, str],
) -> None:
    rig = SigningTestRig(identity)
    original = _authorized_invoice(rig)
    series = replace(SERIES, document_type=DocumentFamily.CREDIT_NOTE)
    rig.series.initializer.execute(series, CUT)
    rig.series.objects.put_if_absent(series.claim(int(SEQUENCE)), b'{"outcome":"VOIDED"}')
    response = _post_note(rig, original)
    assert response.status_code == 202
    note = json.loads(response.body)["id"]
    (intent,) = rig.series.intents(note)
    _process_fiscal(rig, intent)

    assert rig.series.attributes(document_header_key(note))["fiscalStatus"] == FiscalStatus.CONFLICT
    assert rig.series.process(intent) is OutboxEffectOutcome.ALREADY_DONE
    assert rig.series.attributes(document_header_key(original))[RESERVED_CREDIT_CENTS] == 0
    assert (
        _post_note(
            rig, original, transport_key="new-note", externalId="new-note", secuencial="000001043"
        ).status_code
        == 202
    )


def _competing_note(
    monkeypatch: pytest.MonkeyPatch, rig: SigningTestRig, original: str, note: dict[str, JsonValue]
) -> list[HttpResponse]:
    state = rig.series.state
    transact = state.transact
    competing: list[HttpResponse] = []

    def interleave(operations: tuple[StateOperation, ...]) -> None:
        if not competing and any(
            isinstance(operation, StatePatch)
            and RESERVED_CREDIT_CENTS in operation.changes.increment
            for operation in operations
        ):
            monkeypatch.setattr(state, "transact", transact)
            competing.append(
                _post_note(
                    rig,
                    original,
                    transport_key="second-note",
                    externalId="second-note",
                    secuencial="000001043",
                    **note,
                )
            )
        transact(operations)

    monkeypatch.setattr(state, "transact", interleave)
    return competing


def _historical_invoice() -> dict[str, JsonValue]:
    return {
        "detalles": [_historical_line()],
        "total": "1.12",
        "pagos": [{"formaPago": "01", "total": "1.12"}],
    }


def _historical_line() -> dict[str, JsonValue]:
    return {
        **_fifteen_percent_line(),
        "impuestos": [{"codigo": "2", "codigoPorcentaje": "2", "tarifa": "12"}],
    }


def _fifteen_percent_line() -> dict[str, JsonValue]:
    details = PAYLOAD["detalles"]
    assert isinstance(details, list) and isinstance(details[0], dict)
    return details[0]


@pytest.mark.arch("§4.1 §2.2 §10.5")
def test_credit_note_admission_signs_and_delivers_through_shared_workers(
    identity: tuple[CertificateMaterial, str],
) -> None:
    delivery = GuardRig()
    rig = SigningTestRig(identity, AcceptanceStores(delivery.state, delivery.objects))
    original = _authorized_invoice(rig)
    rig.series.initializer.execute(replace(SERIES, document_type=DocumentFamily.CREDIT_NOTE), CUT)
    response = _post_note(rig, original)
    assert response.status_code == 202
    document = json.loads(response.body)["id"]
    (initial,) = rig.series.intents(document)
    _process_fiscal(rig, initial)
    signing = _intent_for(rig, document, "INVOICE", skip=initial)
    _process_fiscal(rig, signing)
    assert AccessKey.decode(rig.access_key(document)).document_type == DocumentFamily.CREDIT_NOTE
    rig.patch_profile(StateChanges(assign={CREDIT_NOTE_ENABLED: False}))
    replay = _post_note(rig, original)
    assert (
        json.loads(replay.body)["id"] == document and replay.headers["Idempotent-Replay"] == "true"
    )

    source = _branded_source(rig)
    progress = DocumentProgress(SCOPE.target, document, 1)
    signed = source.signed_content(progress)
    rig.xml.validate_signed(signed, rig.access_key(document))
    assert b"<numDocModificado>001-001-000001042</numDocModificado>" in signed
    fields = signed_invoice_fields(signed, authorized=True)
    assert fields.total == PAYLOAD["total"]
    assert fields.total_label == "Total"
    assert fields.document_title == "Nota de crédito electrónica"
    assert _provider_rucs(signed) == [ISSUER.provider_ruc]
    _deliver(rig, delivery, source, progress)


def _source(rig: SigningTestRig, variant: str) -> None:
    original = InvoiceRequest.from_payload(
        SCOPE, "invoice-signing", cast("dict[str, PayloadValue]", PAYLOAD)
    )
    rig.series.state.transact(
        (
            StatePut(
                StateItem(
                    document_header_key(SOURCE),
                    {
                        "issuerId": "unrelated-issuer" if variant == "issuer" else SCOPE.issuer_id,
                        "fiscalEnvironment": FiscalEnvironment.PRODUCTION
                        if variant == "environment"
                        else SCOPE.environment,
                        "fiscalStatus": FiscalStatus.SIGNED
                        if variant == "unsigned"
                        else FiscalStatus.AUTHORIZED,
                        "accessKey": original.number.access_key(NUMERIC_CODE),
                    },
                )
            ),
        )
    )


def _authorized_invoice(rig: SigningTestRig, overrides: dict[str, JsonValue] | None = None) -> str:
    rig.patch_profile(StateChanges(assign={CREDIT_NOTE_ENABLED: True}))
    with patch.dict(PAYLOAD, {**CREDIT_BUYER, **(overrides or {})}):
        document, intent, _receiver = _start(rig, received=True)
    reply = _soap(rig.access_key(document), _entry(_signed_xml(rig, document)))
    _ready(rig, intent)
    assert (
        _poller(rig, _authorizer(reply)).process(intent, SCOPE.environment, 1)
        == OutboxEffectOutcome.APPLIED
    )
    assert rig.series.attributes(document_header_key(document))["fiscalStatus"] == (
        FiscalStatus.AUTHORIZED
    )
    return document


def _assert_note_rejected_before_reservation(
    rig: SigningTestRig, original: str, expected_code: str, note: dict[str, JsonValue]
) -> None:
    series = replace(SERIES, document_type=DocumentFamily.CREDIT_NOTE)
    rig.series.initializer.execute(series, CUT)
    anchors = rig.series.objects.list_prefix("admissions/", limit=10).objects
    counter = rig.series.state.get_strong(series.counter)
    sequential = int(SEQUENCE)

    response = _post_note(rig, original, transport_key=CREDIT_SCOPE, **note)

    assert (response.status_code, json.loads(response.body)["code"]) == (422, expected_code)
    assert rig.series.objects.list_prefix("admissions/", limit=10).objects == anchors
    assert rig.series.state.get_strong(series.counter) == counter
    assert rig.series.state.get_strong(series.number(sequential)) is None
    assert rig.series.objects.get(series.claim(sequential)) is None


def _post_note(
    rig: SigningTestRig,
    modified_document: str = SOURCE,
    *,
    transport_key: str = CREDIT_SCOPE,
    **overrides: JsonValue,
) -> HttpResponse:
    payload = {**_note_payload(modified_document), **overrides}
    return rig.series.invoice.handle(
        SCOPE,
        HttpRequest(
            "POST",
            f"/v1/issuers/{SCOPE.issuer_id}/credit-notes",
            {"Idempotency-Key": transport_key},
            json.dumps(payload),
        ),
    )


def _note_payload(modified_document: str) -> dict[str, JsonValue]:
    return {
        **{field: value for field, value in PAYLOAD.items() if field not in {"pagos", "placa"}},
        **CREDIT_BUYER,
        "documentType": DocumentFamily.CREDIT_NOTE,
        "externalId": CREDIT_SCOPE,
        "secuencial": SEQUENCE,
        "fechaEmision": CERTIFICATION_DATE,
        "modifiedDocumentId": modified_document,
        "deliveryEmail": RECIPIENT,
        "motivo": "Ajuste sintético",
    }


def _intent_for(
    rig: SigningTestRig, document: str, operation: str, *, skip: StateKey | None = None
) -> StateKey:
    return next(
        key
        for key in rig.series.intents(document)
        if key != skip and rig.series.attributes(key).get("operation") == operation
    )


def _process_fiscal(rig: SigningTestRig, intent: StateKey) -> None:
    assert rig.series.outbox.publish_pending(intent, SCOPE.environment)
    assert rig.series.process(intent) == OutboxEffectOutcome.APPLIED


def _delivery_source(rig: SigningTestRig) -> DeliverySource:
    return DeliverySource(
        rig.series.state,
        rig.series.objects,
        AdmissionJournal(rig.series.objects),
        RideArchive(rig.series.objects, InvoiceRide()),
    )


def _branded_source(rig: SigningTestRig) -> DeliverySource:
    objects = rig.series.objects
    scope = TemplateScope(SCOPE.environment, SCOPE.issuer_id)
    revision = TemplateRevision(1, ride_template())
    branded = Mock(render=Mock(return_value=BRANDED_PDF))
    return DeliverySource(
        rig.series.state,
        objects,
        AdmissionJournal(objects),
        RideArchive(objects, InvoiceRide(), Mock(return_value=branded)),
        Mock(
            evidence=Mock(
                return_value=TemplateArchive(objects).save(TemplateSnapshot(scope, revision))
            )
        ),
    )


def _deliver(
    rig: SigningTestRig, delivery: GuardRig, source: DeliverySource, progress: DocumentProgress
) -> None:
    outbox, worker = _delivery_worker(delivery, source)
    intent = _intent_for(rig, progress.identifier, DeliveryOperation.INITIAL)
    assert outbox.publish_pending(intent, SCOPE.environment)
    assert worker.process(intent, SCOPE.environment, 1, DeliveryOperation.INITIAL) == (
        OutboxEffectOutcome.APPLIED
    )
    delivery.sender.send.assert_called_once()
    archived = delivery.journal.restore(progress, "initial-rev1")
    assert archived is not None and archived.family is DocumentFamily.CREDIT_NOTE
    ride = delivery.objects.get(archived.attachments[1].key)
    assert ride is not None and ride.content == BRANDED_PDF


@pytest.mark.arch("§2.2 §6.2")
def test_credit_note_admission_digest_and_xml_keep_original_contract() -> None:
    request = InvoiceRequest.from_payload(
        SCOPE,
        "schema-compatibility",
        cast("dict[str, PayloadValue]", _note_payload(SOURCE)),
        DocumentFamily.CREDIT_NOTE,
    )
    payload = {
        **request.payload,
        "numDocModificado": "001-001-000001042",
        "fechaEmisionDocSustento": CERTIFICATION_DATE,
    }
    xml = SriInvoiceXml().render(ISSUER, request.number.access_key(NUMERIC_CODE), payload)
    assert (request.admission_key, request.digest, sha256(xml).hexdigest()) == (
        "d296e143c34b05f0e36a3b92f45e377eaf918e1aa9fcc2f13e3cc6201ce46361",
        "c14n-v1:cdbdc2c3fccdbd86b6bbc618ad37cf9bcb94a41e7654c73a962247a70890417b",
        "f48bf218e30480be532c6bec5de74fe2483d73d8b38250c24a7d81a601e25ef4",
    )


@pytest.mark.arch("§6 §9")
@pytest.mark.parametrize("setting", [False, "true", 1])
def test_credit_note_family_gate_preserves_its_disabled_code(
    identity: tuple[CertificateMaterial, str], setting: bool | str | int
) -> None:
    rig = SigningTestRig(identity)
    rig.patch_profile(
        StateChanges(assign={CREDIT_NOTE_ENABLED: setting, "withholdingEnabled": True})
    )
    response = _post_note(rig)
    assert (response.status_code, json.loads(response.body)) == (
        403,
        {"code": "CREDIT_NOTE_DISABLED"},
    )


def _delivery_worker(
    delivery: GuardRig, source: DeliverySource, template: NoticeEmailTemplate | None = None
) -> tuple[OutboxPublisher, DeliveryWorker]:
    guard = GuardedEmailSender(
        delivery.state,
        delivery.control,
        delivery.suppressions,
        delivery.factories,
        dev=False,
        allowlist={SCOPE.issuer_id: frozenset({RECIPIENT})},
        environment=SCOPE.environment,
        clock=delivery.clock,
    )
    outbox = OutboxPublisher(
        delivery.state,
        MemoryQueue(),
        delivery.clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=delivery.observer,
        delivery_queue=MemoryQueue(),
    )
    notice = DeliverNotice(
        delivery.journal,
        guard,
        delivery.clock,
        delivery.observer,
        store=delivery.state,
        attempts=delivery.index,
        email_template=template,
    )
    worker = DeliveryWorker(outbox, source, delivery.journal, notice, delivery.clock)
    return outbox, worker
