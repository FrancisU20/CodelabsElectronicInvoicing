from datetime import UTC, datetime
from json import dumps
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from simulators.email.event_request import EventRequest

SYNTHETIC_SENDER = "sender@simulator.invalid"
SYNTHETIC_TOPIC_ARN = "arn:aws:sns:us-east-1:000000000000:invoice-email-simulator"
BREVO_TIMEZONE = ZoneInfo("Europe/Paris")


def provider_event(request: EventRequest, message: dict[str, str]) -> dict[str, object]:
    event_id = uuid5(
        NAMESPACE_URL,
        f"{request.provider}/{request.kind}/{request.message_id}/{request.timestamp.isoformat()}/{request.environment}",
    )
    return (
        _ses(request, message, str(event_id))
        if request.provider == "ses"
        else _brevo(request, message, event_id.int % (2**31))
    )


def _ses(request: EventRequest, message: dict[str, str], event_id: str) -> dict[str, object]:
    stamp = request.timestamp.astimezone(UTC).isoformat().replace("+00:00", "Z")
    mail: dict[str, object] = {
        "timestamp": message["timestamp"],
        "messageId": request.message_id,
        "source": SYNTHETIC_SENDER,
        "destination": [message["recipient"]],
        "tags": {
            "deliveryAttemptId": [message["deliveryAttemptId"]],
            "environment": [request.environment],
        },
    }
    detail: dict[str, object] = {"timestamp": stamp}
    if request.kind == "complaint":
        detail.update(
            complainedRecipients=[{"emailAddress": message["recipient"]}], feedbackId=event_id
        )
    if request.kind == "delivery":
        detail.update(recipients=[message["recipient"]], processingTimeMillis=0)
    ses = {"eventType": request.kind.title(), "mail": mail, request.kind: detail}
    sns = {
        "Type": "Notification",
        "MessageId": event_id,
        "TopicArn": SYNTHETIC_TOPIC_ARN,
        "Message": dumps(ses),
        "Timestamp": stamp,
    }
    return {"Records": [{"EventSource": "aws:sns", "EventVersion": "1.0", "Sns": sns}]}


def _brevo(request: EventRequest, message: dict[str, str], event_id: int) -> dict[str, object]:
    sent_at = datetime.fromisoformat(message["timestamp"])
    attempt = message["deliveryAttemptId"]
    return {
        "event": "spam" if request.kind == "complaint" else "delivered",
        "email": message["recipient"],
        "id": event_id,
        "date": sent_at.astimezone(BREVO_TIMEZONE).strftime("%Y-%m-%d %H:%M:%S"),
        "ts": int(request.timestamp.timestamp()),
        "ts_event": int(request.timestamp.timestamp()),
        "ts_epoch": int(sent_at.timestamp() * 1_000),
        "message-id": f"<{request.message_id}@simulator.invalid>",
        "X-Mailin-custom": f"deliveryAttemptId:{attempt}|environment:{request.environment}",
        "tags": [f"deliveryAttemptId:{attempt}", f"environment:{request.environment}"],
    }
