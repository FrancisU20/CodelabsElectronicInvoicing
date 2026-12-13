from invoicing.application.document_effects import ABSENT
from invoicing.application.templates.archived_publication import ArchivedPublication
from invoicing.application.templates.template_archive import TemplateArchive
from invoicing.application.templates.template_evidence import TemplateEvidence
from invoicing.application.templates.template_snapshot import TemplateSnapshot
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore

TENANT = "tenantId"
REVISION = "revision"
PUBLICATION_PAGE_SIZE = 100


class TemplatePublicationArchive:
    def __init__(self, store: StateStore, archive: TemplateArchive) -> None:
        self._store = store
        self._archive = archive

    def prepare(self, snapshot: TemplateSnapshot, tenant_id: str) -> ArchivedPublication:
        revision = snapshot.revision
        binding_key = snapshot.scope.key(f"{revision.channel}#BOUND#{revision.number}")
        bound = self._store.get_strong(binding_key)
        evidence = (
            _evidence(bound, tenant_id)
            if bound is not None
            else self._historic(snapshot, tenant_id)
        )
        if evidence is None:
            evidence = self._archive.save(snapshot, candidate=True)
        else:
            self._verify(snapshot, evidence)
        attributes = {TENANT: tenant_id, **evidence.attributes()}
        binding = StatePut(
            StateItem(binding_key, {**attributes}),
            (ABSENT, StateCondition(equal={**attributes})),
        )
        return ArchivedPublication(evidence, binding)

    def _verify(self, snapshot: TemplateSnapshot, evidence: TemplateEvidence) -> None:
        stored = self._archive.load(snapshot.scope, snapshot.revision.channel, evidence)
        if stored.revision != snapshot.revision or (
            snapshot.logo is not None and snapshot.logo != stored.logo
        ):
            raise PreconditionFailed("Published template revision is immutable")

    def _historic(self, snapshot: TemplateSnapshot, tenant_id: str) -> TemplateEvidence | None:
        prefix = f"{snapshot.revision.channel}#PUBLICATION#"
        partition = snapshot.scope.key(prefix).partition_key
        history = StateRange(partition, prefix, f"{prefix}~")
        return self._find_history(history, snapshot.revision.number, tenant_id)

    def _find_history(
        self,
        history: StateRange,
        revision: int,
        tenant_id: str,
        after: str | None = None,
    ) -> TemplateEvidence | None:
        page = self._store.query_strong(history, limit=PUBLICATION_PAGE_SIZE, after=after)
        accepted = tuple(
            _evidence(item, tenant_id)
            for item in page.items
            if item.attributes.get(REVISION) == revision
        )
        if not accepted:
            if page.next_sort_key is None:
                return None
            return self._find_history(history, revision, tenant_id, page.next_sort_key)
        evidence = accepted[0]
        if any(reference != evidence for reference in accepted):
            raise ValueError("Inconsistent historical template evidence")
        return evidence


def _evidence(item: StateItem, tenant_id: str) -> TemplateEvidence:
    if item.attributes.get(TENANT) != tenant_id:
        raise PreconditionFailed("Template evidence is outside the publishing owner")
    evidence = TemplateEvidence.read(item.attributes)
    if evidence is None:
        raise ValueError("Missing published template archive reference")
    return evidence
