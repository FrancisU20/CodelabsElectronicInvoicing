import json
from dataclasses import dataclass, field
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from unittest.mock import Mock

import pytest

from invoicing.adapters.lambda_invoke.lambda_invoice_mapper import LambdaInvoiceMapper
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_service import AdmissionService
from invoicing.application.admission.batch_uploads import BatchUploads
from invoicing.application.security.client_access import ClientAccess
from invoicing.application.security.download_urls import DownloadUrls
from invoicing.composition.codelabs_invoice_mapper import handler as map_codelabs_invoice
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.handlers.m2m_handler import M2mHandler
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_value import StateValue
from tests.acceptance.test_invoice_admission import BODY, BUSINESS_KEY, SCOPE, _validate_invoice
from tests.acceptance.test_series_turn import START
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.memory_upload_url_signer import MemoryUploadUrlSigner
from tests.fakes.recording_transition_observer import RecordingTransitionObserver
from tests.integration.acceptance_stores import AcceptanceStores

DOC = "/v1/documents/fiscal-fixture"
PROFILE = StateKey(f"CLIENT#{SCOPE.client_id}", "PROFILE")
OTHER = "other-issuer"
FEED = f"/v1/issuers/{SCOPE.issuer_id}/changes"
DOWNLOAD = f"{DOC}/download-urls"
READ_SCOPE = "invoicing/documents.read"
FEED_SCOPE = "invoicing/feed.read"
WRITE_SCOPE = "invoicing/documents.write"
SERIES_SCOPE = "invoicing/series.manage"


@dataclass
class SigningSpy:
    calls: list[tuple[ObjectRef, int]] = field(default_factory=list)

    def sign(self, reference: ObjectRef, expires_in: int) -> str:
        self.calls.append((reference, expires_in))
        return "https://fixture.invalid/sensitive-signed-url"


class SecurityRig:
    def __init__(self, stores: AcceptanceStores | None = None) -> None:
        selected = stores or AcceptanceStores(MemoryStateStore(), MemoryObjectStore())
        self.store = selected.state
        self.clock = MemoryClock(START)
        self.objects = selected.objects
        self.signer = SigningSpy()
        self.observer = RecordingTransitionObserver()
        self.feed = Mock()
        self.feed.handle.return_value.status_code = 200
        self.invoice = Mock()
        self.invoice.handle.return_value.status_code = 200
        self.store.transact(
            (
                StatePut(StateItem(PROFILE, {})),
                StatePut(
                    StateItem(
                        StateKey(
                            PROFILE.partition_key, f"ISSUER#{SCOPE.issuer_id}#{SCOPE.environment}"
                        ),
                        {},
                    )
                ),
                StatePut(
                    StateItem(
                        StateKey(f"ISSUER#{SCOPE.issuer_id}", f"PROFILE#{SCOPE.environment}"),
                        {
                            "ruc": SCOPE.issuer_ruc,
                            "activationGeneration": SCOPE.activation_generation,
                            "certificateStatus": "ACTIVE",
                            "activeCertificateVersion": "synthetic",
                            "activeCertificateFingerprint": "a" * 64,
                        },
                    )
                ),
            )
        )
        self.header(SCOPE.issuer_id)
        self.reference = self.objects.put_if_absent(
            f"signed/{SCOPE.environment}/{SCOPE.issuer_id}/123456/rev-1.xml.gz", b"fixture"
        )
        self.store.transact(
            (
                StatePut(
                    StateItem(
                        StateKey("DOC#fiscal-fixture", "REV#1"),
                        {
                            "signedKey": self.reference.key,
                            "signedVersionId": self.reference.version_id,
                        },
                    )
                ),
            )
        )
        self.downloads = DownloadUrls(
            self.store,
            self.objects,
            self.signer,
            self.clock,
            observer=self.observer,
        )
        self.handler = M2mHandler(
            ClientAccess(self.store, self.clock),
            SCOPE.environment,
            invoice=self.invoice,
            feed=self.feed,
            gaps=Mock(),
            downloads=self.downloads,
        )

    def header(self, issuer: str, **attributes: StateValue) -> None:
        self.store.transact(
            (
                StatePut(
                    StateItem(
                        document_header_key("fiscal-fixture"),
                        {
                            "issuerId": issuer,
                            "fiscalEnvironment": SCOPE.environment,
                            "revision": 1,
                            "fiscalStatus": FiscalStatus.SIGNED,
                            "accessKey": "123456",
                            **attributes,
                        },
                    )
                ),
            )
        )

    def token(self, **claims: JsonValue) -> dict[str, JsonValue]:
        issued = int(START.timestamp())
        return {
            "client_id": SCOPE.client_id,
            "token_use": "access",
            "iat": str(issued),
            "exp": str(issued + 14400),
            "scope": f"{READ_SCOPE} {WRITE_SCOPE} {FEED_SCOPE} {SERIES_SCOPE}",
            **claims,
        }

    def event(self, method: str, path: str, **claims: JsonValue) -> dict[str, JsonValue]:
        return {
            "version": "2.0",
            "rawPath": path,
            "rawQueryString": "",
            "body": '{"variant":"signed"}',
            "headers": {"client_id": "untrusted"},
            "requestContext": {
                "http": {"method": method},
                "authorizer": {"jwt": {"claims": self.token(**claims)}},
            },
        }


@pytest.mark.arch("§6 §9 P-07")
@pytest.mark.parametrize(
    "route_suffix",
    ["purchase-settlements", "credit-notes", "debit-notes", "withholding-certificates", "waybills"],
)
def test_credit_note_route_uses_the_existing_m2m_write_scope(
    acceptance_stores: AcceptanceStores,
    route_suffix: str,
) -> None:
    rig = SecurityRig(acceptance_stores)
    route = f"/v1/issuers/{SCOPE.issuer_id}/{route_suffix}"
    event = rig.event("POST", route, scope=READ_SCOPE)
    assert rig.handler.handle(event).status_code == 403

    authorized = rig.event("POST", route)
    authorized["headers"] = {"Idempotency-Key": "credit-note-fixture"}
    assert rig.handler.handle(authorized).status_code == 200
    rig.invoice.handle.assert_called_once()


@pytest.mark.arch("§9 P-10")
def test_blocking_denies_new_download_despite_warm_api_cache(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    acceptance_stores: AcceptanceStores,
) -> None:
    rig = SecurityRig(acceptance_stores)
    get_strong = rig.store.get_strong
    revision_key = StateKey("DOC#fiscal-fixture", "REV#1")

    def delayed(key: StateKey) -> StateItem | None:
        if key == revision_key:
            rig.clock.advance(timedelta(seconds=3))
        return get_strong(key)

    monkeypatch.setattr(rig.store, "get_strong", delayed)
    caplog.set_level("INFO")
    old = rig.handler.handle(rig.event("POST", DOWNLOAD))
    assert old.status_code == 200 and old.headers["Cache-Control"] == "no-store"
    assert rig.signer.calls == [(rig.reference, 297)]
    assert any(record.message == "download_url_issued" for record in caplog.records)
    assert all("sensitive-signed-url" not in str(record.__dict__) for record in caplog.records)

    rig.clock.advance(timedelta(seconds=7))
    assert rig.handler.handle(rig.event("GET", FEED)).status_code == 200
    rig.store.transact(
        (StatePut(StateItem(PROFILE, {"disabledAt": int(rig.clock.now().timestamp())})),)
    )
    rig.clock.advance(timedelta(seconds=29))
    assert rig.handler.handle(rig.event("GET", FEED)).status_code == 200
    denied = rig.handler.handle(rig.event("POST", DOWNLOAD))
    assert (denied.status_code, json.loads(denied.body)) == (403, {"code": "CLIENT_DISABLED"})
    rig.clock.advance(timedelta(seconds=31))
    assert rig.handler.handle(rig.event("GET", FEED)).status_code == 403
    assert len(rig.signer.calls) == 1


@pytest.mark.arch("§9 P-07")
@pytest.mark.parametrize(
    ("method", "suffix"),
    [
        ("GET", ""),
        ("POST", "/download-urls"),
        ("POST", "/corrections"),
        ("POST", "/deliveries"),
        ("POST", "/cancellation-requests"),
    ],
)
def test_document_routes_hide_cross_issuer_existence(method: str, suffix: str) -> None:
    rig = SecurityRig()
    rig.header(OTHER)
    cross = rig.handler.handle(rig.event(method, DOC + suffix))
    absent = rig.handler.handle(rig.event(method, "/v1/documents/missing" + suffix))
    assert cross == absent
    assert cross.status_code == 404
    assert rig.signer.calls == []
    rig.invoice.handle.assert_not_called()


@pytest.mark.arch("§9 P-07")
@pytest.mark.parametrize(
    ("method", "suffix"),
    [
        ("GET", ""),
        ("POST", "/download-urls"),
        ("POST", "/corrections"),
        ("POST", "/deliveries"),
        ("POST", "/cancellation-requests"),
    ],
)
def test_document_routes_hide_cross_environment_existence(method: str, suffix: str) -> None:
    rig = SecurityRig()
    rig.header(SCOPE.issuer_id, fiscalEnvironment=FiscalEnvironment.PRODUCTION)
    cross = rig.handler.handle(rig.event(method, DOC + suffix))
    absent = rig.handler.handle(rig.event(method, "/v1/documents/missing" + suffix))
    assert cross == absent
    assert cross.status_code == 404
    assert rig.signer.calls == []
    rig.invoice.handle.assert_not_called()


@pytest.mark.arch("§9 P-07")
@pytest.mark.parametrize("route", ["changes", "snapshot"])
def test_feed_routes_deny_other_issuer(route: str) -> None:
    rig = SecurityRig()
    denied = rig.handler.handle(rig.event("GET", f"/v1/issuers/{OTHER}/{route}"))
    assert (denied.status_code, json.loads(denied.body)) == (403, {"code": "ISSUER_NOT_PERMITTED"})
    rig.feed.handle.assert_not_called()


@pytest.mark.arch("§9")
@pytest.mark.parametrize(
    ("claims", "profile", "status", "code"),
    [
        ({"token_use": "id"}, {}, 401, "INVALID_TOKEN"),
        ({"client_id": ""}, {}, 401, "INVALID_TOKEN"),
        ({"scope": READ_SCOPE}, {}, 403, "INSUFFICIENT_SCOPE"),
        ({}, {"disabledAt": 0}, 403, "CLIENT_DISABLED"),
        ({}, None, 403, "CLIENT_DISABLED"),
        (
            {"iat": str(int(START.timestamp()) - 14400), "exp": str(int(START.timestamp()))},
            {},
            401,
            "INVALID_TOKEN",
        ),
        ({}, {"tokensValidAfter": int(START.timestamp()) + 1}, 401, "INVALID_TOKEN"),
        ({"exp": str(int(START.timestamp()) + 14401)}, {}, 401, "INVALID_TOKEN"),
        (
            {"exp": str(int(START.timestamp()) + 86400)},
            {"tokenProfile": "EVALUATED_INTEGRATION"},
            200,
            None,
        ),
    ],
)
def test_token_validation_contract(
    claims: dict[str, JsonValue],
    profile: dict[str, StateValue] | None,
    status: int,
    code: str | None,
) -> None:
    rig = SecurityRig()
    operation = StateDelete(PROFILE) if profile is None else StatePut(StateItem(PROFILE, profile))
    rig.store.transact((operation,))
    answer = rig.handler.handle(rig.event("GET", FEED, **claims))
    assert answer.status_code == status
    if code is not None:
        assert json.loads(answer.body) == {"code": code}


@pytest.mark.arch("§9")
@pytest.mark.parametrize(
    ("method", "route"),
    [
        *[
            ("POST", f"/v1/issuers/{SCOPE.issuer_id}/{route}")
            for route in (
                "invoices",
                "purchase-settlements",
                "credit-notes",
                "debit-notes",
                "waybills",
                "withholding-certificates",
                "batches",
                "batch-uploads",
            )
        ],
        ("GET", "/v1/batches/batch-fixture"),
        ("GET", "/v1/batches/batch-fixture/items"),
        ("GET", DOC),
        ("POST", DOWNLOAD),
        ("POST", f"{DOC}/corrections"),
        ("POST", f"{DOC}/deliveries"),
        ("POST", f"{DOC}/cancellation-requests"),
        ("GET", FEED),
        ("GET", f"/v1/issuers/{SCOPE.issuer_id}/snapshot"),
        ("POST", f"/v1/issuers/{SCOPE.issuer_id}/series/001-001-01/gap-resolutions"),
    ],
)
def test_each_route_requires_its_scope(method: str, route: str) -> None:
    rig = SecurityRig()
    answer = rig.handler.handle(rig.event(method, route, scope="invoicing/unrelated"))
    assert (answer.status_code, json.loads(answer.body)) == (403, {"code": "INSUFFICIENT_SCOPE"})


@pytest.mark.arch("§9 P-10")
def test_expired_profile_cache_is_not_reused_when_strong_read_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = SecurityRig()
    assert rig.handler.handle(rig.event("GET", FEED)).status_code == 200
    read = rig.store.get_strong

    def unavailable(key: StateKey) -> StateItem | None:
        if key == PROFILE:
            raise OSError("fixture")
        return read(key)

    monkeypatch.setattr(rig.store, "get_strong", unavailable)
    rig.clock.advance(timedelta(seconds=30))
    answer = rig.handler.handle(rig.event("GET", FEED))
    assert (answer.status_code, json.loads(answer.body)) == (
        503,
        {"code": "AUTHORIZATION_UNAVAILABLE"},
    )
    rig.feed.handle.assert_called_once()


@pytest.mark.arch("§9 P-10")
def test_download_refuses_when_artifact_lookup_consumes_full_lifetime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = SecurityRig()
    read = rig.store.get_strong

    def delayed(key: StateKey) -> StateItem | None:
        if key == StateKey("DOC#fiscal-fixture", "REV#1"):
            rig.clock.advance(timedelta(minutes=5))
        return read(key)

    monkeypatch.setattr(rig.store, "get_strong", delayed)
    answer = rig.handler.handle(rig.event("POST", DOWNLOAD))
    assert answer.status_code == 503
    assert not rig.signer.calls


@pytest.mark.arch("§9 P-10")
def test_download_bypasses_warm_issuer_permission_cache() -> None:
    rig = SecurityRig()
    assert rig.handler.handle(rig.event("GET", DOC)).status_code == 200
    permission = StateKey(PROFILE.partition_key, f"ISSUER#{SCOPE.issuer_id}#{SCOPE.environment}")
    rig.store.transact((StateDelete(permission),))
    answer = rig.handler.handle(rig.event("POST", DOWNLOAD))
    assert (answer.status_code, json.loads(answer.body)) == (404, {"code": "NOT_FOUND"})
    assert not rig.signer.calls


@pytest.mark.arch("§9")
@pytest.mark.parametrize(
    ("status", "code"),
    [
        (FiscalStatus.AUTHORIZED, 404),
        (FiscalStatus.NOT_AUTHORIZED, 404),
        (FiscalStatus.SIGNED, 200),
    ],
)
def test_ride_selection_never_falls_back_after_definitive_result(
    status: FiscalStatus, code: int
) -> None:
    rig = SecurityRig()
    rig.header(SCOPE.issuer_id, fiscalStatus=status)
    key = f"delivered/{SCOPE.environment}/{SCOPE.issuer_id}/fiscal-fixture/rev-1.signed.ride.pdf"
    content = b"fixture-pdf"
    signed = rig.objects.put_if_absent(key, content, tags={"sha256": sha256(content).hexdigest()})
    request = rig.event("POST", DOWNLOAD)
    request["body"] = '{"variant":"ride"}'
    assert rig.handler.handle(request).status_code == code
    assert rig.signer.calls == ([(signed, 300)] if code == 200 else [])


@pytest.mark.arch("§9")
def test_ride_with_invalid_digest_is_not_presigned() -> None:
    rig = SecurityRig()
    rig.header(SCOPE.issuer_id, fiscalStatus=FiscalStatus.AUTHORIZED)
    key = (
        f"delivered/{SCOPE.environment}/{SCOPE.issuer_id}/fiscal-fixture/rev-1.authorized.ride.pdf"
    )
    rig.objects.put_if_absent(key, b"fixture-pdf", tags={"sha256": "invalid"})
    request = rig.event("POST", DOWNLOAD)
    request["body"] = '{"variant":"ride"}'
    assert rig.handler.handle(request).status_code == 503
    assert rig.observer.metrics == ["RideDownloadDigestMismatch"]
    assert not rig.signer.calls


@pytest.mark.arch("§9 P-07")
@pytest.mark.parametrize("wrong_revision", [False, True])
def test_authorized_download_only_uses_the_current_revision(wrong_revision: bool) -> None:
    rig = SecurityRig()
    revision = 1 if wrong_revision else 2
    key = f"authorized/{SCOPE.environment}/{SCOPE.issuer_id}/123456/rev-{revision}.xml.gz"
    archived = rig.objects.put_if_absent(key, b"fixture-authorized")
    rig.header(
        SCOPE.issuer_id,
        fiscalStatus=FiscalStatus.AUTHORIZED,
        revision=2,
        authorizedKey=archived.key,
        authorizedVersionId=archived.version_id,
    )
    request = rig.event("POST", DOWNLOAD)
    request["body"] = '{"variant":"authorized"}'
    answer = rig.handler.handle(request)
    assert answer.status_code == (404 if wrong_revision else 200)
    assert rig.signer.calls == ([] if wrong_revision else [(archived, 300)])


@pytest.mark.arch("§9")
def test_gateway_claims_are_required_even_when_headers_supply_a_client() -> None:
    rig = SecurityRig()
    request = rig.event("GET", FEED)
    request["requestContext"] = {"http": {"method": "GET"}}
    request["headers"] = {"client_id": SCOPE.client_id, "scope": FEED_SCOPE, "token_use": "access"}
    assert rig.handler.handle(request).status_code == 401
    rig.feed.handle.assert_not_called()


@pytest.mark.arch("§9")
def test_internal_value_error_is_not_reported_as_bad_request() -> None:
    rig = SecurityRig()
    rig.feed.handle.side_effect = ValueError("fixture")

    with pytest.raises(ValueError, match="fixture"):
        rig.handler.handle(rig.event("GET", FEED))


@pytest.mark.arch("§9")
def test_encoded_blank_issuer_is_reported_as_bad_request() -> None:
    rig = SecurityRig()
    answer = rig.handler.handle(rig.event("GET", "/v1/issuers/%20/changes"))
    assert (answer.status_code, json.loads(answer.body)) == (400, {"code": "INVALID_REQUEST"})


@pytest.mark.arch("§9")
def test_download_signer_failure_emits_metric_and_safe_structured_log(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = SecurityRig()

    def fail_sign(reference: ObjectRef, expires_in: int) -> str:
        raise OSError("fixture-private-key-or-url")

    monkeypatch.setattr(rig.signer, "sign", fail_sign)
    answer = rig.handler.handle(rig.event("POST", DOWNLOAD))
    assert (answer.status_code, json.loads(answer.body)) == (
        503,
        {"code": "AUTHORIZATION_UNAVAILABLE"},
    )
    assert rig.observer.metrics == ["DownloadUrlUnavailable"]
    (record,) = [
        record for record in caplog.records if record.message == "download_url_unavailable"
    ]
    assert record.__dict__["error_type"] == "OSError"
    assert "fixture-private-key-or-url" not in str(record.__dict__)
    assert rig.reference.key not in str(record.__dict__)


def _mapped_api(rig: SecurityRig, transport: Mock) -> M2mHandler:
    mapper = LambdaInvoiceMapper(
        transport, "mapper-fixture:active", SCOPE.client_id, SCOPE.issuer_id
    )
    service = AdmissionService(
        rig.objects, rig.store, rig.clock, MemoryFaultInjector(frozenset()), observer=rig.observer
    )
    return M2mHandler(
        ClientAccess(rig.store, rig.clock),
        SCOPE.environment,
        invoice=InvoiceHandler(service, _validate_invoice, mapper.prepare),
        feed=rig.feed,
        gaps=Mock(),
        downloads=rig.downloads,
    )


def _mapped_invoice_event(rig: SecurityRig, issuer: str) -> dict[str, JsonValue]:
    event = rig.event("POST", f"/v1/issuers/{issuer}/invoices")
    return {**event, "body": BODY, "headers": {"Idempotency-Key": "codelabs-test"}}


def _invoke_mapper(**request: bytes) -> dict[str, int | BytesIO]:
    envelope = map_codelabs_invoice(json.loads(request["Payload"]), None)
    return {"StatusCode": 200, "Payload": BytesIO(json.dumps(envelope).encode())}


@pytest.mark.arch("§4.1 §9")
def test_mapped_invoice_replay_survives_an_unavailable_mapper() -> None:
    rig, transport = SecurityRig(), Mock()
    transport.invoke.side_effect = _invoke_mapper
    api = _mapped_api(rig, transport)
    event = _mapped_invoice_event(rig, SCOPE.issuer_id)

    first = api.handle(event)
    transport.invoke.side_effect = ValueError("Unavailable fixture mapper")
    replay = api.handle(event)

    assert (first.status_code, replay.status_code) == (202, 202)
    assert first.body == replay.body
    assert first.headers["Location"] == replay.headers["Location"]
    assert replay.headers["Idempotent-Replay"] == "true"
    assert transport.invoke.call_count == 1


@pytest.mark.arch("§4.1 §9")
@pytest.mark.parametrize("issuer,status", [(OTHER, 403), (SCOPE.issuer_id, 503)])
def test_invoice_mapper_failure_or_issuer_denial_cannot_admit(issuer: str, status: int) -> None:
    rig, transport = SecurityRig(), Mock()
    transport.invoke.return_value = {
        "StatusCode": 200,
        "FunctionError": "Unhandled",
        "Payload": BytesIO(b"{}"),
    }

    reply = _mapped_api(rig, transport).handle(_mapped_invoice_event(rig, issuer))

    assert reply.status_code == status
    assert rig.store.get_strong(BUSINESS_KEY) is None
    assert transport.invoke.call_count == int(status == 503)


@pytest.mark.arch("§4.1 §9")
def test_authorized_second_client_uses_the_existing_invoice_path() -> None:
    rig, transport = SecurityRig(), Mock()
    client_id = "second-client"
    profile = StateKey(f"CLIENT#{client_id}", "PROFILE")
    permission = StateKey(profile.partition_key, f"ISSUER#{SCOPE.issuer_id}#{SCOPE.environment}")
    rig.store.transact((StatePut(StateItem(profile, {})), StatePut(StateItem(permission, {}))))
    event = rig.event("POST", f"/v1/issuers/{SCOPE.issuer_id}/invoices", client_id=client_id)
    request: dict[str, JsonValue] = {
        **event,
        "body": BODY,
        "headers": {"Idempotency-Key": "second-client-test"},
    }

    reply = _mapped_api(rig, transport).handle(request)

    assert reply.status_code == 202
    transport.invoke.assert_not_called()


@pytest.mark.arch("§4.1 §9")
def test_canonical_mapper_cannot_change_the_invoice_business_identity() -> None:
    rig, transport = SecurityRig(), Mock()
    altered = BODY.replace("sale-test", "altered-sale")
    transport.invoke.return_value = {
        "StatusCode": 200,
        "Payload": BytesIO(json.dumps({"body": altered}).encode()),
    }

    reply = _mapped_api(rig, transport).handle(_mapped_invoice_event(rig, SCOPE.issuer_id))

    assert reply.status_code == 503
    assert rig.store.get_strong(BUSINESS_KEY) is None
    assert rig.store.get_strong(StateKey(BUSINESS_KEY.partition_key, "EXT#altered-sale")) is None


@pytest.mark.arch("§6 §9 P-10")
@pytest.mark.parametrize("route", [DOWNLOAD, f"/v1/issuers/{SCOPE.issuer_id}/batch-uploads"])
def test_signed_url_lifetime_includes_authorization_reads(
    route: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = SecurityRig()
    uploads = MemoryUploadUrlSigner()
    handler = M2mHandler(
        ClientAccess(rig.store, rig.clock),
        SCOPE.environment,
        invoice=rig.invoice,
        feed=rig.feed,
        gaps=Mock(),
        downloads=rig.downloads,
        uploads=BatchUploads(uploads, rig.clock),
    )
    read = rig.store.get_strong

    def delayed_profile(key: StateKey) -> StateItem | None:
        profile = read(key)
        if key == PROFILE:
            rig.clock.advance(timedelta(seconds=7))
        return profile

    monkeypatch.setattr(rig.store, "get_strong", delayed_profile)
    reply = handler.handle(rig.event("POST", route))
    assert reply.status_code == 200
    assert [seconds for _, seconds in (*rig.signer.calls, *uploads.calls)] == [293]


@pytest.mark.arch("§9")
@pytest.mark.parametrize(
    "path", ["invoices", "batch-uploads", "batches", "series/one/gap-resolutions"]
)
def test_pilot_blocks_writes_even_with_an_overprivileged_token(path: str) -> None:
    rig = SecurityRig()
    handler = _pilot_handler(rig)
    assert handler.handle(rig.event("GET", FEED)).status_code == 200
    denied = handler.handle(rig.event("POST", f"/v1/issuers/{SCOPE.issuer_id}/{path}"))
    assert denied.status_code == 403
    rig.invoice.handle.assert_not_called()


@pytest.mark.arch("§4.1 §9")
def test_pilot_read_preserves_pending_admission_without_trying_activation() -> None:
    rig = SecurityRig()
    rig.header(SCOPE.issuer_id, fiscalStatus=FiscalStatus.ADMISSION_PENDING)
    pending = _pilot_handler(rig).handle(rig.event("GET", DOC))
    assert (
        pending.status_code == 404 and json.loads(pending.body)["code"] == "ADMISSION_NOT_CONFIRMED"
    )
    assert not rig.invoice.mock_calls


def _pilot_handler(rig: SecurityRig) -> M2mHandler:
    return M2mHandler(
        ClientAccess(rig.store, rig.clock),
        SCOPE.environment,
        pilot_issuer=SCOPE.issuer_id,
        invoice=rig.invoice,
        feed=rig.feed,
        gaps=Mock(),
        downloads=rig.downloads,
    )


@pytest.mark.arch("§4.1 §9 §15")
def test_invoice_pilot_checks_series_before_replay_and_revocation_before_admission() -> None:
    rig = SecurityRig()
    permission = StateKey(PROFILE.partition_key, "ISSUER#codelabs#PRODUCTION")
    profile = rig.store.get_strong(
        StateKey(f"ISSUER#{SCOPE.issuer_id}", f"PROFILE#{SCOPE.environment}")
    )
    assert profile
    rig.store.transact(
        (
            StatePut(StateItem(permission, {})),
            StatePut(
                StateItem(StateKey("ISSUER#codelabs", "PROFILE#PRODUCTION"), profile.attributes)
            ),
        )
    )
    service = AdmissionService(
        rig.objects, rig.store, rig.clock, MemoryFaultInjector(frozenset()), observer=rig.observer
    )
    handler = M2mHandler(
        ClientAccess(rig.store, rig.clock),
        FiscalEnvironment.PRODUCTION,
        pilot_issuer="codelabs",
        pilot_client=SCOPE.client_id,
        invoice=InvoiceHandler(service, _validate_invoice, pilot_series="001-001"),
        feed=rig.feed,
        gaps=Mock(),
        downloads=rig.downloads,
    )
    event = _mapped_invoice_event(rig, "codelabs")
    assert handler.handle(event).status_code == 202
    assert handler.handle(event).headers["Idempotent-Replay"] == "true"
    crossed = BODY.replace('"ptoEmi":"001"', '"ptoEmi":"002"')
    assert handler.handle({**event, "body": crossed}).status_code == 403
    assert handler.handle(_mapped_invoice_event(rig, OTHER)).status_code == 403
    denied = ("batch-uploads", "series/001-001/gap-resolutions")
    assert {
        handler.handle(rig.event("POST", f"/v1/issuers/codelabs/{path}")).status_code
        for path in denied
    } == {403}
    kinds = ("invoices", "credit-notes", "debit-notes", "purchase-settlements", "waybills")
    issued = (*kinds, "withholding-certificates", "batches")
    opened = [f"/v1/issuers/codelabs/{path}" for path in issued]
    assert {handler.handle(rig.event("POST", path)).status_code for path in opened} == {400}
    assert {
        handler.handle(rig.event("POST", path, client_id="other")).status_code for path in opened
    } == {403}
    rig.store.transact((StateDelete(permission),))
    assert handler.handle(event).status_code == 403


@pytest.mark.arch("§9 §15")
@pytest.mark.parametrize("action", ["corrections", "deliveries", "cancellation-requests"])
def test_pilot_changes_documents_only_for_its_managed_client(action: str) -> None:
    rig = SecurityRig()
    rig.invoice.pilot_series = "001-001"
    rig.invoice.correct.return_value.status_code = 202
    actions = Mock()
    actions.handle.return_value.status_code = 202
    production = FiscalEnvironment.PRODUCTION
    access = Mock(spec=ClientAccess)
    access.read_strong.side_effect = [
        StateItem(
            document_header_key("fiscal-fixture"),
            {"issuerId": "codelabs", "fiscalEnvironment": production},
        ),
        StateItem(
            StateKey("ISSUER#codelabs", f"PROFILE#{production}"),
            {"ruc": SCOPE.issuer_ruc, "activationGeneration": 1},
        ),
    ]
    handler = M2mHandler(
        access,
        production,
        pilot_issuer="codelabs",
        pilot_client=SCOPE.client_id,
        invoice=rig.invoice,
        feed=rig.feed,
        gaps=Mock(),
        downloads=rig.downloads,
        document_actions=actions,
    )
    path = f"{DOC}/{action}"
    assert handler.handle(rig.event("POST", path, client_id="other")).status_code == 403
    assert not access.mock_calls
    assert handler.handle(rig.event("POST", path)).status_code == 202
