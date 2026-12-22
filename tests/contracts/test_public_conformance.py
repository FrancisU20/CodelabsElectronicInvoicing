import json
from collections.abc import Callable
from datetime import timedelta
from unittest.mock import Mock

import pytest

from contract.error_statuses import ERROR_STATUSES
from contract.public_operations import PUBLIC_OPERATIONS
from invoicing.application.admission.admission_error import NOT_CONFIRMED, AdmissionError
from invoicing.application.feed.feed_error import FeedError
from invoicing.application.feed.feed_keys import FEED_RETENTION
from invoicing.application.security.access_error import AccessError
from invoicing.application.security.access_error_code import AccessErrorCode
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.domain.hashing.canonical_json import JsonValue
from tests.contracts.public_api_rig import PublicApiRig
from tests.contracts.public_contract import (
    Node,
    assert_documented,
    content,
    examples,
    node,
    operation,
    violations,
)

CREATE = PUBLIC_OPERATIONS["createInvoice"].route
READ = PUBLIC_OPERATIONS["getDocument"].route
DOWNLOAD = PUBLIC_OPERATIONS["createDownloadUrl"].route
CHANGES = PUBLIC_OPERATIONS["listChanges"].route
FEEDS = ("listChanges", "getSnapshot")
SNAPSHOT = PUBLIC_OPERATIONS["getSnapshot"].route


def _invoice(**changes: JsonValue) -> Node:
    request = node(operation("createInvoice"), "requestBody")
    return {**node(examples(request)["externalNumbering"]), **changes}


def test_published_operations_answer_as_documented() -> None:
    rig = PublicApiRig()
    created = rig.call(CREATE, _invoice(deliveryEmail="buyer@example.com"))
    assert created.status_code == 202
    document = str(node(assert_documented("createInvoice", created))["id"])
    replay = rig.call(CREATE, _invoice(deliveryEmail="buyer@example.com"))
    assert replay.headers["Idempotent-Replay"] == "true"
    assert_documented("createInvoice", replay)
    replies = {
        "getDocument": rig.call(READ, document=document),
        "createDownloadUrl": rig.call(DOWNLOAD, {"variant": "signed"}),
        "listChanges": rig.call(CHANGES),
        "getSnapshot": rig.call(SNAPSHOT),
    }
    assert {name: reply.status_code for name, reply in replies.items()} == dict.fromkeys(
        replies, 200
    )
    changes = node(assert_documented("listChanges", replies.pop("listChanges")))
    assert isinstance(changes["events"], list) and changes["events"]
    assert all(assert_documented(name, reply) for name, reply in replies.items())


def test_automatic_numbering_example_requires_an_automatic_series() -> None:
    request = node(operation("createInvoice"), "requestBody")
    reply = PublicApiRig().call(CREATE, examples(request)["automaticNumbering"])
    assert (reply.status_code, json.loads(reply.body)) == (400, {"code": "INVALID_REQUEST"})


@pytest.mark.parametrize(
    "change",
    [
        {"total": 12.5},
        {"total": "12.505"},
        {"documentType": "04"},
        {"externalId": ""},
        {"secuencial": "000000000"},
        {"fechaEmision": "2026-12-10"},
        {"tipoIdentificacionComprador": "09"},
        {"detalles": []},
        {"pagos": []},
        {"pagos": [{"formaPago": "22", "total": "12.50"}]},
    ],
)
def test_requests_outside_the_schema_are_rejected(change: Node) -> None:
    payload = _invoice(**change)
    schema = node(content(node(operation("createInvoice"), "requestBody")), "schema")
    assert violations(schema, payload)
    assert PublicApiRig().call(CREATE, payload).status_code == 400


@pytest.mark.parametrize(("price", "total"), [("10.045", "10.05"), ("10.044", "10.04")])
def test_line_amounts_round_half_up(price: str, total: str) -> None:
    line = {**node(_line()), "precioUnitario": price}
    payment: JsonValue = [{"formaPago": "01", "total": total}]
    rig = PublicApiRig()
    assert (
        rig.call(CREATE, _invoice(detalles=[line], pagos=payment, total=total)).status_code == 202
    )
    mismatch = _invoice(detalles=[line], externalId="sale-2")
    assert rig.call(CREATE, mismatch, key="request-2").status_code == 400


def test_unknown_field_belongs_to_the_idempotent_content() -> None:
    rig = PublicApiRig()
    assert rig.call(CREATE, _invoice(note="first")).status_code == 202
    changed = rig.call(CREATE, _invoice(note="second"))
    assert node(assert_documented("createInvoice", changed))["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_changes_expire_after_the_documented_retention(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = PublicApiRig()
    assert rig.call(CREATE, _invoice()).status_code == 202
    rig.clock.advance(FEED_RETENTION + timedelta(seconds=1))
    issued = int(rig.clock.now().timestamp())
    monkeypatch.setattr(rig, "token", _renewed(rig.token, issued))
    expired = rig.call(CHANGES)
    assert expired.status_code == 410
    assert_documented("listChanges", expired)


def _renewed(
    token: Callable[..., dict[str, JsonValue]], issued: int
) -> Callable[..., dict[str, JsonValue]]:
    return lambda **claims: token(iat=str(issued), exp=str(issued + 3600), **claims)


def _line() -> JsonValue:
    lines = _invoice()["detalles"]
    assert isinstance(lines, list)
    return lines[0]


def _failure(name: str, code: str) -> Exception:
    if code in SigningErrorCode:
        return SigningError(SigningErrorCode(code))
    if code.startswith(("FEED_", "INVALID_FEED")):
        return FeedError(code)
    if code in AccessErrorCode and (code != AccessErrorCode.INVALID_REQUEST or name in FEEDS):
        return AccessError(AccessErrorCode(code))
    return AdmissionError(SeriesErrorCode(code) if code in SeriesErrorCode else code)


@pytest.mark.parametrize(
    ("name", "code"),
    [
        (name, code)
        for name, entry in PUBLIC_OPERATIONS.items()
        for code in entry.errors
        if (name, code) != ("createDownloadUrl", NOT_CONFIRMED)
    ],
)
def test_declared_errors_match_the_handler(name: str, code: str) -> None:
    rig = PublicApiRig()
    failure = _failure(name, code)
    service = Mock(side_effect=failure)
    rig.handler._invoice._service = Mock(admit=service, read=service)
    rig.handler._feed._feed = Mock(changes=service, snapshot=service)
    if isinstance(failure, AccessError):
        rig.handler._access = Mock(authenticate=service)
    payload: JsonValue = _invoice() if name == "createInvoice" else {"variant": "unknown"}
    reply = rig.call(PUBLIC_OPERATIONS[name].route, payload)
    assert reply.status_code == ERROR_STATUSES[code]
    body = assert_documented(name, reply)
    assert body == {"code": code}
    assert body in examples(node(operation(name), "responses", str(reply.status_code))).values()
