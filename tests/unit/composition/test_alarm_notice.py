from unittest.mock import Mock, patch

import pytest
from botocore.exceptions import ClientError, ReadTimeoutError

from invoicing.composition.alarm_notice import (
    ALARM_PROJECT,
    ALARM_RECIPIENT,
    ALARM_SENDER,
    ALARM_TOPIC,
    handler,
)

pytestmark = pytest.mark.arch("§11")
DESCRIPTION = "Falló <un> envío\nQué pasó: algo.\nQué hacer: revisa.\nUrgencia: alta"
TEXT = (
    "Falló <un> envío\n\nQué pasó: algo.\nCuándo: 21/12/2026, 21:30 (hora de Ecuador)\n"
    "Qué hacer: revisa.\nUrgencia: alta\n\nAlarma: sample-alarm"
)


def _event(description: str, namespace: str = "Codelabs/Invoicing") -> dict[str, object]:
    metric = {"metricStat": {"metric": {"namespace": namespace, "name": "sample"}}}
    return {
        "alarmData": {
            "alarmName": "sample-alarm",
            "state": {"value": "ALARM", "timestamp": "2026-12-22T02:30:00.490+0000"},
            "configuration": {
                "metrics": [{"expression": "FILL(m1, 0)"}, metric],
                "description": description,
            },
        }
    }


@pytest.fixture
def clients(monkeypatch: pytest.MonkeyPatch) -> dict[str, Mock]:
    monkeypatch.setenv(ALARM_PROJECT, "Facturación")
    monkeypatch.setenv(ALARM_TOPIC, "sample-topic")
    monkeypatch.setenv(ALARM_SENDER, "alerts@example.com")
    monkeypatch.setenv(ALARM_RECIPIENT, "operations@example.com")
    return {"sesv2": Mock(), "sns": Mock()}


def _handle(clients: dict[str, Mock], event: dict[str, object]) -> None:
    with patch(
        "invoicing.composition.alarm_notice.boto3.client",
        side_effect=lambda service, **_: clients[service],
    ):
        handler(event, None)


def test_alarm_is_mailed_with_the_design(clients: dict[str, Mock]) -> None:
    _handle(clients, _event(DESCRIPTION))
    message = clients["sesv2"].send_email.call_args.kwargs
    assert message["FromEmailAddress"] == "Alertas Codelabs <alerts@example.com>"
    assert message["Destination"] == {"ToAddresses": ["operations@example.com"]}
    content = message["Content"]["Simple"]
    assert content["Subject"]["Data"] == "Facturación: Falló <un> envío"
    assert content["Body"]["Text"]["Data"] == TEXT
    html = content["Body"]["Html"]["Data"]
    assert "Falló &lt;un&gt; envío</h1>" in html and "Urgencia alta" in html
    assert "Revisa." in html and "${" not in html
    clients["sns"].publish.assert_not_called()


@pytest.mark.parametrize(
    ("failure", "namespace"),
    [
        (ClientError({"Error": {"Code": "MessageRejected"}}, "SendEmail"), "Codelabs/Invoicing"),
        (ReadTimeoutError(endpoint_url="https://example.com"), "Codelabs/Invoicing"),
        (None, "AWS/SES"),
    ],
    ids=["mail rejected", "mail timeout", "mail service at risk"],
)
def test_plain_notice_covers_a_mail_service_problem(
    clients: dict[str, Mock], failure: Exception | None, namespace: str
) -> None:
    clients["sesv2"].send_email.side_effect = failure
    _handle(clients, _event(DESCRIPTION, namespace))
    clients["sesv2"].send_email.assert_called_once()
    clients["sns"].publish.assert_called_once_with(
        TopicArn="sample-topic", Subject="Facturacion: Fallo <un> envio", Message=TEXT
    )


def test_unreadable_description_fails_so_the_original_is_delivered(
    clients: dict[str, Mock],
) -> None:
    with pytest.raises(ValueError):
        _handle(clients, _event("Sin formato"))
    clients["sesv2"].send_email.assert_not_called()
    clients["sns"].publish.assert_not_called()
