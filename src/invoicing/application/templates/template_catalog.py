from invoicing.application.document_effects import ABSENT
from invoicing.application.templates.archived_publication import ArchivedPublication
from invoicing.application.templates.published_template import PublishedTemplate
from invoicing.application.templates.template_archive import TemplateArchive
from invoicing.application.templates.template_channel import TemplateChannel
from invoicing.application.templates.template_evidence import TemplateEvidence
from invoicing.application.templates.template_publication import TemplatePublication
from invoicing.application.templates.template_publication_archive import (
    REVISION,
    TemplatePublicationArchive,
)
from invoicing.application.templates.template_publication_archive import TENANT as TENANT
from invoicing.application.templates.template_revision import TemplateRevision
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.application.templates.template_snapshot import TemplateSnapshot
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation, StateStore

OWNER = "OWNER"
GENERATION = "generation"


class TemplateCatalog:
    def __init__(
        self,
        store: StateStore,
        archive: TemplateArchive | None = None,
        *,
        read_scope: TemplateScope | None = None,
    ) -> None:
        self._read_scope = read_scope
        self._store = store
        self._archive = TemplatePublicationArchive(store, archive) if archive is not None else None

    def ensure_owner(self, scope: TemplateScope, tenant_id: str) -> None:
        owner = StateItem(_owner(scope, tenant_id).key, {TENANT: tenant_id})
        try:
            self._store.transact((StatePut(owner, (ABSENT,)),))
        except PreconditionFailed:
            if self._store.get_strong(owner.key) != owner:
                raise

    def save_draft(self, scope: TemplateScope, tenant_id: str, draft: TemplateRevision) -> None:
        item = StateItem(
            scope.key(f"{draft.channel}#REV#{draft.number}"),
            {TENANT: tenant_id, **draft.attributes()},
        )
        owner = _owner(scope, tenant_id)
        try:
            self._store.transact((owner, StatePut(item, (ABSENT,))))
        except PreconditionFailed:
            published_owner = self._store.get_strong(owner.key)
            if (
                published_owner is None
                or published_owner.attributes.get(TENANT) != tenant_id
                or self._store.get_strong(item.key) != item
            ):
                raise

    def publish(
        self,
        scope: TemplateScope,
        tenant_id: str,
        publication: TemplatePublication,
        *,
        logo: bytes | None = None,
    ) -> int:
        archived = self._archive_publication(scope, tenant_id, publication, logo)
        return self._activate(scope, tenant_id, publication, archived)

    def _activate(
        self,
        scope: TemplateScope,
        tenant_id: str,
        publication: TemplatePublication,
        archived: ArchivedPublication | None,
    ) -> int:
        channel, version = publication.channel, publication.revision
        revision = StateCheck(
            scope.key(f"{channel}#REV#{version}"), (StateCondition(equal={TENANT: tenant_id}),)
        )
        generation = publication.expected_generation + 1
        condition = (
            StateCondition(equal={GENERATION: publication.expected_generation, TENANT: tenant_id})
            if publication.expected_generation
            else ABSENT
        )
        active = StateItem(
            scope.key(f"{channel}#ACTIVE"),
            {
                TENANT: tenant_id,
                GENERATION: generation,
                REVISION: version,
                **(archived.evidence.attributes() if archived is not None else {}),
            },
        )
        audit = StateItem(
            scope.key(f"{channel}#PUBLICATION#{generation}"),
            {**active.attributes, "actorId": publication.actor_id},
        )
        binding = (archived.binding,) if archived is not None else ()
        self._record_publication(
            _owner(scope, tenant_id), audit, (revision, *binding, StatePut(active, (condition,)))
        )
        return generation

    def _archive_publication(
        self,
        scope: TemplateScope,
        tenant_id: str,
        publication: TemplatePublication,
        logo: bytes | None,
    ) -> ArchivedPublication | None:
        if self._archive is None:
            if logo is not None:
                raise ValueError("A template asset requires an archive")
            return None
        owner = self._store.get_strong(scope.key(OWNER))
        revision = self._store.get_strong(
            scope.key(f"{publication.channel}#REV#{publication.revision}")
        )
        if (
            owner is None
            or revision is None
            or owner.attributes.get(TENANT) != tenant_id
            or revision.attributes.get(TENANT) != tenant_id
        ):
            raise PreconditionFailed("Template draft is outside the publishing scope")
        definition = TemplateRevision.read(
            publication.revision, publication.channel, revision.attributes
        )
        return self._archive.prepare(TemplateSnapshot(scope, definition, logo), tenant_id)

    def _record_publication(
        self, owner_condition: StateCheck, audit: StateItem, updates: tuple[StateOperation, ...]
    ) -> None:
        try:
            self._store.transact((owner_condition, *updates, StatePut(audit, (ABSENT,))))
        except PreconditionFailed:
            owner = self._store.get_strong(owner_condition.key)
            if (
                owner is None
                or owner.attributes.get(TENANT) != audit.attributes.get(TENANT)
                or self._store.get_strong(audit.key) != audit
            ):
                raise

    def evidence(self, scope: TemplateScope, channel: TemplateChannel) -> TemplateEvidence | None:
        active = self.published(scope, channel)
        if active is None:
            return None
        if active.evidence is None:
            raise ValueError("Published template is missing immutable evidence")
        return active.evidence

    def published(self, scope: TemplateScope, channel: TemplateChannel) -> PublishedTemplate | None:
        if self._read_scope is not None and scope != self._read_scope:
            return None
        active = self._store.get_strong(scope.key(f"{channel}#ACTIVE"))
        if active is None:
            return None
        tenant = active.attributes.get(TENANT)
        version = active.attributes.get(REVISION)
        generation = active.attributes.get(GENERATION)
        if (
            not isinstance(tenant, str)
            or type(version) is not int
            or version < 1
            or type(generation) is not int
            or generation < 1
        ):
            raise ValueError("Invalid published template reference")
        owner = self._store.get_strong(scope.key(OWNER))
        if owner is None or owner.attributes.get(TENANT) != tenant:
            raise ValueError("Invalid published template owner")
        revision = self._store.get_strong(scope.key(f"{channel}#REV#{version}"))
        if revision is None or revision.attributes.get(TENANT) != tenant:
            raise ValueError("Invalid published template revision")
        return PublishedTemplate(
            TemplateRevision.read(version, channel, revision.attributes),
            generation,
            TemplateEvidence.read(active.attributes),
        )


def _owner(scope: TemplateScope, tenant_id: str) -> StateCheck:
    if not tenant_id:
        raise ValueError("A template owner is required")
    return StateCheck(scope.key(OWNER), (StateCondition(equal={TENANT: tenant_id}),))
