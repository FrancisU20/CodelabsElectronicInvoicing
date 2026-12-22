from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pytest

from invoicing.composition.alarm_notice import ALARM_PROJECT, ALARM_TOPIC, handler

DESCRIPTION = "Falló un envío\nQué pasó: algo.\nQué hacer: revisa.\nUrgencia: alta"


def _event(description: dict[str, str]) -> dict[str, object]:
    moment = datetime(2026, 12, 22, 2, 30, tzinfo=UTC)
    return {
        "alarmData": {
            "alarmName": "sample-alarm",
            "state": {"value": "ALARM", "timestamp": f"{moment:%Y-%m-%dT%H:%M:%S}.490+0000"},
            "configuration": {"metrics": [], **description},
        }
    }


@pytest.mark.arch("§11")
def test_alarm_with_description_publishes_a_readable_notice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(ALARM_PROJECT, "Facturación")
    monkeypatch.setenv(ALARM_TOPIC, "sample-topic")
    client = Mock()
    with patch("invoicing.composition.alarm_notice.boto3.client", return_value=client):
        handler(_event({"description": DESCRIPTION}), None)
    client.publish.assert_called_once_with(
        TopicArn="sample-topic",
        Subject="Facturacion: Fallo un envio",
        Message="Falló un envío\n\nQué pasó: algo.\nCuándo: 21/12/2026, 21:30 (hora de Ecuador)\n"
        "Qué hacer: revisa.\nUrgencia: alta\n\nAlarma: sample-alarm",
    )


@pytest.mark.arch("§11")
def test_alarm_without_description_fails_so_the_original_is_delivered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(ALARM_PROJECT, "Facturación")
    monkeypatch.setenv(ALARM_TOPIC, "sample-topic")
    with pytest.raises(ValueError, match="alarm event"):
        handler(_event({}), None)
