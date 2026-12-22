from datetime import date, timedelta
from unittest.mock import Mock, patch

import pytest

from contract.public_operations import PUBLIC_OPERATIONS
from invoicing.application.admission.admission_reconciler import AdmissionReconciler
from invoicing.application.admission.admission_records import admission_state_key
from invoicing.application.admission.admission_service import AFTER_RESERVATION
from invoicing.application.admission.invoice_size_guard import InvoiceSizeGuard
from invoicing.application.admission.invoice_size_limits import UNSIGNED_XML_BYTES
from invoicing.application.document_effects import append_feed
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.feed.feed_event_type import FeedEventType
from invoicing.application.series.initialize_series import InitializeSeries
from invoicing.application.series.numbering_mode import NumberingMode
from invoicing.application.series.series_cut import SeriesCut
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.series.series_identity import MAX_SEQUENTIAL
from invoicing.domain.hashing.admission_key import AdmissionKey
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.http_response import HttpResponse
from invoicing.ports.services.injected_fault import InjectedFault
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_series_turn import SERIES
from tests.contracts.public_api_rig import FIXTURE_DOCUMENT, PublicApiRig
from tests.contracts.public_contract import (
    Node,
    assert_documented,
    content,
    examples,
    node,
    operation,
    violations,
)
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_state_store import MemoryStateStore

CREATE, READ, DOWNLOAD, CHANGES, SNAPSHOT = (
    PUBLIC_OPERATIONS[name].route
    for name in ("createInvoice", "getDocument", "createDownloadUrl", "listChanges", "getSnapshot")
)
ADMITTED = {"externalId": "sale-fixture", "admissionKey": "fixture-key"}
LINE_TEXTS = (("codigoPrincipal", 25), ("codigoAuxiliar", 25), ("descripcion", 300))
BUYER_TEXTS = (("razonSocialComprador", 300), ("identificacionComprador", 20), ("placa", 20))


def _example(name: str = "externalNumbering") -> Node:
    return node(examples(node(operation("createInvoice"), "requestBody"))[name])


def _with_text(field: str, value: str) -> Node:
    invoice = {**_example(), "tipoIdentificacionComprador": "06"}
    if field not in dict(LINE_TEXTS):
        return {**invoice, field: value}
    match invoice["detalles"]:
        case [dict(line), *_]:
            return {**invoice, "detalles": [{**line, field: value}]}
        case _:
            raise AssertionError(field)


def _assert_rejected(name: str, reply: HttpResponse, code: str) -> None:
    body = assert_documented(name, reply)
    assert body == {"code": code}
    assert body in examples(node(operation(name), "responses", str(reply.status_code))).values()


def _allows(payload: Node) -> bool:
    schema = node(content(node(operation("createInvoice"), "requestBody")), "schema")
    return not violations(schema, payload)


def _automatic_example() -> Node:
    return {**_example("automaticNumbering"), "fechaEmision": "09/12/2026"}


def _automatic(last: int) -> PublicApiRig:
    rig = PublicApiRig()
    cut = SeriesCut(last, date(2026, 12, 9), "synthetic-cut")
    InitializeSeries(rig.store).execute(SERIES, cut, mode=NumberingMode.AUTOMATIC)
    return rig


@pytest.mark.parametrize(("field", "limit"), [*LINE_TEXTS, *BUYER_TEXTS])
def test_text_limits_match_the_schema(field: str, limit: int) -> None:
    replies = {
        size: (_allows(payload), PublicApiRig().call(CREATE, payload).status_code)
        for size in (limit, limit + 1)
        for payload in (_with_text(field, "x" * size),)
    }
    assert replies == {limit: (True, 202), limit + 1: (False, 400)}


@pytest.mark.parametrize("text", ["two\nlines", "tab\there", "fixed\u00a0space", "zero\u200bwidth"])
@pytest.mark.parametrize("field", [name for name, _ in (*LINE_TEXTS, *BUYER_TEXTS)])
def test_unprintable_text_is_outside_the_schema(field: str, text: str) -> None:
    payload = _with_text(field, text)
    assert not _allows(payload)
    assert PublicApiRig().call(CREATE, payload).status_code == 400


@pytest.mark.parametrize(
    "change", [{"deliveryEmail": ""}, {"deliveryEmail": "abc"}, {"fechaEmision": "10/12/2126"}]
)
def test_mail_and_year_outside_the_schema_are_rejected(change: Node) -> None:
    payload = {**_example(), **change}
    assert not _allows(payload)
    assert PublicApiRig().call(CREATE, payload).status_code == 400


def test_automatic_numbering_example_is_accepted_and_then_numbered() -> None:
    rig = _automatic(1041)
    created = rig.call(CREATE, _automatic_example())
    assert created.status_code == 202
    assert "secuencial" not in node(assert_documented("createInvoice", created))
    rig.header(SCOPE.issuer_id, **ADMITTED, sequential=1042, numberingMode=NumberingMode.AUTOMATIC)
    numbered = node(assert_documented("getDocument", rig.call(READ)))
    assert numbered["secuencial"] == "000001042"


def test_exhausted_series_is_documented() -> None:
    reply = _automatic(MAX_SEQUENTIAL).call(CREATE, _automatic_example())
    _assert_rejected("createInvoice", reply, "SERIES_EXHAUSTED")


def test_reused_identifiers_are_documented() -> None:
    rig = PublicApiRig()
    assert rig.call(CREATE, _example()).status_code == 202
    changed = {**_example(), "note": "changed"}
    _assert_rejected("createInvoice", rig.call(CREATE, changed), "IDEMPOTENCY_KEY_REUSED")
    other = rig.call(CREATE, changed, key="request-2")
    _assert_rejected("createInvoice", other, "BUSINESS_KEY_CONFLICT")


def test_interrupted_admission_is_documented_until_abandoned() -> None:
    rig = PublicApiRig(MemoryFaultInjector(frozenset({AFTER_RESERVATION})))
    with pytest.raises(InjectedFault):
        rig.call(CREATE, _example())
    pending = rig.call(CREATE, _example(), key="request-2")
    _assert_rejected("createInvoice", pending, "ADMISSION_IN_PROGRESS")
    rig.clock.advance(timedelta(minutes=16))
    key = AdmissionKey(
        SCOPE.environment, SCOPE.issuer_id, SCOPE.client_id, "INVOICE", "request-1"
    ).encode()
    reconciler = AdmissionReconciler(
        rig.store, rig.objects, rig.clock, MemoryFaultInjector(), observer=rig.observer
    )
    assert reconciler.reconcile(admission_state_key(key), SCOPE.environment)
    _assert_rejected("createInvoice", rig.call(CREATE, _example()), "ADMISSION_ABANDONED")


def test_oversized_document_is_documented() -> None:
    xml = Mock(render=Mock(return_value=bytes(UNSIGNED_XML_BYTES + 1)))
    guard = InvoiceSizeGuard(MemoryStateStore(), xml)
    with patch("invoicing.application.admission.invoice_size_guard.read_invoice_issuer"):
        reply = PublicApiRig(validate_size=guard.validate).call(CREATE, _example())
    _assert_rejected("createInvoice", reply, "DOCUMENT_TOO_LARGE")


def test_conflict_reason_is_documented() -> None:
    rig = PublicApiRig()
    reason = SeriesErrorCode.EXHAUSTED
    rig.header(SCOPE.issuer_id, **ADMITTED, fiscalStatus=FiscalStatus.CONFLICT, errorCode=reason)
    document = node(assert_documented("getDocument", rig.call(READ)))
    assert document == {"id": FIXTURE_DOCUMENT, "fiscalStatus": "CONFLICT", "errorCode": reason}


def test_missing_number_and_notice_are_documented_in_the_feed() -> None:
    rig = PublicApiRig()
    document = DocumentProgress(SCOPE.target, FIXTURE_DOCUMENT, 1)
    missing = append_feed(
        rig.store, document, FiscalStatus.ACCEPTED, rig.clock.now(), missing_sequential=1042
    )
    rig.store.transact(missing)
    notice = append_feed(
        rig.store,
        document,
        FiscalStatus.AUTHORIZED,
        rig.clock.now(),
        event_type=FeedEventType.DELIVERY_DEFERRED,
    )
    rig.store.transact(notice)
    events = node(assert_documented("listChanges", rig.call(CHANGES)))["events"]
    assert isinstance(events, list)
    first, second = map(node, events)
    assert first["missingSequential"] == 1042
    assert second["eventType"] == "DELIVERY_DEFERRED"


@pytest.mark.parametrize("name", ["getDocument", "createDownloadUrl"])
def test_pending_document_of_the_pilot_is_documented(name: str) -> None:
    rig = PublicApiRig()
    rig.header(SCOPE.issuer_id, fiscalStatus=FiscalStatus.ADMISSION_PENDING)
    rig.handler._pilot_issuer = SCOPE.issuer_id
    payload: JsonValue = {"variant": "signed"}
    reply = rig.call(PUBLIC_OPERATIONS[name].route, payload)
    _assert_rejected(name, reply, "ADMISSION_NOT_CONFIRMED")


def test_missing_file_is_documented() -> None:
    reply = PublicApiRig().call(DOWNLOAD, {"variant": "ride"})
    _assert_rejected("createDownloadUrl", reply, "ARTIFACT_NOT_AVAILABLE")


@pytest.mark.parametrize(("name", "route"), [("listChanges", CHANGES), ("getSnapshot", SNAPSHOT)])
def test_blank_issuer_is_documented(name: str, route: str) -> None:
    reply = PublicApiRig().call(route.replace("{issuerId}", "%20"))
    _assert_rejected(name, reply, "INVALID_REQUEST")
