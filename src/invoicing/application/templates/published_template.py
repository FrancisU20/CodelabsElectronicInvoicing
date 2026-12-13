from dataclasses import dataclass

from invoicing.application.templates.template_evidence import TemplateEvidence
from invoicing.application.templates.template_revision import TemplateRevision


@dataclass(frozen=True, slots=True)
class PublishedTemplate:
    revision: TemplateRevision
    generation: int
    evidence: TemplateEvidence | None = None
