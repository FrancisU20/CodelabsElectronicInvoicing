import json
from dataclasses import replace
from datetime import timedelta
from gzip import compress, decompress
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.serialization import pkcs12

from invoicing.adapters.signing.scoped_xml_signer import CERTIFICATE_CACHE_TTL, ScopedXmlSigner
from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.adapters.signing.sri_signature_verifier import verify_signature
from invoicing.adapters.signing.xml_parser import parse_invoice
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.series.series_turn_worker import SeriesTurnWorker
from invoicing.application.signing.sign_invoice import AFTER_INVOICE_XML, SignInvoice
from invoicing.application.signing.signed_invoice_archive import SignedInvoiceArchive
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.domain.access_key import AccessKey
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.services.certificate_material import CertificateMaterial
from invoicing.ports.services.certificate_scope import CertificateScope
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.services.invoice_issuer import InvoiceIssuer
from invoicing.ports.services.rimpe_profile import RimpeProfile
from invoicing.ports.services.signing_request import SigningRequest
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_value import StateValue
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_series_turn import CUT, SERIES, SeriesTestRig
from tests.fakes.memory_certificate_store import MemoryCertificateStore
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.signing_identity import generate_identity as _generate_identity
from tests.integration.acceptance_stores import AcceptanceStores

PROFILE = StateKey(f"ISSUER#{SCOPE.issuer_id}", f"PROFILE#{SCOPE.environment}")
CERTIFICATE = CertificateScope(SCOPE.issuer_id, SCOPE.environment, "v1")

ISSUER = InvoiceIssuer(
    SCOPE.issuer_ruc,
    "EMISOR SINTETICO",
    "DIRECCION SINTETICA",
    "9999999999001",
    False,
    RimpeProfile.ENTREPRENEUR,
)
PAYLOAD: dict[str, JsonValue] = {
    "documentType": "01",
    "externalId": "sale-signing-test",
    "total": "1.15",
    "placa": "TEST001",
    "estab": "001",
    "ptoEmi": "001",
    "secuencial": "000001042",
    "fechaEmision": "10/12/2026",
    "tipoIdentificacionComprador": "07",
    "razonSocialComprador": "CONSUMIDOR FINAL",
    "identificacionComprador": "9999999999999",
    "detalles": [
        {
            "codigoPrincipal": "SERVICE",
            "codigoAuxiliar": "ROUTE",
            "descripcion": "SERVICIO SINTETICO",
            "cantidad": "1.00",
            "precioUnitario": "1.00",
            "descuento": "0.00",
            "impuestos": [{"codigo": "2", "codigoPorcentaje": "4", "tarifa": "15"}],
        }
    ],
    "pagos": [{"formaPago": "01", "total": "1.15"}],
}


class SigningTestRig:
    def __init__(
        self, identity: tuple[CertificateMaterial, str], stores: AcceptanceStores | None = None
    ) -> None:
        self.series = SeriesTestRig(stores)
        self.xml = SriInvoiceXml()
        self.xml_spy = Mock(wraps=self.xml, spec=SriInvoiceXml)
        self.certificates = MemoryCertificateStore()
        self.certificates.material[CERTIFICATE], self.fingerprint = identity
        self.signer = ScopedXmlSigner(
            self.series.state,
            self.certificates,
            self.series.clock,
            self.xml,
            observer=self.series.observer,
        )
        self.signer_spy = Mock(wraps=self.signer, spec=ScopedXmlSigner)
        self.use_worker(MemoryFaultInjector())
        self.series.initializer.execute(SERIES, CUT)
        self.series.state.transact(
            (
                StatePut(
                    StateItem(
                        PROFILE,
                        {
                            "ruc": ISSUER.ruc,
                            "businessName": ISSUER.business_name,
                            "headOffice": ISSUER.head_office,
                            "providerRuc": ISSUER.provider_ruc,
                            "accountingRequired": ISSUER.accounting_required,
                            "rimpeProfile": ISSUER.rimpe,
                            "certificateStatus": "ACTIVE",
                            "activeCertificateVersion": CERTIFICATE.version,
                            "activeCertificateFingerprint": self.fingerprint,
                        },
                    ),
                    (),
                ),
            )
        )

    def use_worker(self, faults: MemoryFaultInjector) -> None:
        signing = SignInvoice(
            self.series.state,
            AdmissionJournal(self.series.objects),
            self.xml_spy,
            self.signer_spy,
            archive=SignedInvoiceArchive(self.series.objects, self.xml),
            clock=self.series.clock,
            observer=self.series.observer,
            faults=faults,
        )
        self.series.worker = SeriesTurnWorker(
            self.series.turns, self.series.outbox, signing, self.series.dispatch
        )

    def admit(self) -> tuple[str, StateKey]:
        answer = self.series.invoice.post(SCOPE, "invoice-signing", json.dumps(PAYLOAD))
        assert answer.status_code == 202
        document = answer.headers["Location"].rsplit("/", 1)[-1]
        (pending,) = self.series.intents(document)
        return document, pending

    def adjudicate(self) -> tuple[str, StateKey]:
        document, initial = self.admit()
        assert self.series.outbox.publish_pending(initial, SCOPE.environment)
        assert self.series.process(initial) == OutboxEffectOutcome.APPLIED
        (signing,) = tuple(key for key in self.series.intents(document) if key != initial)
        return document, signing

    def access_key(self, document: str) -> str:
        value = self.series.attributes(document_header_key(document))["accessKey"]
        assert isinstance(value, str)
        return value

    def request(self, document: str, *, access_key: str | None = None) -> SigningRequest:
        envelope = self.xml.render(ISSUER, access_key or self.access_key(document), PAYLOAD)
        return SigningRequest(document, SCOPE.issuer_id, SCOPE.environment, envelope, revision=1)

    def patch_profile(self, fields: StateChanges) -> None:
        self.series.state.transact((StatePatch(PROFILE, fields, ()),))


@pytest.fixture(scope="module")
def identity() -> tuple[CertificateMaterial, str]:
    return _generate_identity()


@pytest.fixture
def rig(identity: tuple[CertificateMaterial, str]) -> SigningTestRig:
    return SigningTestRig(identity)


@pytest.mark.arch("§2.2")
def test_number_claim_persists_access_key_and_enqueues_the_next_step(rig: SigningTestRig) -> None:
    document, pending = rig.adjudicate()

    value = rig.access_key(document)
    key = AccessKey.decode(value)
    assert len(value) == 49 and value.isascii() and value.isdecimal()
    assert value[:8] == "10122026"
    assert (key.document_type, key.issuer_tax_id, key.fiscal_environment) == ("01", SERIES.ruc, "1")
    assert (key.establishment, key.emission_point, key.sequential, key.emission_type) == (
        "001",
        "001",
        "000001042",
        "1",
    )
    assert rig.series.attributes(pending)["state"] == IntentStatus.PENDING


@pytest.mark.arch("§2.2")
def test_interrupted_claim_leaves_no_access_key(rig: SigningTestRig) -> None:
    document, pending = rig.admit()
    assert rig.series.outbox.publish_pending(pending, SCOPE.environment)
    rig.series.arm_write_conflicts(1)

    assert rig.series.process(pending) == OutboxEffectOutcome.RETRY
    assert "accessKey" not in rig.series.attributes(document_header_key(document))
    assert rig.series.intents(document) == (pending,)

    assert rig.series.process(pending) == OutboxEffectOutcome.APPLIED
    value = rig.access_key(document)
    assert rig.series.process(pending) == OutboxEffectOutcome.ALREADY_DONE
    assert rig.access_key(document) == value
    assert len(rig.series.intents(document)) == 2


@pytest.mark.arch("§2.2")
def test_signing_retry_reuses_the_persisted_access_key(rig: SigningTestRig) -> None:
    document, pending = rig.adjudicate()
    rig.use_worker(MemoryFaultInjector(frozenset({AFTER_INVOICE_XML})))
    assert rig.series.outbox.publish_pending(pending, SCOPE.environment)

    with pytest.raises(InjectedFault):
        rig.series.process(pending)
    rig.signer_spy.sign.assert_not_called()
    assert rig.series.process(pending) == OutboxEffectOutcome.APPLIED

    access_key = rig.access_key(document)
    assert [call.args[1] for call in rig.xml_spy.render.call_args_list] == [access_key, access_key]
    original = rig.series.objects.get(
        f"signed/{SCOPE.environment}/{SCOPE.issuer_id}/{access_key}/rev-1.xml.gz"
    )
    assert original is not None
    root = parse_invoice(decompress(original.content))
    assert root.findtext("infoTributaria/claveAcceso") == access_key
    assert root.findtext("infoFactura/placa") == "TEST001"
    assert root.findtext("detalles/detalle/codigoAuxiliar") == "ROUTE"
    assert root.findtext("infoTributaria/contribuyenteRimpe") == "CONTRIBUYENTE RÉGIMEN RIMPE"
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"] == FiscalStatus.SIGNED
    )


@pytest.mark.arch("§2")
def test_popular_business_profile_fails_closed_before_signing(rig: SigningTestRig) -> None:
    rig.patch_profile(StateChanges(assign={"rimpeProfile": RimpeProfile.POPULAR}))
    document, pending = rig.adjudicate()
    assert rig.series.outbox.publish_pending(pending, SCOPE.environment)

    assert rig.series.process(pending) == OutboxEffectOutcome.RETRY

    header = rig.series.attributes(document_header_key(document))
    assert header["errorCode"] == SigningErrorCode.RIMPE_PROFILE_NOT_ENABLED
    assert "SigningBlocked" in rig.series.observer.metrics
    assert header["fiscalStatus"] == FiscalStatus.NUMBER_CLAIMED
    rig.xml_spy.validate.assert_not_called()
    rig.signer_spy.sign.assert_not_called()
    assert (
        rig.series.objects.get(
            f"signed/{SCOPE.environment}/{SCOPE.issuer_id}/{rig.access_key(document)}/rev-1.xml.gz"
        )
        is None
    )


@pytest.mark.arch("§1.1")
@pytest.mark.parametrize("mismatch", ["access-key", "xml"])
def test_signer_rejects_an_environment_mismatch(rig: SigningTestRig, mismatch: str) -> None:
    document, _pending = rig.adjudicate()
    request = rig.request(document)
    if mismatch == "access-key":
        access_key = replace(
            AccessKey.decode(rig.access_key(document)), fiscal_environment="2"
        ).encode()
        rig.series.state.transact(
            (
                StatePatch(
                    document_header_key(document),
                    StateChanges(assign={"accessKey": access_key}),
                    (),
                ),
            )
        )
        request = rig.request(document, access_key=access_key)
    else:
        request = replace(
            request,
            unsigned_xml=request.unsigned_xml.replace(
                b"<ambiente>1</ambiente>", b"<ambiente>2</ambiente>"
            ),
        )

    with pytest.raises(SigningError, match=SigningErrorCode.SIGNING_SCOPE_MISMATCH):
        rig.signer.sign(request)

    assert rig.certificates.accesses == []


@pytest.mark.arch("P-07")
def test_signer_rejects_cross_issuer_document_before_reading_certificate(
    rig: SigningTestRig,
) -> None:
    document, _pending = rig.adjudicate()
    request = replace(rig.request(document), issuer_id="other-issuer")

    with pytest.raises(SigningError, match=SigningErrorCode.SIGNING_SCOPE_MISMATCH):
        rig.signer.sign(request)

    assert rig.certificates.accesses == []


@pytest.mark.arch("P-07")
def test_signer_checks_active_version_and_fingerprint_on_a_warm_instance(
    rig: SigningTestRig,
) -> None:
    document, _pending = rig.adjudicate()
    request = rig.request(document)
    assert rig.signer.sign(request)
    rotated = replace(CERTIFICATE, version="v2")
    new_material, new_fingerprint = _generate_identity()
    rig.patch_profile(
        StateChanges(
            assign={
                "activeCertificateVersion": rotated.version,
                "activeCertificateFingerprint": new_fingerprint,
            }
        )
    )
    rig.certificates.material[rotated] = rig.certificates.material[CERTIFICATE]

    with pytest.raises(SigningError, match=SigningErrorCode.CERTIFICATE_NOT_ACTIVE):
        rig.signer.sign(request)

    rig.certificates.material[rotated] = new_material
    assert rig.signer.sign(request)
    assert rig.certificates.accesses == [CERTIFICATE, rotated, rotated]


def _interrupt_after_signing(rig: SigningTestRig) -> tuple[str, StateKey]:
    document, pending = rig.adjudicate()
    assert rig.series.outbox.publish_pending(pending, SCOPE.environment)

    def sign_and_interrupt(request: SigningRequest) -> bytes:
        content = rig.signer.sign(request)
        rig.series.arm_write_conflicts(1)
        return content

    rig.signer_spy.sign.side_effect = sign_and_interrupt
    assert rig.series.process(pending) == OutboxEffectOutcome.RETRY
    return document, pending


@pytest.mark.arch("§7.3")
def test_signing_recovers_archived_evidence_without_a_new_signature(rig: SigningTestRig) -> None:
    document, pending = _interrupt_after_signing(rig)
    rig.patch_profile(StateChanges(assign={"certificateStatus": "INACTIVE"}))

    assert rig.series.process(pending) == OutboxEffectOutcome.APPLIED
    assert rig.signer_spy.sign.call_count == 1
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"] == FiscalStatus.SIGNED
    )


def _line_amount(
    price: str, *, discount: str = "0", percentage: str = "0", rate: str = "0"
) -> dict[str, JsonValue]:
    return {
        "codigoPrincipal": "SERVICE",
        "descripcion": "SERVICIO SINTETICO",
        "cantidad": "1",
        "precioUnitario": price,
        "descuento": discount,
        "impuestos": [{"codigo": "2", "codigoPorcentaje": percentage, "tarifa": rate}],
    }


@pytest.mark.arch("§2")
@pytest.mark.parametrize(
    "changes",
    [
        {"detalles": []},
        {"total": "9.99"},
        {"razonSocialComprador": ""},
        {"fechaEmision": "10/12/2100"},
        {
            "total": "0.00",
            "pagos": [{"formaPago": "01", "total": "0.00"}],
            "detalles": [_line_amount("60000000000000.00", discount="60000000000000.00")] * 2,
        },
        {
            "total": "1200000000001.00",
            "pagos": [{"formaPago": "01", "total": "1200000000001.00"}],
            "detalles": [_line_amount("600000000000.11")] * 2
            + [_line_amount("0.68", percentage="4", rate="15")],
        },
    ],
)
def test_unrenderable_invoice_is_rejected_before_the_turn(
    rig: SigningTestRig, changes: dict[str, JsonValue]
) -> None:
    request = rig.series.invoice.post(SCOPE, "invalid-invoice", json.dumps({**PAYLOAD, **changes}))

    assert request.status_code == 400
    assert rig.series.state.get_strong(SERIES.number(1042)) is None
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1042
    assert rig.series.objects.get(SERIES.claim(1042)) is None


@pytest.mark.arch("§7.3")
def test_signing_does_not_complete_a_tampered_archived_invoice(rig: SigningTestRig) -> None:
    document, pending = rig.adjudicate()
    assert rig.series.outbox.publish_pending(pending, SCOPE.environment)
    signed = rig.signer.sign(rig.request(document))
    tampered = signed.replace(b"SERVICIO SINTETICO", b"SERVICIO ALTERADO")
    assert signed != tampered
    path = f"signed/{SCOPE.environment}/{SCOPE.issuer_id}/{rig.access_key(document)}/rev-1.xml.gz"
    rig.series.objects.put_if_absent(path, compress(tampered))

    assert rig.series.process(pending) == OutboxEffectOutcome.RETRY

    header = rig.series.attributes(document_header_key(document))
    assert header["fiscalStatus"] == FiscalStatus.NUMBER_CLAIMED
    assert header["errorCode"] == SigningErrorCode.INVALID_INVOICE
    rig.signer_spy.sign.assert_not_called()


@pytest.mark.arch("Anexo 01 §A1")
def test_invoice_hash_canonicalizes_civil_date_and_fiscal_decimals() -> None:
    source = json.dumps(PAYLOAD)
    alternative = source.replace('"1.00"', '"1.0"').replace('"15"', '"15.00"')
    standard = InvoiceRequest.from_payload(SCOPE, "vector-standard", json.loads(source))
    equivalent = InvoiceRequest.from_payload(SCOPE, "vector-variant", json.loads(alternative))

    assert standard.payload["fechaEmision"] == "2026-12-10"
    assert standard.digest == equivalent.digest
    assert (
        standard.digest
        == "c14n-v1:16e21edba92503617cfcbbd8205292132d23d9b80e4acbe91bc385504885e9e7"
    )


@pytest.mark.arch("§2")
def test_signer_rejects_a_mismatched_schema_version_before_reading_certificate(
    rig: SigningTestRig,
) -> None:
    document, _pending = rig.adjudicate()
    request = rig.request(document)
    invalid = replace(
        request, unsigned_xml=request.unsigned_xml.replace(b'version="2.1.0"', b'version="2.0.0"')
    )

    with pytest.raises(SigningError, match=SigningErrorCode.INVALID_INVOICE):
        rig.signer.sign(invalid)

    assert rig.certificates.accesses == []


@pytest.mark.arch("P-07")
@pytest.mark.parametrize("case", ["suspended", "expired", "weak-key", "suspended-during-read"])
def test_signer_refuses_a_certificate_that_is_not_active(
    rig: SigningTestRig, case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    document, _pending = rig.adjudicate()
    request = rig.request(document)
    match case:
        case "suspended":
            rig.patch_profile(StateChanges(assign={"certificateStatus": "SUSPENDED"}))
        case "expired":
            rig.series.clock.advance(timedelta(days=2))
        case "weak-key":
            material, fingerprint = _generate_identity(key_size=1024)
            rig.certificates.material[CERTIFICATE] = material
            rig.patch_profile(StateChanges(assign={"activeCertificateFingerprint": fingerprint}))
        case "suspended-during-read":
            read = rig.certificates.read

            def read_and_suspend(scope: CertificateScope) -> CertificateMaterial:
                material = read(scope)
                rig.patch_profile(StateChanges(assign={"certificateStatus": "SUSPENDED"}))
                return material

            monkeypatch.setattr(rig.certificates, "read", read_and_suspend)

    with pytest.raises(SigningError, match=SigningErrorCode.CERTIFICATE_NOT_ACTIVE):
        rig.signer.sign(request)


@pytest.mark.arch("P-07")
@pytest.mark.parametrize(
    "case", ["revision", "status", "sequential", "access-key", "signed", "other-issuer"]
)
def test_signer_rejects_a_request_outside_the_document_binding(
    rig: SigningTestRig, case: str
) -> None:
    document, _pending = rig.adjudicate()
    request = _outside_document_binding(rig, rig.request(document), case)

    with pytest.raises(SigningError, match=SigningErrorCode.SIGNING_SCOPE_MISMATCH):
        rig.signer.sign(request)

    assert rig.certificates.accesses == []


def _outside_document_binding(
    rig: SigningTestRig, request: SigningRequest, case: str
) -> SigningRequest:
    content = request.unsigned_xml
    match case:
        case "revision":
            return replace(request, revision=2)
        case "status":
            rig.series.state.transact(
                (
                    StatePatch(
                        document_header_key(request.document_id),
                        StateChanges(assign={"fiscalStatus": FiscalStatus.SIGNED}),
                        (),
                    ),
                )
            )
            return request
        case "sequential":
            return replace(
                request,
                unsigned_xml=content.replace(
                    b"<secuencial>000001042</secuencial>", b"<secuencial>000001043</secuencial>"
                ),
            )
        case "access-key":
            access_key = rig.access_key(request.document_id)
            key = AccessKey.decode(access_key)
            numeric_code = f"{(int(key.numeric_code) + 1) % 10**8:08d}"
            changed = replace(key, numeric_code=numeric_code).encode()
            return replace(
                request, unsigned_xml=content.replace(access_key.encode(), changed.encode())
            )
        case "signed":
            return replace(
                request,
                unsigned_xml=content.replace(
                    b"</factura>",
                    b'<ds:Signature xmlns:ds="http://www.w3.org/2000/09/xmldsig#"/></factura>',
                ),
            )
        case "other-issuer":
            return _request_with_another_issuer(rig, request)
        case _:
            raise AssertionError("Unknown binding test case")


def _request_with_another_issuer(rig: SigningTestRig, request: SigningRequest) -> SigningRequest:
    issuer = "issuer-other"
    scope = replace(CERTIFICATE, issuer_id=issuer)
    material, fingerprint = _generate_identity()
    rig.certificates.material[scope] = material
    profile = {
        **rig.series.attributes(PROFILE),
        "ruc": "9999999998001",
        "certificateStatus": "ACTIVE",
        "activeCertificateVersion": scope.version,
        "activeCertificateFingerprint": fingerprint,
    }
    rig.series.state.transact(
        (
            StatePut(
                StateItem(StateKey(f"ISSUER#{issuer}", PROFILE.sort_key), profile),
                (),
            ),
        )
    )
    return replace(request, issuer_id=issuer)


@pytest.mark.arch("§8")
def test_signer_reuses_certificate_material_while_the_profile_is_unchanged(
    rig: SigningTestRig,
) -> None:
    document, _pending = rig.adjudicate()
    request = rig.request(document)

    assert rig.signer.sign(request)
    assert rig.signer.sign(request)
    assert rig.certificates.accesses == [CERTIFICATE]

    rig.patch_profile(StateChanges(assign={"certificateStatus": "SUSPENDED"}))
    with pytest.raises(SigningError, match=SigningErrorCode.CERTIFICATE_NOT_ACTIVE):
        rig.signer.sign(request)
    assert rig.certificates.accesses == [CERTIFICATE]

    rig.patch_profile(StateChanges(assign={"certificateStatus": "ACTIVE"}))
    rig.series.clock.advance(CERTIFICATE_CACHE_TTL + timedelta(seconds=1))
    assert rig.signer.sign(request)
    assert rig.certificates.accesses == [CERTIFICATE, CERTIFICATE]


@pytest.mark.arch("§9")
@pytest.mark.parametrize(
    "policy",
    [
        {"signingRequestId": "obsolete"},
        {"signingCustody": "CLIENT_MANAGED", "custodyVersion": 1},
        {"signingCustody": "CODELABS_MANAGED", "custodyVersion": 2},
        {"signingCustody": "CODELABS_MANAGED"},
        {"signingCustody": "INVALID", "custodyVersion": 1},
        {"signingCustody": "CODELABS_MANAGED", "custodyVersion": True},
    ],
)
def test_signer_rejects_changed_or_invalid_custody_before_key_access(
    rig: SigningTestRig, policy: dict[str, StateValue]
) -> None:
    document, _pending = rig.adjudicate()
    rig.patch_profile(StateChanges(assign=policy))
    with pytest.raises(SigningError, match=SigningErrorCode.SIGNING_SCOPE_MISMATCH):
        rig.signer.sign(rig.request(document))
    assert rig.certificates.accesses == []


@pytest.mark.arch("§9")
def test_signed_invoice_requires_the_original_content_and_registered_certificate(
    rig: SigningTestRig,
) -> None:
    document, _pending = rig.adjudicate()
    request = rig.request(document)
    signed = rig.signer.sign(request)
    material = rig.certificates.material[CERTIFICATE]
    certificate = pkcs12.load_pkcs12(material.pkcs12, material.password).cert
    assert certificate is not None
    altered = request.unsigned_xml.replace(b"SERVICIO SINTETICO", b"OTRO SERVICIO")
    with pytest.raises(SigningError, match=SigningErrorCode.INVALID_INVOICE):
        verify_signature(signed, certificate.certificate, original=altered)
    with pytest.raises(SigningError, match=SigningErrorCode.INVALID_INVOICE):
        verify_signature(signed, original=request.unsigned_xml)


@pytest.mark.arch("§7.2 §9")
@pytest.mark.parametrize(
    "fields",
    [{"signingRequestId": "obsolete"}, {"signingCustody": "CLIENT_MANAGED", "custodyVersion": 2}],
)
def test_historical_header_cannot_reuse_an_archived_signature(
    rig: SigningTestRig, fields: dict[str, StateValue]
) -> None:
    document, pending = _interrupt_after_signing(rig)
    header = document_header_key(document)
    rig.series.state.transact((StatePatch(header, StateChanges(assign=fields), ()),))
    assert rig.series.process(pending) == OutboxEffectOutcome.RETRY
    assert rig.series.attributes(header)["errorCode"] == SigningErrorCode.SIGNING_SCOPE_MISMATCH
    assert rig.signer_spy.sign.call_count == 1
