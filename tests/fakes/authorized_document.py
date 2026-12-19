from datetime import timedelta
from gzip import decompress
from unittest.mock import Mock

from lxml import etree

from invoicing.adapters.sri_soap.authorization_classifier import AuthorizationClassifier
from invoicing.application.authorization.authorization_poller import AuthorizationPoller
from invoicing.application.authorization.authorization_settings import AuthorizationSettings
from invoicing.application.dispatch.dispatch_settings import CERTIFICATION_LIMITS
from invoicing.application.dispatch.soap_limiter import SoapLimiter
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.ports.state.state_key import StateKey
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_sign_invoice import SigningTestRig


def entry(signed: bytes, status: str = "AUTORIZADO", number: str = "auth-test") -> etree._Element:
    entry = etree.Element("autorizacion")
    etree.SubElement(entry, "estado").text = status
    etree.SubElement(entry, "ambiente").text = "PRUEBAS"
    etree.SubElement(entry, "numeroAutorizacion").text = number
    etree.SubElement(entry, "fechaAutorizacion").text = "2026-12-10T00:00:00Z"
    if signed:
        etree.SubElement(entry, "comprobante").text = etree.CDATA(signed.decode())
    return entry


def soap(access_key: str, *entries: etree._Element) -> bytes:
    envelope = etree.Element("{http://schemas.xmlsoap.org/soap/envelope/}Envelope")
    body = etree.SubElement(envelope, "{http://schemas.xmlsoap.org/soap/envelope/}Body")
    operation = etree.SubElement(
        body, "{http://ec.gob.sri.ws.autorizacion}autorizacionComprobanteResponse"
    )
    receipt = etree.SubElement(operation, "RespuestaAutorizacionComprobante")
    etree.SubElement(receipt, "claveAccesoConsultada").text = access_key
    etree.SubElement(receipt, "numeroComprobantes").text = str(len(entries))
    group = etree.SubElement(receipt, "autorizaciones")
    group.extend(entries)
    return etree.tostring(envelope)


def poller(rig: SigningTestRig, authorizer: Mock) -> AuthorizationPoller:
    series = rig.series
    limiter = SoapLimiter(series.state, series.clock, CERTIFICATION_LIMITS, series.observer)
    return AuthorizationPoller(
        series.state,
        series.outbox,
        series.objects,
        authorizer,
        classifier=AuthorizationClassifier(),
        limiter=limiter,
        release=series.release,
        clock=series.clock,
        observer=series.observer,
        settings=AuthorizationSettings(jitter=lambda: 0.0),
    )


def signed_xml(rig: SigningTestRig, document: str) -> bytes:
    revision = rig.series.attributes(StateKey(f"DOC#{document}", "REV#1"))
    key = revision["signedKey"]
    version = revision["signedVersionId"]
    assert isinstance(key, str) and isinstance(version, str)
    saved = rig.series.objects.get(key, version_id=version)
    assert saved is not None
    return decompress(saved.content)


def ready(rig: SigningTestRig, intent: StateKey) -> None:
    rig.series.clock.advance(timedelta(seconds=5))
    assert rig.series.outbox.publish_pending(intent, SCOPE.environment)


def authorizer(reply: bytes | None) -> Mock:
    authorizer = Mock()
    authorizer.authorize.return_value = reply
    return authorizer


def authorize_received(rig: SigningTestRig, document: str, revision: int) -> None:
    key = rig.access_key(document)
    intent = next(
        key
        for key in rig.series.intents(document)
        if rig.series.attributes(key)["operation"] == "AUTHORIZATION"
        and rig.series.attributes(key)["revision"] == revision
    )
    signed = signed_xml(rig, document) if revision == 1 else revision_xml(rig, key)
    ready(rig, intent)
    authorization = poller(rig, authorizer(soap(key, entry(signed))))
    assert authorization.process(intent, SCOPE.environment, revision) is OutboxEffectOutcome.APPLIED


def revision_xml(rig: SigningTestRig, access_key: str) -> bytes:
    key = f"signed/{SCOPE.environment}/{SCOPE.issuer_id}/{access_key}/rev-2.xml.gz"
    stored = rig.series.objects.get(key)
    assert stored is not None
    return decompress(stored.content)
