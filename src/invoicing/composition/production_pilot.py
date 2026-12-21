from collections.abc import Mapping
from re import fullmatch

from invoicing.application.delivery.dev_ses_settings import (
    DEV_SES_CONFIGURATION_SET,
    DEV_SES_PROFILE,
)
from invoicing.application.restore.switch_package import PILOT_GENERATION, pilot_worker_generation
from invoicing.application.restore.switch_package import PILOT_ISSUER as PILOT_ISSUER
from invoicing.application.restore.switch_package import PILOT_STREAM as PILOT_STREAM
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

PRODUCTION = "production"
PUBLISHER_TENANT = "PUBLISHER_TENANT"
SES_SENDER = "PILOT_SES_SENDER"
SES_CONFIGURATION = "PILOT_SES_CONFIGURATION_SET"
BREVO_SEND_KEY = "BREVO_SEND_KEY"
SEND_PARAMETER = "/invoicing/production/email/brevo-send-key"
TABLE = f"invoicing-{PRODUCTION}"
PREFIX = f"{TABLE}-"
PILOT_SETTINGS = {
    PILOT_GENERATION,
    PILOT_STREAM,
    SES_CONFIGURATION,
    SES_SENDER,
    BREVO_SEND_KEY,
    PUBLISHER_TENANT,
}
EXCLUDED = {
    DEV_SES_PROFILE,
    DEV_SES_CONFIGURATION_SET,
    "SRI_SIMULATOR_URL",
    "EMAIL_SIMULATOR_ARN",
}


def require_pilot(settings: Mapping[str, str]) -> None:
    if PILOT_ISSUER not in settings:
        if PILOT_SETTINGS.intersection(settings):
            raise ValueError("Missing production pilot issuer")
        return
    if (
        pilot_worker_generation(settings) is None
        or settings["DEPLOYMENT_ENVIRONMENT"] != PRODUCTION
        or settings["FISCAL_ENVIRONMENT"] != FiscalEnvironment.PRODUCTION
        or EXCLUDED.intersection(settings)
        or not fullmatch("[A-Za-z0-9_-]{1,80}", settings[PILOT_ISSUER])
        or not fullmatch("[0-9]{12}", settings["DEPLOYMENT_ACCOUNT"])
        or not settings["AWS_LAMBDA_FUNCTION_NAME"].startswith(PREFIX)
        or not fullmatch(TABLE + r"(?:-restore-[a-f0-9]{32})*", settings["STATE_TABLE"])
    ):
        raise ValueError("Invalid production pilot environment")
