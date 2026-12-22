import json
import logging
from collections.abc import Mapping
from datetime import datetime

from invoicing.application.admission.admission_error import NOT_CONFIRMED
from invoicing.application.admission.admission_records import batch_header_key, document_header_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.batch_uploads import BatchUploads
from invoicing.application.delivery.delivery_capacity import DeliveryCapacity
from invoicing.application.restore.switch_package import APPROVED_ISSUER, APPROVED_SERIES
from invoicing.application.security.access_error import AccessError
from invoicing.application.security.access_error_code import AccessErrorCode
from invoicing.application.security.client_access import ClientAccess
from invoicing.application.security.download_urls import DownloadUrls
from invoicing.application.security.download_variant import DownloadVariant
from invoicing.application.security.token_claims import TokenClaims
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.domain.hashing.canonical_json import JsonValue, json_object
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.batch_handler import BatchHandler
from invoicing.handlers.document_action_handler import DocumentActionHandler
from invoicing.handlers.feed_handler import FeedHandler
from invoicing.handlers.gap_resolution_handler import GapResolutionHandler
from invoicing.handlers.http_json import json_response
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.handlers.m2m_route import (
    BATCH_READS,
    BATCH_UPLOADS,
    BATCHES,
    CANCELLATIONS,
    CORRECTIONS,
    CREDIT_NOTE,
    DEBIT_NOTE,
    DELIVERY_CAPACITY,
    DOCUMENT,
    DOWNLOAD,
    FEED,
    INVOICE,
    PILOT_ACTIONS,
    PURCHASE_SETTLEMENT,
    READ,
    REDELIVERIES,
    SERIES,
    WAYBILL,
    WITHHOLDING,
    WRITE,
    M2mRoute,
)
from invoicing.ports.objects.upload_url_signer import IF_NONE_MATCH
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey

NO_STORE = {"Cache-Control": "no-store"}
STATUS = {
    AccessErrorCode.INVALID_TOKEN: 401,
    AccessErrorCode.INSUFFICIENT_SCOPE: 403,
    AccessErrorCode.CLIENT_DISABLED: 403,
    AccessErrorCode.ISSUER_NOT_PERMITTED: 403,
    AccessErrorCode.NOT_FOUND: 404,
    AccessErrorCode.AUTHORIZATION_UNAVAILABLE: 503,
    AccessErrorCode.ARTIFACT_NOT_AVAILABLE: 404,
    AccessErrorCode.INVALID_REQUEST: 400,
}
LOGGER = logging.getLogger(__name__)


class M2mHandler:
    def __init__(
        self,
        access: ClientAccess,
        environment: FiscalEnvironment,
        *,
        pilot_issuer: str | None = None,
        pilot_client: str | None = None,
        invoice: InvoiceHandler,
        feed: FeedHandler,
        gaps: GapResolutionHandler,
        downloads: DownloadUrls,
        batches: BatchHandler | None = None,
        uploads: BatchUploads | None = None,
        capacity: DeliveryCapacity | None = None,
        document_actions: DocumentActionHandler | None = None,
    ) -> None:
        self._access = access
        self._environment = environment
        self._pilot_issuer = pilot_issuer
        self._pilot_client = pilot_client
        if pilot_client is not None and (
            not pilot_client
            or pilot_issuer != APPROVED_ISSUER
            or environment != FiscalEnvironment.PRODUCTION
            or invoice.pilot_series != APPROVED_SERIES
        ):
            raise ValueError("Invalid pilot invoice client")
        self._invoice = invoice
        self._feed = feed
        self._gaps = gaps
        self._downloads = downloads
        self._batches = batches
        self._uploads = uploads
        self._capacity = capacity
        self._document_actions = document_actions

    def handle(self, event: JsonValue) -> HttpResponse:
        try:
            try:
                request, route = _request(event)
            except ValueError:
                raise AccessError(AccessErrorCode.INVALID_REQUEST) from None
            token = TokenClaims.read(_claims(event))
            token.require_scope(route.scope)
            if (
                self._pilot_issuer is not None
                and route.scope not in (READ, FEED)
                and not (
                    route.scope == WRITE
                    and route.action in PILOT_ACTIONS
                    and token.client_id == self._pilot_client
                )
            ):
                raise AccessError(AccessErrorCode.INSUFFICIENT_SCOPE)
            return self._authorized(token, route, request)
        except AccessError as error:
            return json_response(STATUS[error.code], {"code": error.code}, NO_STORE)

    def _authorized(
        self, token: TokenClaims, route: M2mRoute, request: HttpRequest
    ) -> HttpResponse:
        checked = self._access.checked_at() if route.action in {DOWNLOAD, BATCH_UPLOADS} else None
        fresh = checked is not None or (self._pilot_issuer is not None and route.scope == WRITE)
        self._access.authenticate(token, fresh=fresh)
        header = self._header(route, token.client_id)
        target = self._target(route, header)
        if (
            self._pilot_issuer is not None and target.issuer_id != self._pilot_issuer
        ) or not self._access.permits(token.client_id, target, fresh=fresh):
            code = (
                AccessErrorCode.ISSUER_NOT_PERMITTED
                if route.is_issuer and route.action != DELIVERY_CAPACITY
                else AccessErrorCode.NOT_FOUND
            )
            raise AccessError(code)
        if (
            self._pilot_issuer is not None
            and header is not None
            and header.attributes.get("fiscalStatus") == FiscalStatus.ADMISSION_PENDING
        ):
            return json_response(404, {"code": NOT_CONFIRMED}, NO_STORE)
        if checked is not None and route.action == BATCH_UPLOADS:
            return self._upload(token.client_id, target, checked)
        if checked is not None and header is not None:
            variant = _variant(request.body)
            url = self._downloads.issue(header, variant, checked)
            LOGGER.info("download_url_issued", extra={"variant": variant.value})
            return json_response(200, {"url": url}, NO_STORE)
        return self._dispatch(route, token.client_id, target, request)

    def _upload(self, client_id: str, target: AdmissionTarget, checked: datetime) -> HttpResponse:
        if self._uploads is None:
            raise AccessError(AccessErrorCode.AUTHORIZATION_UNAVAILABLE)
        upload_id, url = self._uploads.issue(self._scope(client_id, target), checked)
        return json_response(
            200,
            {"uploadId": upload_id, "url": url, "headers": {"If-None-Match": IF_NONE_MATCH}},
            NO_STORE,
        )

    def _header(self, route: M2mRoute, client_id: str) -> StateItem | None:
        if route.is_issuer:
            return None
        batch = route.action in BATCH_READS
        key = batch_header_key if batch else document_header_key
        header = self._access.read_strong(key(route.resource_id))
        if header is None or (
            (batch or "batchId" in header.attributes)
            and header.attributes.get("clientId") != client_id
        ):
            raise AccessError(AccessErrorCode.NOT_FOUND)
        return header

    def _target(self, route: M2mRoute, header: StateItem | None) -> AdmissionTarget:
        if header is None:
            return AdmissionTarget(route.resource_id, self._environment)
        issuer = header.attributes.get("issuerId")
        environment = header.attributes.get("fiscalEnvironment")
        if not isinstance(issuer, str) or not issuer or environment != self._environment:
            raise AccessError(AccessErrorCode.NOT_FOUND)
        return AdmissionTarget(issuer, self._environment)

    def _dispatch(
        self, route: M2mRoute, client_id: str, target: AdmissionTarget, request: HttpRequest
    ) -> HttpResponse:
        if route.action in BATCH_READS and self._batches is not None:
            return self._batches.handle(self._scope(client_id, target), route, request)
        if route.action == DELIVERY_CAPACITY:
            return self._delivery_capacity(target)
        if route.action in {CANCELLATIONS, REDELIVERIES} and self._document_actions is not None:
            return self._document_actions.handle(self._scope(client_id, target), route, request)
        if route.action == CORRECTIONS:
            return self._invoice.correct(self._scope(client_id, target), route.resource_id, request)
        if route.action in {
            INVOICE,
            CREDIT_NOTE,
            DEBIT_NOTE,
            PURCHASE_SETTLEMENT,
            WAYBILL,
            WITHHOLDING,
            DOCUMENT,
            BATCHES,
        }:
            return self._invoice.handle(self._scope(client_id, target), request)
        if route.scope == FEED:
            return self._feed.handle(self._scope(client_id, target), request)
        if route.scope == SERIES:
            return self._gaps.handle(self._scope(client_id, target), request)
        raise AccessError(AccessErrorCode.NOT_FOUND)

    def _delivery_capacity(self, target: AdmissionTarget) -> HttpResponse:
        key = StateKey(f"ISSUER#{target.issuer_id}", f"PROFILE#{target.environment}")
        if self._capacity is None or self._access.read_strong(key) is None:
            raise AccessError(AccessErrorCode.NOT_FOUND)
        return json_response(200, self._capacity.read(target.issuer_id), NO_STORE)

    def _scope(self, client_id: str, target: AdmissionTarget) -> AdmissionScope:
        key = StateKey(f"ISSUER#{target.issuer_id}", f"PROFILE#{target.environment}")
        profile = self._access.read_strong(key)
        fields = profile.attributes if profile is not None else {}
        match fields:
            case {"ruc": str(ruc), "activationGeneration": int(generation)}:
                try:
                    return AdmissionScope(
                        target.issuer_id,
                        client_id,
                        target.environment,
                        generation,
                        ruc,
                        CustodyPolicy.read(fields),
                        enforce_profile=True,
                    )
                except ValueError:
                    pass
        raise AccessError(AccessErrorCode.AUTHORIZATION_UNAVAILABLE)


def _claims(event: JsonValue) -> Mapping[str, JsonValue]:
    match event:
        case {"requestContext": {"authorizer": {"jwt": {"claims": dict(claims)}}}}:
            return claims
        case _:
            raise AccessError(AccessErrorCode.INVALID_TOKEN)


def _request(event: JsonValue) -> tuple[HttpRequest, M2mRoute]:
    match event:
        case {
            "version": "2.0",
            "rawPath": str(path),
            "requestContext": {"http": {"method": str(method)}},
            **fields,
        }:
            route = M2mRoute.match(method, path)
            if route is None:
                raise AccessError(AccessErrorCode.NOT_FOUND)
            headers = fields.get("headers")
            query = fields.get("rawQueryString")
            body = fields.get("body")
            if fields.get("isBase64Encoded"):
                raise AccessError(AccessErrorCode.INVALID_REQUEST)
            clean = (
                {name: value for name, value in headers.items() if isinstance(value, str)}
                if isinstance(headers, dict)
                else {}
            )
            request_path = (
                f"{path}?{query}"
                if (route.scope == FEED or route.action in BATCH_READS)
                and isinstance(query, str)
                and query
                else path
            )
            return HttpRequest(
                method, request_path, clean, body if isinstance(body, str) else ""
            ), route
        case _:
            raise AccessError(AccessErrorCode.INVALID_REQUEST)


def _variant(body: str) -> DownloadVariant:
    try:
        match json.loads(body, object_pairs_hook=json_object):
            case {"variant": str(variant)}:
                return DownloadVariant(variant)
    except (ValueError, RecursionError):
        raise AccessError(AccessErrorCode.INVALID_REQUEST) from None
    raise AccessError(AccessErrorCode.INVALID_REQUEST)
