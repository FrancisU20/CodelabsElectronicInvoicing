from base64 import b64decode
from dataclasses import fields as template_fields
from functools import cache
from io import BytesIO
from json import loads
from os import environ
from string import Template

from PIL import Image

from invoicing.application.templates.email_template import EmailTemplate
from invoicing.application.templates.invoice_template_fields import InvoiceTemplateFields
from invoicing.application.templates.publisher_settings import (
    CODELABS_TENANT,
    PUBLISHER_ISSUER,
    PUBLISHER_ROLE,
)
from invoicing.application.templates.template_archive import TemplateArchive
from invoicing.application.templates.template_catalog import TemplateCatalog
from invoicing.application.templates.template_channel import TemplateChannel
from invoicing.application.templates.template_publication import TemplatePublication
from invoicing.application.templates.template_revision import TemplateRevision
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.composition.dev_celcer import DEV_CELCER, PREFIX
from invoicing.composition.production_pilot import PILOT_ISSUER, PUBLISHER_TENANT
from invoicing.composition.production_pilot import PREFIX as PRODUCTION_PREFIX
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

MAX_BODY_BYTES = 180_000
MAX_LOGO_BYTES = 72_000
MAX_LOGO_DIMENSION = 1600


@cache
def _publisher() -> tuple[TemplateCatalog, TemplateScope]:
    runtime = Runtime()
    if PILOT_ISSUER in runtime.settings:
        if (
            runtime.settings["AWS_LAMBDA_FUNCTION_NAME"] != PRODUCTION_PREFIX + "template-publisher"
            or runtime.settings[PUBLISHER_ISSUER] != runtime.settings[PILOT_ISSUER]
            or not runtime.settings.get(PUBLISHER_TENANT)
        ):
            raise ValueError("Invalid pilot publisher")
    elif not runtime.dev and not (
        runtime.settings["DEPLOYMENT_ENVIRONMENT"] == DEV_CELCER
        and runtime.settings["AWS_LAMBDA_FUNCTION_NAME"] == PREFIX + "template-publisher"
    ):
        raise ValueError("This publisher requires the dev account")
    scope = TemplateScope(runtime.environment, runtime.settings[PUBLISHER_ISSUER])
    return TemplateCatalog(runtime.store, TemplateArchive(runtime.objects())), scope


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    request = _authenticated_request(event)
    if request is None:
        return {"statusCode": 403}
    actor, body = request
    try:
        generation = _publish(actor, body)
    except (ValueError, OSError, Image.DecompressionBombError):
        return {"statusCode": 400}
    except PreconditionFailed:
        return {"statusCode": 409}
    return {"statusCode": 200, "body": str(generation)}


def _authenticated_request(event: JsonValue) -> tuple[str, str] | None:
    match event:
        case {
            "requestContext": {
                "http": {"method": "POST"},
                "authorizer": {"iam": {"userArn": str(actor)}},
            },
            "body": str(body),
            "isBase64Encoded": False,
        } if len(body.encode()) <= MAX_BODY_BYTES and _allowed_role(actor, environ[PUBLISHER_ROLE]):
            return actor, body
        case _:
            return None


def _allowed_role(actor: str, role: str) -> bool:
    arn, separator, name = role.rpartition("/")
    if not separator or ":iam:" not in arn or not name:
        return False
    role_prefix = f"{arn.split(':role/', 1)[0].replace(':iam:', ':sts:')}:assumed-role/{name}/"
    session = actor.removeprefix(role_prefix)
    return session != actor and bool(session) and "/" not in session


def _publish(actor: str, body: str) -> int:
    parsed: JsonValue = loads(body)
    if not isinstance(parsed, dict):
        raise ValueError("Invalid template publication")
    match parsed:
        case {
            "channel": str(channel_code),
            "revision": int(revision),
            "expectedGeneration": int(expected),
        }:
            channel = TemplateChannel(channel_code)
            publication = TemplatePublication(channel, revision, expected, actor)
            catalog, scope = _publisher()
            tenant = (
                environ[PUBLISHER_TENANT]
                if scope.environment == FiscalEnvironment.PRODUCTION
                else CODELABS_TENANT
            )
            definition = parsed.get("template")
            logo = _logo(parsed.get("logo"), channel)
            if definition is not None:
                draft = _draft(revision, channel, definition)
                catalog.ensure_owner(scope, tenant)
                catalog.save_draft(scope, tenant, draft)
            return catalog.publish(scope, tenant, publication, logo=logo)
        case _:
            raise ValueError("Invalid template publication")


def _draft(revision: int, channel: TemplateChannel, definition: JsonValue) -> TemplateRevision:
    if not isinstance(definition, dict):
        raise ValueError("Invalid template fields")
    fields = {name: value for name, value in definition.items() if isinstance(value, str)}
    if len(fields) != len(definition):
        raise ValueError("Invalid template fields")
    draft = TemplateRevision.read(revision, channel, fields)
    if isinstance(draft.template, EmailTemplate):
        allowed = {field.name for field in template_fields(InvoiceTemplateFields)}
        values = (draft.template.subject, draft.template.html, draft.template.text)
        templates = map(Template, values)
        if not all(
            template.is_valid() and set(template.get_identifiers()) <= allowed
            for template in templates
        ):
            raise ValueError("Invalid template variable")
    return draft


def _logo(value: JsonValue, channel: TemplateChannel) -> bytes | None:
    if value is None:
        return None
    if channel is not TemplateChannel.RIDE or not isinstance(value, str):
        raise ValueError("Invalid template logo")
    content = b64decode(value, validate=True)
    if len(content) > MAX_LOGO_BYTES:
        raise ValueError("The RIDE logo is too large")
    with Image.open(BytesIO(content), formats=["PNG"]) as image:
        if max(image.size) > MAX_LOGO_DIMENSION:
            raise ValueError("The RIDE logo dimensions are too large")
        image.verify()
    return content
