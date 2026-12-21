from dataclasses import replace

import pytest

from invoicing.application.templates.email_template import EmailTemplate
from invoicing.application.templates.published_template import PublishedTemplate
from invoicing.application.templates.ride_template import RideTemplate
from invoicing.application.templates.template_archive import TemplateArchive
from invoicing.application.templates.template_catalog import OWNER, TENANT, TemplateCatalog
from invoicing.application.templates.template_channel import TemplateChannel
from invoicing.application.templates.template_evidence import TemplateEvidence
from invoicing.application.templates.template_pin import TemplatePin
from invoicing.application.templates.template_publication import TemplatePublication
from invoicing.application.templates.template_revision import TemplateRevision
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.application.templates.template_snapshot import TemplateSnapshot
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_value import StateScalar
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore

CODELABS = TemplateScope(FiscalEnvironment.CERTIFICATION, "codelabs")
OTHER = TemplateScope(FiscalEnvironment.CERTIFICATION, "other")
EMAIL = TemplateChannel.EMAIL
RIDE = TemplateChannel.RIDE
ACTOR = "fixture-administrator"
EMAIL_V1 = TemplateRevision(
    1, EmailTemplate("Factura de prueba", "<p>Adjuntamos su factura.</p>", "Adjuntamos su factura.")
)
EMAIL_V2 = TemplateRevision(
    2, EmailTemplate("Documento de prueba", "<p>Comprobante adjunto.</p>", "Comprobante adjunto.")
)
RIDE_V1 = TemplateRevision(1, RideTemplate("#4F46E5", "Documento de prueba"))


@pytest.fixture
def catalog() -> TemplateCatalog:
    store = MemoryStateStore()
    store.transact(
        (
            StatePut(StateItem(CODELABS.key(OWNER), {TENANT: "codelabs"})),
            StatePut(StateItem(OTHER.key(OWNER), {TENANT: "other"})),
        )
    )
    return TemplateCatalog(store)


@pytest.mark.arch("§9")
def test_save_draft_rejects_a_different_tenant(catalog: TemplateCatalog) -> None:
    with pytest.raises(PreconditionFailed):
        catalog.save_draft(CODELABS, "other", EMAIL_V1)


@pytest.mark.arch("§9 §10.5")
def test_publish_and_rollback_are_isolated_by_issuer_and_channel(catalog: TemplateCatalog) -> None:
    catalog.save_draft(OTHER, "other", EMAIL_V2)
    catalog.publish(OTHER, "other", TemplatePublication(EMAIL, 2, 0, ACTOR))
    catalog.save_draft(CODELABS, "codelabs", EMAIL_V1)
    catalog.save_draft(CODELABS, "codelabs", EMAIL_V2)
    catalog.save_draft(CODELABS, "codelabs", RIDE_V1)
    catalog.publish(CODELABS, "codelabs", TemplatePublication(RIDE, 1, 0, ACTOR))
    catalog.publish(CODELABS, "codelabs", TemplatePublication(EMAIL, 1, 0, ACTOR))
    catalog.publish(CODELABS, "codelabs", TemplatePublication(EMAIL, 2, 1, ACTOR))

    generation = catalog.publish(CODELABS, "codelabs", TemplatePublication(EMAIL, 1, 2, ACTOR))

    assert generation == 3
    assert catalog.published(CODELABS, EMAIL) == PublishedTemplate(EMAIL_V1, 3)
    assert catalog.published(CODELABS, RIDE) == PublishedTemplate(RIDE_V1, 1)
    assert catalog.published(OTHER, EMAIL) == PublishedTemplate(EMAIL_V2, 1)
    assert catalog.published(TemplateScope(FiscalEnvironment.PRODUCTION, "codelabs"), EMAIL) is None


@pytest.mark.arch("§9")
def test_publish_rejects_unauthorized_or_stale_changes(catalog: TemplateCatalog) -> None:
    catalog.save_draft(CODELABS, "codelabs", EMAIL_V1)
    catalog.publish(CODELABS, "codelabs", TemplatePublication(EMAIL, 1, 0, ACTOR))
    with pytest.raises(PreconditionFailed):
        catalog.publish(CODELABS, "other", TemplatePublication(EMAIL, 1, 1, ACTOR))
    with pytest.raises(PreconditionFailed):
        catalog.publish(CODELABS, "codelabs", TemplatePublication(EMAIL, 1, 0, "different-actor"))


@pytest.mark.arch("§10.5")
def test_replaying_publication_preserves_the_recorded_generation(catalog: TemplateCatalog) -> None:
    catalog.save_draft(CODELABS, "codelabs", EMAIL_V1)
    publication = TemplatePublication(EMAIL, 1, 0, ACTOR)
    assert catalog.publish(CODELABS, "codelabs", publication) == 1
    assert catalog.publish(CODELABS, "codelabs", publication) == 1
    assert catalog.published(CODELABS, EMAIL) == PublishedTemplate(EMAIL_V1, 1)


@pytest.mark.arch("§10.5")
def test_save_draft_cannot_overwrite_a_revision(catalog: TemplateCatalog) -> None:
    catalog.save_draft(CODELABS, "codelabs", EMAIL_V1)
    with pytest.raises(PreconditionFailed):
        catalog.save_draft(CODELABS, "codelabs", TemplateRevision(1, EMAIL_V2.template))


@pytest.mark.arch("§9 §10.5")
def test_archive_preserves_the_revision_and_its_brand_asset() -> None:
    archive = TemplateArchive(MemoryObjectStore())
    snapshot = TemplateSnapshot(CODELABS, RIDE_V1, b"codelabs-wordmark")

    evidence = archive.save(snapshot)

    assert archive.save(snapshot) == evidence
    assert archive.load(CODELABS, RIDE, evidence) == snapshot
    with pytest.raises(PreconditionFailed):
        archive.save(replace(snapshot, logo=b"changed-wordmark"))


@pytest.mark.arch("§9 §10.5")
def test_archive_rejects_evidence_from_another_issuer_or_with_wrong_digest() -> None:
    archive = TemplateArchive(MemoryObjectStore())
    evidence = archive.save(TemplateSnapshot(CODELABS, EMAIL_V1))

    with pytest.raises(ValueError, match="outside its scope"):
        archive.load(OTHER, EMAIL, evidence)
    with pytest.raises(ValueError, match="invalid template evidence"):
        archive.load(CODELABS, EMAIL, replace(evidence, digest="different-digest"))


@pytest.mark.arch("§9 §10.5")
def test_publish_archives_the_draft_and_its_brand_before_activation() -> None:
    store, archive = MemoryStateStore(), TemplateArchive(MemoryObjectStore())
    catalog = TemplateCatalog(store, archive)
    catalog.ensure_owner(CODELABS, "codelabs")
    catalog.save_draft(CODELABS, "codelabs", RIDE_V1)
    publication = TemplatePublication(RIDE, RIDE_V1.number, 0, ACTOR)

    catalog.publish(CODELABS, "codelabs", publication, logo=b"codelabs-wordmark")

    evidence = catalog.evidence(CODELABS, RIDE)
    assert evidence is not None
    assert archive.load(CODELABS, RIDE, evidence) == TemplateSnapshot(
        CODELABS, RIDE_V1, b"codelabs-wordmark"
    )
    assert catalog.publish(CODELABS, "codelabs", publication) == 1


@pytest.mark.arch("§9 §10.5")
def test_email_pin_keeps_the_original_template_when_current_selection_is_unavailable() -> None:
    objects = MemoryObjectStore()
    archive = TemplateArchive(objects)
    pin = TemplatePin(objects)
    evidence = archive.save(TemplateSnapshot(CODELABS, EMAIL_V1))
    key = "deliveries/CERTIFICATION/fixture/initial-rev1/email-template.json"
    assert pin.select(key, lambda: evidence, lambda chosen: chosen) == evidence

    def unavailable() -> TemplateEvidence:
        raise ValueError("Catalog unavailable")

    assert pin.select(key, unavailable, lambda chosen: chosen) == evidence


@pytest.mark.arch("§9 §10.5")
@pytest.mark.parametrize("revision", [EMAIL_V1, RIDE_V1])
def test_pin_rejects_invalid_evidence_before_writing(revision: TemplateRevision) -> None:
    objects = MemoryObjectStore()
    archive = TemplateArchive(objects)
    pin = TemplatePin(objects)
    snapshot = TemplateSnapshot(CODELABS, revision)
    reference = archive.save(snapshot)
    invalid = replace(reference, digest="0" * 64)
    key = f"delivered/CERTIFICATION/codelabs/{revision.channel}.template.json"

    def load(evidence: TemplateEvidence) -> TemplateSnapshot:
        return archive.load(CODELABS, revision.channel, evidence)

    with pytest.raises(ValueError, match="invalid template evidence"):
        pin.select(key, lambda: invalid, load)

    assert objects.get(key) is None
    assert pin.select(key, lambda: reference, load) == snapshot


@pytest.mark.arch("§9 §10.5")
def test_publish_recovers_from_an_orphaned_candidate_with_a_different_logo() -> None:
    archive = TemplateArchive(MemoryObjectStore())
    catalog = TemplateCatalog(MemoryStateStore(), archive)
    catalog.ensure_owner(CODELABS, "codelabs")
    catalog.save_draft(CODELABS, "codelabs", RIDE_V1)
    catalog.publish(CODELABS, "codelabs", TemplatePublication(RIDE, 1, 0, ACTOR))
    draft = TemplateRevision(2, RIDE_V1.template)
    catalog.save_draft(CODELABS, "codelabs", draft)

    with pytest.raises(PreconditionFailed):
        catalog.publish(CODELABS, "codelabs", TemplatePublication(RIDE, 2, 0, ACTOR), logo=b"wrong")
    assert (
        catalog.publish(
            CODELABS, "codelabs", TemplatePublication(RIDE, 2, 1, ACTOR), logo=b"correct"
        )
        == 2
    )

    evidence = catalog.evidence(CODELABS, RIDE)
    assert evidence is not None
    assert archive.load(CODELABS, RIDE, evidence) == TemplateSnapshot(CODELABS, draft, b"correct")
    with pytest.raises(PreconditionFailed):
        catalog.publish(CODELABS, "codelabs", TemplatePublication(RIDE, 2, 2, ACTOR), logo=b"wrong")


@pytest.mark.arch("§9 §10.5")
def test_rollback_preserves_an_inactive_legacy_revision_with_committed_evidence() -> None:
    store = MemoryStateStore()
    archive = TemplateArchive(MemoryObjectStore())
    catalog = TemplateCatalog(store, archive)
    scope = CODELABS
    tenant = "codelabs"
    catalog.ensure_owner(scope, tenant)
    catalog.save_draft(scope, tenant, RIDE_V1)
    legacy = archive.save(TemplateSnapshot(scope, RIDE_V1, b"legacy-wordmark"))
    attributes: dict[str, StateScalar] = {
        TENANT: tenant,
        "generation": 1,
        "revision": 1,
        **legacy.attributes(),
    }
    store.transact(
        (
            StatePut(StateItem(scope.key(f"{RIDE}#ACTIVE"), {**attributes})),
            StatePut(
                StateItem(scope.key(f"{RIDE}#PUBLICATION#1"), {**attributes, "actorId": ACTOR})
            ),
        )
    )
    draft = TemplateRevision(2, RIDE_V1.template)
    catalog.save_draft(scope, tenant, draft)
    catalog.publish(scope, tenant, TemplatePublication(RIDE, 2, 1, ACTOR))

    assert catalog.publish(scope, tenant, TemplatePublication(RIDE, 1, 2, ACTOR)) == 3
    assert catalog.evidence(scope, RIDE) == legacy


@pytest.mark.arch("§9 §10.5")
def test_scoped_catalog_ignores_another_issuer_before_lookup() -> None:
    store = MemoryStateStore()
    store.transact((StatePut(StateItem(OTHER.key("email#ACTIVE"), {})),))
    assert TemplateCatalog(store, read_scope=CODELABS).evidence(OTHER, EMAIL) is None
