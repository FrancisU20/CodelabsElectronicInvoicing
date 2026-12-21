from json import dumps
from unittest.mock import Mock, create_autospec

import pytest

from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.templates.publisher_settings import PUBLISHER_ISSUER, PUBLISHER_ROLE
from invoicing.composition import template_publisher
from invoicing.composition.dev_celcer import DEV_CELCER, PREFIX
from invoicing.composition.mail import _mail_senders
from invoicing.composition.runtime import SIDE_EFFECT_CONFIG, Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from tests.fakes.memory_object_store import MemoryObjectStore


@pytest.mark.arch("§1.1 §10.1")
def test_dev_ses_uses_transactional_sender_with_dev_subject_and_attempt_tags() -> None:
    sender_address = "documents@example.invalid"
    recipient = "mailbox@example.invalid"
    runtime = create_autospec(Runtime, instance=True)
    runtime.dev = True
    runtime.environment = FiscalEnvironment.CERTIFICATION
    runtime.settings = {
        "DEV_SES_PROFILE": dumps({"sender": sender_address, "allowlist": {"fixture": [recipient]}}),
        "DEV_SES_CONFIGURATION_SET": "invoicing-dev-delivery",
    }
    runtime.session = Mock()
    client = runtime.session.client.return_value
    client.meta.config = SIDE_EFFECT_CONFIG
    client.send_email.return_value = {"MessageId": "fixture-message"}

    factories, allowlist = _mail_senders(runtime, MemoryObjectStore())
    outcome = factories[EmailProvider.SES]().send(
        EmailSendRequest("fixture-attempt", recipient, ())
    )

    runtime.session.client.assert_called_once_with("sesv2", config=SIDE_EFFECT_CONFIG)
    assert outcome.status is EmailSendStatus.ACCEPTED
    assert allowlist == {"fixture": frozenset({recipient})}
    message = client.send_email.call_args.kwargs
    assert message["FromEmailAddress"] == sender_address
    assert message["Destination"] == {"ToAddresses": [recipient]}
    assert message["ConfigurationSetName"] == "invoicing-dev-delivery"
    assert message["Content"]["Simple"]["Subject"] == {"Data": "[DEV] Comprobante electrónico"}
    assert message["EmailTags"] == [
        {"Name": "deliveryAttemptId", "Value": "fixture-attempt"},
        {"Name": "environment", "Value": FiscalEnvironment.CERTIFICATION},
    ]


@pytest.mark.arch("§9 §10.5")
def test_template_publisher_requires_the_operator_role_from_iam_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    name = "AWSReservedSSO_InvoicingTemplatePublisherDev_0000000000000000"
    account = "111111111111"
    principal = f"arn:aws:sts::{account}:assumed-role/{name}/operator"
    monkeypatch.setenv(
        PUBLISHER_ROLE, f"arn:aws:iam::{account}:role/aws-reserved/sso.amazonaws.com/{name}"
    )
    publish = Mock(return_value=1)
    monkeypatch.setattr(template_publisher, "_publish", publish)
    message: dict[str, JsonValue] = {
        "requestContext": {
            "http": {"method": "POST"},
            "authorizer": {"iam": {"userArn": principal}},
        },
        "body": "{}",
        "isBase64Encoded": False,
    }

    denied = template_publisher.handler({**message, "requestContext": {}}, None)
    accepted = template_publisher.handler(message, None)

    assert denied["statusCode"] == 403
    assert accepted["statusCode"] == 200
    publish.assert_called_once_with(principal, "{}")


@pytest.mark.arch("§1.1 §10.1")
def test_celcer_delivery_only_builds_ses_for_matching_catalog() -> None:
    runtime = create_autospec(Runtime, instance=True)
    runtime.dev = False
    runtime.environment = FiscalEnvironment.CERTIFICATION
    recipient = "allowed@example.invalid"
    runtime.settings = {
        "DEPLOYMENT_ENVIRONMENT": DEV_CELCER,
        PUBLISHER_ISSUER: "tenant",
        "DEV_SES_PROFILE": dumps(
            {"sender": "sender@example.invalid", "allowlist": {"tenant": [recipient]}}
        ),
        "DEV_SES_CONFIGURATION_SET": PREFIX + "delivery",
    }
    factories, allowed = _mail_senders(runtime, MemoryObjectStore())
    assert set(factories) == {EmailProvider.SES}
    assert allowed == {"tenant": frozenset({recipient})}
    runtime.settings[PUBLISHER_ISSUER] = "other"
    with pytest.raises(ValueError, match="binding"):
        _mail_senders(runtime, MemoryObjectStore())
