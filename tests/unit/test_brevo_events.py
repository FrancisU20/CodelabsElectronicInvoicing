import httpx
import pytest

from invoicing.adapters.email.brevo_events import PAGE_SIZE, BrevoEvents
from invoicing.domain.states.delivery_status import DeliveryStatus
from tests.acceptance.test_delivery_safety import RECIPIENT, START

MESSAGE = "<billing@example.invalid>"
EVENT = {
    "messageId": MESSAGE,
    "date": START.isoformat(),
    "email": RECIPIENT,
    "event": "hardBounces",
}


def test_report_paginates_only_requested_message() -> None:
    def page(request: httpx.Request) -> httpx.Response:
        assert request.url.params["messageId"] == MESSAGE
        rows = (
            [EVENT]
            if request.url.params["offset"] == str(PAGE_SIZE)
            else [dict(EVENT, event="requests")] * PAGE_SIZE
        )
        return httpx.Response(200, json={"events": rows})

    reports = BrevoEvents("fixture", httpx.MockTransport(page))
    assert reports.read(MESSAGE) == ((RECIPIENT, DeliveryStatus.BOUNCED, START),)


@pytest.mark.parametrize(
    "change", [{"date": "2026-12-01"}, {"messageId": "web"}, {"event": "unrecognized"}]
)
def test_invalid_report_fails_closed_without_leaking_identifier(change: dict[str, str]) -> None:
    reply = httpx.Response(200, json={"events": [EVENT, EVENT | change]})
    reports = BrevoEvents("fixture", httpx.MockTransport(lambda request: reply))
    with pytest.raises(ValueError, match="^Brevo report unavailable or outside scope$"):
        reports.read(MESSAGE)


@pytest.mark.parametrize("status", [429, 503])
def test_report_unavailable_never_broadens_search(status: int) -> None:
    reports = BrevoEvents("fixture", httpx.MockTransport(lambda request: httpx.Response(status)))
    with pytest.raises(ValueError, match="unavailable"):
        reports.read(MESSAGE)


def test_pilot_refuses_webhook_before_loading_shared_credential(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from invoicing.composition.mail import events_handler
    from invoicing.composition.production_pilot import PILOT_ISSUER

    monkeypatch.setenv(PILOT_ISSUER, "issuer-one")
    assert events_handler(
        {"body": "{}", "headers": {"x-invoicing-webhook-key": "fixture"}}, None
    ) == {"statusCode": 403}
