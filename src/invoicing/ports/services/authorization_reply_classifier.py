from typing import Protocol

from invoicing.ports.services.authorization_decision import AuthorizationDecision
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


class AuthorizationReplyClassifier(Protocol):
    def classify(
        self, environment: FiscalEnvironment, access_key: str, signed: bytes, response: bytes | None
    ) -> AuthorizationDecision: ...

    def classify_evidence(
        self, environment: FiscalEnvironment, access_key: str, signed: bytes, evidence: bytes
    ) -> AuthorizationDecision: ...
