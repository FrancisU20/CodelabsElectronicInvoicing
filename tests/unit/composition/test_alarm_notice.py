from html import unescape
from re import findall
from unittest.mock import Mock, patch
from urllib.parse import unquote

import pytest
from botocore.exceptions import ClientError, ReadTimeoutError

from invoicing.composition.alarm_notice import (
    ALARM_ENVIRONMENT,
    ALARM_GATEWAY,
    ALARM_LOG_GROUPS,
    ALARM_RECIPIENT,
    ALARM_SENDER,
    ALARM_SYSTEM,
    ALARM_TOPIC,
    handler,
)

pytestmark = pytest.mark.arch("§11")
DESCRIPTION = "Falló <un> envío\nQué pasó: algo.\nQué hacer: revisa.\nUrgencia: alta"
GATEWAY = "https://example.com/start/#/console?destination="
CONSOLE = "https://us-east-1.console.aws.amazon.com/cloudwatch/home?region=us-east-1"
ALARM_LINK = (
    f"{GATEWAY}https%3A%2F%2Fus-east-1.console.aws.amazon.com%2Fcloudwatch%2Fhome"
    "%3Fregion%3Dus-east-1%23alarmsV2%3Aalarm%2Fsample-alarm"
)
TEXT = (
    "Falló <un> envío\nFacturación, Producción\n\nQué pasó: algo.\n"
    "Cuándo: 21/12/2026, 21:30, hora de Ecuador\nQué hacer: revisa.\nUrgencia: alta\n\n"
    f"Revisar en AWS: {ALARM_LINK}\nAlarma: sample-alarm"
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
    monkeypatch.setenv(ALARM_SYSTEM, "Facturación")
    monkeypatch.setenv(ALARM_ENVIRONMENT, "Producción")
    monkeypatch.setenv(ALARM_GATEWAY, GATEWAY)
    monkeypatch.setenv(ALARM_LOG_GROUPS, "/logs/first,/logs/second")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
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
    (logo,) = content["Attachments"]
    assert logo["ContentDisposition"] == "INLINE"
    assert f'src="cid:{logo["ContentId"]}"' in html
    assert logo["RawContent"].startswith(b"\x89PNG")
    clients["sns"].publish.assert_not_called()


def test_buttons_open_the_alarm_and_the_logs_around_it(
    clients: dict[str, Mock], monkeypatch: pytest.MonkeyPatch
) -> None:
    _handle(clients, _event(DESCRIPTION))
    html = clients["sesv2"].send_email.call_args.kwargs["Content"]["Simple"]["Body"]["Html"]["Data"]
    alarm, logs = map(unescape, findall(r'href="([^"]+)"', html))
    assert alarm == ALARM_LINK
    page = unquote(logs.removeprefix(GATEWAY)).removeprefix(CONSOLE)
    assert page.startswith("#logsV2:logs-insights$3FqueryDetail$3D~(")
    assert "(end~'2026-12-22T02*3a40*3a00.000Z" in page
    assert "~start~'2026-12-22T01*3a30*3a00.000Z~" in page
    assert page.endswith("~source~(~'*2flogs*2ffirst~'*2flogs*2fsecond))")
    monkeypatch.setenv(ALARM_GATEWAY, "")
    _handle(clients, _event(DESCRIPTION))
    html = clients["sesv2"].send_email.call_args.kwargs["Content"]["Simple"]["Body"]["Html"]["Data"]
    assert f'href="{CONSOLE}#alarmsV2:alarm/sample-alarm"' in html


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
