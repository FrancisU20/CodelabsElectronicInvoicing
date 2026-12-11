from datetime import datetime, timedelta
from json import loads
from typing import TYPE_CHECKING

from botocore.exceptions import BotoCoreError, ClientError

from invoicing.ports.services.clock import Clock
from invoicing.ports.services.control_unavailable import ControlUnavailable
from invoicing.ports.services.email_control import EmailControl
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.ingress_mode import IngressMode

if TYPE_CHECKING:
    from mypy_boto3_ssm import SSMClient

CACHE_TTL = timedelta(seconds=10)


class SsmEmailControl:
    def __init__(self, client: "SSMClient", parameter: str, clock: Clock) -> None:
        if not parameter.startswith("/invoicing/") or not parameter.endswith("/email/control"):
            raise ValueError("Invalid email control parameter path")
        self._client = client
        self._parameter = parameter
        self._clock = clock
        self._cache: tuple[datetime, EmailControl] | None = None

    def read_email_control(self) -> EmailControl:
        now = self._clock.now()
        cached = self._cache
        if cached is not None and now < cached[0]:
            return cached[1]
        try:
            raw = self._client.get_parameter(Name=self._parameter)["Parameter"]["Value"]
            control = _parse(loads(raw))
        except (KeyError, ValueError, BotoCoreError, ClientError):
            self._cache = None
            raise ControlUnavailable("Email control is unavailable") from None
        self._cache = (now + CACHE_TTL, control)
        return control


def _parse(record: object) -> EmailControl:
    match record:
        case {
            "mode": str(mode),
            "ses": bool(ses),
            "brevo": bool(brevo),
            "ingressGeneration": int(generation),
            "ingressMode": str(ingress),
        } if type(generation) is int and generation >= 0:
            return EmailControl(
                EmailControlMode(mode), ses, brevo, generation, IngressMode(ingress)
            )
        case _:
            raise ValueError("Invalid email control")
