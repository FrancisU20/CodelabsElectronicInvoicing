from dataclasses import dataclass

from invoicing.application.templates.template_evidence import TemplateEvidence
from invoicing.ports.state.state_put import StatePut


@dataclass(frozen=True, slots=True)
class ArchivedPublication:
    evidence: TemplateEvidence
    binding: StatePut
