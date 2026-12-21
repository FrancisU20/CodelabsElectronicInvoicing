from collections.abc import Mapping
from re import fullmatch

from invoicing.application.delivery.dev_ses_settings import (
    DEV_SES_CONFIGURATION_SET,
    DEV_SES_PROFILE,
)
from invoicing.application.restore.pilot_binding import PILOT_WRITER_KEYS
from invoicing.application.restore.switch_package import (
    INVOICE_SETTINGS,
    invoice_binding_matches,
)
from invoicing.application.restore.switch_package import PILOT_ISSUER as PILOT_ISSUER
from invoicing.application.restore.switch_package import PILOT_STREAM as PILOT_STREAM
from invoicing.application.restore.switch_package import PRODUCTION as PRODUCTION

PILOT_READER = "PRODUCTION_PILOT_CERTIFICATE_READER"
PUBLISHER_TENANT = "PUBLISHER_TENANT"
SES_SENDER = "PILOT_SES_SENDER"
SES_CONFIGURATION = "PILOT_SES_CONFIGURATION_SET"
BREVO_SEND_KEY = "BREVO_SEND_KEY"
BREVO_PARAMETER = "/invoicing/production/email/brevo-api-key"
TABLE = f"invoicing-{PRODUCTION}"
PREFIX = f"{TABLE}-"
PILOT_SETTINGS = {
    *PILOT_WRITER_KEYS,
    *INVOICE_SETTINGS,
    PILOT_READER,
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
    if INVOICE_SETTINGS.intersection(settings) and (
        not invoice_binding_matches(settings, settings.get("AWS_LAMBDA_FUNCTION_NAME", ""))
        or settings.get("DEPLOYMENT_ENVIRONMENT") != PRODUCTION
        or settings.get("FISCAL_ENVIRONMENT") != PRODUCTION.upper()
    ):
        raise ValueError("Invalid pilot invoice binding")
    if (
        EXCLUDED.intersection(settings)
        or not fullmatch("[A-Za-z0-9_-]{1,80}", settings[PILOT_ISSUER])
        or not fullmatch("[0-9]{12}", settings["DEPLOYMENT_ACCOUNT"])
        or not settings["AWS_LAMBDA_FUNCTION_NAME"].startswith(PREFIX)
    ):
        raise ValueError("Invalid production pilot environment")
