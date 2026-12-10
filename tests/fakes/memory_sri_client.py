from invoicing.ports.services.environment_mismatch import EnvironmentMismatch
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.sri_authorization import SriAuthorization
from invoicing.ports.services.sri_reception import SriReception
from tests.fakes.scripted_responses import ScriptedResponses


class MemorySriClient:
    def __init__(
        self,
        environment: FiscalEnvironment,
        receptions: tuple[tuple[bytes, SriReception], ...] = (),
        authorizations: tuple[tuple[str, SriAuthorization], ...] = (),
    ) -> None:
        self._environment = environment
        self._receptions = ScriptedResponses(receptions)
        self._authorizations = ScriptedResponses(authorizations)

    def receive(self, environment: FiscalEnvironment, signed_xml: bytes) -> SriReception:
        self._require_environment(environment)
        return self._receptions.consume(signed_xml)

    def authorize(self, environment: FiscalEnvironment, access_key: str) -> SriAuthorization:
        self._require_environment(environment)
        return self._authorizations.consume(access_key)

    def _require_environment(self, environment: FiscalEnvironment) -> None:
        if environment is not self._environment:
            raise EnvironmentMismatch(
                "SRI fiscal environment does not match the configured destination"
            )
