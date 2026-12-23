import json
from datetime import timedelta
from functools import partial
from unittest.mock import patch

import pytest
from reportlab import rl_config
from reportlab.lib.rl_accel import escapePDF

from invoicing.adapters.email.delivery_notice_fields import delivery_notice_fields
from invoicing.adapters.email.signed_invoice_fields import signed_invoice_fields
from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_source import DeliverySource
from invoicing.application.delivery.notice_email_template import NoticeEmailTemplate
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.templates.authorization_notice import AUTHORIZATION_CONFIRMED
from invoicing.application.templates.render_invoice_email import render_invoice_email
from invoicing.application.templates.template_archive import TemplateArchive
from invoicing.application.templates.template_catalog import TemplateCatalog
from invoicing.application.templates.template_channel import TemplateChannel
from invoicing.application.templates.template_publication import TemplatePublication
from invoicing.application.templates.template_revision import TemplateRevision
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_changes import StateChanges
from tests.acceptance.test_authorization_poller import _authorize_queue
from tests.acceptance.test_credit_note import (
    _delivery_source,
    _delivery_worker,
    _intent_for,
    _process_fiscal,
)
from tests.acceptance.test_delivery_guards import GuardRig
from tests.acceptance.test_delivery_safety import RECIPIENT
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_invoice_correction import _process_revision, _submit_correction
from tests.acceptance.test_sign_invoice import ISSUER, SigningTestRig
from tests.acceptance.test_withholding_schema import (
    PAYLOAD,
    RETENTION,
    SUPPORT,
    _signed_withholding,
)
from tests.fakes.authorized_document import authorize_received as _authorize_received
from tests.fakes.authorized_document import revision_xml as _revision_xml
from tests.fakes.authorized_document import signed_xml as _signed_xml
from tests.fakes.signing_identity import generate_identity as _generate_identity
from tests.fakes.soap_receiver import reception_sequence
from tests.integration.acceptance_stores import AcceptanceStores
from tools.preview_delivery_templates import email_template

TITLE = "Comprobante de retención electrónico"
RECEIPT: dict[str, JsonValue] = {
    **PAYLOAD,
    "deliveryEmail": RECIPIENT,
    "docsSustento": [
        {
            **SUPPORT,
            "retenciones": [
                RETENTION,
                {
                    **RETENTION,
                    "codigoRetencion": "304",
                    "porcentajeRetener": "2.50",
                    "valorRetenido": "2.50",
                },
            ],
        },
        {
            **SUPPORT,
            "codDocSustento": "03",
            "retenciones": [{**RETENTION, "codigo": "2", "codigoRetencion": "9"}],
            "numDocSustento": "001001000000002",
            "fechaEmisionDocSustento": "02/12/2026",
        },
    ],
}


@pytest.fixture
def delivery() -> GuardRig:
    return GuardRig()


@pytest.fixture
def rig(delivery: GuardRig) -> SigningTestRig:
    fixture = SigningTestRig(
        _generate_identity(), AcceptanceStores(delivery.state, delivery.objects)
    )
    fixture.series.clock.advance(timedelta(hours=6))
    return fixture


@pytest.fixture
def signed(rig: SigningTestRig) -> bytes:
    return _signed_xml(rig, _signed_withholding(rig, RECEIPT))


@pytest.mark.arch("§2 §10.5")
def test_withholding_ride_lists_each_support_and_total(signed: bytes) -> None:
    with patch.object(rl_config, "pageCompression", 0):
        pdf = InvoiceRide().render(signed)
    assert pdf.startswith(b"%PDF-")
    assert all(
        value.encode() in pdf
        for value in (
            "EMISOR SINTETICO",
            "SUJETO SINTETICO",
            "TEST-07",
            "12/2026",
            "Parte relacionada",
            "(NO)",
            "Factura",
            escapePDF("Liquidación de compra".encode("cp1252")),
            "Renta",
            "IVA",
            "100.00",
            "10.00",
            "001001000000001",
            "001001000000002",
            "02/12/2026",
            "304",
            "2.50",
            "Total retenido",
            "22.50",
            "RUC Proveedor",
            ISSUER.provider_ruc,
        )
    )


@pytest.mark.arch("§9 §10.5")
def test_withholding_template_uses_profile_title_and_total(signed: bytes) -> None:
    fields = signed_invoice_fields(signed, authorized=True)
    rendered = render_invoice_email(email_template(), fields)
    assert fields.total == "22.50" and fields.customer_name == "SUJETO SINTETICO"
    assert TITLE in rendered.subject and TITLE in rendered.html and TITLE in rendered.text
    assert ">Total retenido</th>" in rendered.html and "Total retenido: USD 22.50" in rendered.text
    assert "USD 22.50" in rendered.html and "USD 22.50" in rendered.text


def _dispatch_withholding(rig: SigningTestRig, reception: SriReception) -> str:
    _authorize_queue(rig)
    reception_sequence(rig, reception)
    document = _signed_withholding(rig, RECEIPT)
    return _dispatch_signed(rig, document)


def _dispatch_signed(rig: SigningTestRig, document: str) -> str:
    dispatch = next(
        key
        for key in rig.series.intents(document)
        if rig.series.attributes(key)["state"] == IntentStatus.PENDING
        and rig.series.attributes(key)["operation"] == INVOICE_OPERATION
    )
    rig.series.clock.advance(timedelta(seconds=2))
    _process_fiscal(rig, dispatch)
    return document


def _published_email(delivery: GuardRig, source: DeliverySource) -> NoticeEmailTemplate:
    archive = TemplateArchive(delivery.objects)
    catalog = TemplateCatalog(delivery.state, archive)
    scope = TemplateScope(SCOPE.environment, SCOPE.issuer_id)
    catalog.ensure_owner(scope, "fixture")
    catalog.save_draft(scope, "fixture", TemplateRevision(1, email_template()))
    catalog.publish(scope, "fixture", TemplatePublication(TemplateChannel.EMAIL, 1, 0, "operator"))
    return NoticeEmailTemplate(
        catalog,
        archive,
        delivery.journal,
        partial(delivery_notice_fields, source.signed_content),
    )


@pytest.mark.arch("§9 §10.2 §10.5")
def test_withholding_is_delivered_by_the_shared_worker(
    rig: SigningTestRig, delivery: GuardRig
) -> None:
    document = _dispatch_withholding(rig, SriReception(ReceptionStatus.RECEIVED))
    _authorize_received(rig, document, 1)
    source = _delivery_source(rig)
    template = _published_email(delivery, source)
    outbox, worker = _delivery_worker(delivery, source, template)
    operation = DeliveryOperation.INITIAL
    intent = _intent_for(rig, document, operation)
    assert outbox.publish_pending(intent, SCOPE.environment)
    assert worker.process(intent, SCOPE.environment, 1, operation) == OutboxEffectOutcome.APPLIED
    delivery.sender.send.assert_called_once()
    sent = delivery.sender.send.call_args.args[0]
    assert sent.recipient == RECIPIENT and TITLE in sent.content.subject
    assert "USD 22.50" in sent.content.text
    assert AUTHORIZATION_CONFIRMED.label in sent.content.subject
    archived = delivery.journal.restore(DocumentProgress(SCOPE.target, document, 1), "initial-rev1")
    assert archived is not None and archived.family is DocumentFamily.WITHHOLDING
    assert archived.authorized and archived.attachments == sent.attachments
    authorization, pdf = archived.attachments
    header = rig.series.attributes(document_header_key(document))
    assert authorization.key == header["authorizedKey"]
    assert authorization.version_id == header["authorizedVersionId"]
    ride = delivery.objects.get(pdf.key, version_id=pdf.version_id)
    assert ride is not None and ride.content.startswith(b"%PDF-")


@pytest.fixture
def returned(rig: SigningTestRig) -> str:
    document = _dispatch_withholding(rig, SriReception(ReceptionStatus.RETURNED, ("35",)))
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.RETURNED
    )
    rig.patch_profile(StateChanges(assign={"correctionEnabled": True}))
    return document


@pytest.mark.arch("§4.1 §6.2 §7.2 P-05")
def test_withholding_correction_reissues_with_the_same_access_key(
    rig: SigningTestRig, returned: str
) -> None:
    key = rig.access_key(returned)
    corrected = _submit_correction(
        rig, returned, "correct-withholding", {**RECEIPT, "parteRel": "SI"}
    )
    assert corrected.status_code == 202 and json.loads(corrected.body)["revision"] == 2
    reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    _process_revision(rig, returned)
    _authorize_received(rig, returned, 2)
    assert rig.access_key(returned) == key
    assert b"<parteRel>SI</parteRel>" in _revision_xml(rig, key)
    assert (
        rig.series.attributes(document_header_key(returned))["fiscalStatus"]
        == FiscalStatus.AUTHORIZED
    )


@pytest.mark.arch("§4.1 §6.2 §9")
def test_withholding_correction_requires_the_family_gate(
    rig: SigningTestRig, returned: str
) -> None:
    rig.patch_profile(StateChanges(assign={"withholdingEnabled": False}))
    admissions = rig.series.objects.list_prefix("admissions/", limit=20).objects
    assert admissions
    rejected = _submit_correction(rig, returned, "correct-withholding", RECEIPT)
    assert (rejected.status_code, json.loads(rejected.body)) == (
        403,
        {"code": "WITHHOLDING_DISABLED"},
    )
    assert rig.series.objects.list_prefix("admissions/", limit=20).objects == admissions


@pytest.mark.arch("§2 §4.1 §7.2")
@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"parteRel": "INVALID"}, (400, "INVALID_REQUEST")),
        ({"secuencial": "000000008"}, (422, "DOCUMENT_NOT_CORRECTABLE")),
        ({"fechaEmision": "09/12/2026"}, (422, "DOCUMENT_NOT_CORRECTABLE")),
    ],
)
def test_withholding_correction_preserves_policy_and_identity(
    rig: SigningTestRig, returned: str, changes: dict[str, JsonValue], expected: tuple[int, str]
) -> None:
    rejected = _submit_correction(rig, returned, "invalid-withholding", {**RECEIPT, **changes})
    assert (rejected.status_code, json.loads(rejected.body)["code"]) == expected
