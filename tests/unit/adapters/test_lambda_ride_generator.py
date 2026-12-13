from dataclasses import replace
from gzip import compress
from hashlib import sha256
from io import BytesIO
from json import dumps, loads
from unittest.mock import Mock, call

import pytest

from invoicing.adapters.lambda_invoke.lambda_ride_generator import LambdaRideGenerator
from invoicing.application.delivery.delivery_source import DeliverySource
from invoicing.application.delivery.ride_archive import RideArchive
from invoicing.application.delivery.ride_request import RideRequest
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.signing.signed_revision import SignedRevision
from invoicing.application.templates.ride_template import RideTemplate
from invoicing.application.templates.template_archive import TemplateArchive
from invoicing.application.templates.template_revision import TemplateRevision
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.application.templates.template_snapshot import TemplateSnapshot
from invoicing.composition import ride
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from tests.acceptance.test_invoice_admission import SCOPE
from tests.fakes.memory_object_store import MemoryObjectStore

SIGNING_BYTES = b"synthetic-signed-invoice"
ACCESS_KEY = "1" * 49
SIGNED_KEY = f"signed/{SCOPE.environment}/{SCOPE.issuer_id}/{ACCESS_KEY}/rev-1.xml.gz"
PROGRESS = DocumentProgress(SCOPE.target, "document-fixture", 1)
AUTHORIZATION_TIMESTAMP = "10/12/2026 10:30:00"


@pytest.mark.arch("§9 §10.5")
def test_ride_retry_returns_the_same_archived_version(monkeypatch: pytest.MonkeyPatch) -> None:
    objects, renderer, client = MemoryObjectStore(), Mock(), Mock()
    renderer.render.return_value = b"%PDF-fixture"
    archive = RideArchive(objects, renderer)
    signed = objects.put_if_absent(SIGNED_KEY, compress(SIGNING_BYTES))
    request = RideRequest(
        PROGRESS,
        SignedRevision(SIGNED_KEY, signed.version_id, sha256(SIGNING_BYTES).hexdigest()),
        True,
        "123",
        AUTHORIZATION_TIMESTAMP,
    )
    monkeypatch.setattr(ride, "_archive", lambda: archive)
    monkeypatch.setenv("FISCAL_ENVIRONMENT", SCOPE.environment)

    def invoke(**kwargs: bytes) -> dict[str, int | BytesIO]:
        reference = ride.handler(loads(kwargs["Payload"]), None)
        return {"StatusCode": 200, "Payload": BytesIO(dumps(reference).encode())}

    client.invoke.side_effect = invoke
    generator = LambdaRideGenerator(client, "ride-fixture")

    first = generator.generate(request)
    renderer.render.side_effect = ValueError("Renderer fixture is unavailable")
    repeated = generator.generate(request)

    assert first == repeated
    renderer.render.assert_called_once_with(
        SIGNING_BYTES, authorization_number="123", authorization_timestamp=AUTHORIZATION_TIMESTAMP
    )
    prefix = f"delivered/{SCOPE.environment}/{SCOPE.issuer_id}/document-fixture"
    assert first.key == f"{prefix}/rev-1.authorized.ride.pdf"
    artifact = objects.get(first.key, version_id=first.version_id)
    assert artifact is not None and artifact.content == b"%PDF-fixture"


@pytest.mark.arch("§9")
@pytest.mark.parametrize(
    "environment,key",
    [(FiscalEnvironment.PRODUCTION, SIGNED_KEY), (SCOPE.environment, "signed/other/rev-1.xml.gz")],
)
def test_ride_decoder_rejects_another_environment_or_issuer(
    environment: FiscalEnvironment, key: str
) -> None:
    request = RideRequest(
        PROGRESS, SignedRevision(SIGNED_KEY, "fixture-version", "a" * 64), False, None
    )
    changed = replace(request, signed=replace(request.signed, key=key))
    with pytest.raises(ValueError):
        RideRequest.decode(changed.encode(), environment)


@pytest.mark.arch("§10.5")
def test_ride_decoder_accepts_an_existing_request_without_authorization_time() -> None:
    request = RideRequest(
        PROGRESS, SignedRevision(SIGNED_KEY, "fixture-version", "a" * 64), True, "123"
    )
    wire = request.encode()
    wire.pop("authorizationTimestamp")

    assert RideRequest.decode(wire, SCOPE.environment) == request


@pytest.mark.arch("§9 §10.5")
def test_ride_render_retry_preserves_the_original_template_after_publication_changes() -> None:
    objects, default_renderer, branded_renderer = MemoryObjectStore(), Mock(), Mock()
    branded_renderer.render.side_effect = [ValueError("Failed render"), b"%PDF-branded"]
    factory = Mock(return_value=branded_renderer)
    generator = RideArchive(objects, default_renderer, factory)
    archive = TemplateArchive(objects)
    scope = TemplateScope(SCOPE.environment, SCOPE.issuer_id)
    first_style = RideTemplate("#4F46E5", "Initial template")
    first = archive.save(TemplateSnapshot(scope, TemplateRevision(1, first_style), b"wordmark"))
    second = archive.save(
        TemplateSnapshot(scope, TemplateRevision(2, RideTemplate("#222222", "New template")))
    )
    signed = objects.put_if_absent(SIGNED_KEY, compress(SIGNING_BYTES))
    request = RideRequest(
        PROGRESS,
        SignedRevision(SIGNED_KEY, signed.version_id, sha256(SIGNING_BYTES).hexdigest()),
        True,
        "123",
        template=first,
    )

    with pytest.raises(ValueError, match="Failed render"):
        generator.generate(request)
    generator.generate(replace(request, template=second))

    assert factory.call_args_list == [call(first_style, b"wordmark")] * 2
    default_renderer.render.assert_not_called()


@pytest.mark.arch("§9 §10.5")
@pytest.mark.parametrize("existing", ["none", "pin", "pdf", "new"])
def test_ride_catalog_failure_recovers_only_an_existing_selection(
    existing: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    objects, renderer, catalog = MemoryObjectStore(), Mock(), Mock()
    renderer.render.return_value = b"%PDF-branded"
    generator = RideArchive(objects, renderer, Mock(return_value=renderer))
    signed = objects.put_if_absent(SIGNED_KEY, compress(SIGNING_BYTES))
    scope = TemplateScope(SCOPE.environment, SCOPE.issuer_id)
    style = TemplateRevision(1, RideTemplate("#4F46E5", "Initial template"))
    template = TemplateArchive(objects).save(TemplateSnapshot(scope, style))
    request = RideRequest(
        PROGRESS,
        SignedRevision(SIGNED_KEY, signed.version_id, sha256(SIGNING_BYTES).hexdigest()),
        True,
        "123",
        template=template,
    )
    if existing == "pin":
        renderer.render.side_effect = ValueError("Rendering interrupted")
        with pytest.raises(ValueError, match="Rendering interrupted"):
            generator.generate(request)
        renderer.render.side_effect = None
    if existing == "pdf":
        generator.generate(request)

    if existing == "new":
        catalog.evidence.return_value = template
    else:
        catalog.evidence.side_effect = ValueError("Catalog unavailable")
    monkeypatch.setattr(ride, "_archive", lambda: generator)
    monkeypatch.setenv("FISCAL_ENVIRONMENT", SCOPE.environment)
    client = Mock()

    def invoke(**arguments: bytes) -> dict[str, int | BytesIO]:
        reply = ride.handler(loads(arguments["Payload"]), None)
        return {"StatusCode": 200, "Payload": BytesIO(dumps(reply).encode())}

    client.invoke.side_effect = invoke
    source = DeliverySource(
        Mock(), objects, Mock(), LambdaRideGenerator(client, "ride-fixture"), catalog
    )
    if existing == "none":
        with pytest.raises(ValueError, match="Catalog unavailable"):
            source._generate_ride(replace(request, template=None))
        assert not objects.list_prefix("delivered/", limit=10).objects
        return
    reference = source._generate_ride(replace(request, template=None))
    assert reference.key.endswith(".authorized.ride.pdf")
    versions = [
        loads(invocation.kwargs["Payload"])["schemaVersion"]
        for invocation in client.invoke.call_args_list
    ]
    if existing == "new":
        catalog.evidence.assert_called_once_with(scope, style.channel)
        assert versions == [2, 1]
        return
    catalog.evidence.assert_not_called()
    assert versions == [2]


@pytest.mark.arch("§8 §10.5")
def test_ride_invocation_leaves_the_delivery_time_to_retry() -> None:
    client = Mock()
    generator = LambdaRideGenerator(client, "ride-fixture", lambda: False)
    request = RideRequest(
        PROGRESS, SignedRevision(SIGNED_KEY, "fixture-version", "a" * 64), False, None
    )

    with pytest.raises(TimeoutError, match="Insufficient delivery time"):
        generator.generate(request)

    client.invoke.assert_not_called()
