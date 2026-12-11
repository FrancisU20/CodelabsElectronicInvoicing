from functools import cache

from invoicing.adapters.s3.s3_download_url_signer import S3DownloadUrlSigner
from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.application.admission.admission_service import AdmissionService
from invoicing.application.admission.invoice_size_guard import InvoiceSizeGuard
from invoicing.application.delivery.delivery_capacity import DeliveryCapacity
from invoicing.application.feed.change_feed import ChangeFeed
from invoicing.application.security.client_access import ClientAccess
from invoicing.application.security.download_urls import DownloadUrls
from invoicing.application.series.resolve_series_gap import ResolveSeriesGap
from invoicing.application.series.series_claims import SeriesClaims
from invoicing.composition.runtime import S3_CONFIG, Runtime
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.handlers.feed_handler import FeedHandler
from invoicing.handlers.gap_resolution_handler import GapResolutionHandler
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.handlers.m2m_handler import M2mHandler


@cache
def _api() -> tuple[Runtime, M2mHandler]:
    runtime = Runtime()
    objects = runtime.objects()
    service = AdmissionService(
        objects,
        runtime.store,
        runtime.clock,
        runtime.faults,
        observer=runtime.observer,
        validate_size=InvoiceSizeGuard(runtime.store, SriInvoiceXml()).validate,
    )
    return runtime, M2mHandler(
        ClientAccess(runtime.store, runtime.clock),
        runtime.environment,
        invoice=InvoiceHandler(service, _invoice_fields),
        feed=FeedHandler(
            ChangeFeed(runtime.store, runtime.clock, runtime.secret("FEED_CURSOR_KEY"))
        ),
        gaps=GapResolutionHandler(
            ResolveSeriesGap(runtime.store, SeriesClaims(objects), runtime.clock, runtime.observer)
        ),
        downloads=_downloads(runtime),
        capacity=DeliveryCapacity(
            runtime.store,
            runtime.clock,
            int(runtime.settings["BREVO_CREDIT_CAPACITY"]),
            recipients=int(runtime.settings["DELIVERY_RECIPIENTS_PER_DOCUMENT"]),
            notices=int(runtime.settings["DELIVERY_NOTICES_PER_DOCUMENT"]),
        ),
    )


def _downloads(runtime: Runtime) -> DownloadUrls:
    signer = S3DownloadUrlSigner(
        runtime.session.client("s3", config=S3_CONFIG), runtime.settings["FISCAL_BUCKET"]
    )
    return DownloadUrls(
        runtime.store, runtime.objects(), signer, runtime.clock, observer=runtime.observer
    )


def _invoice_fields(payload: PayloadValue) -> dict[str, PayloadValue]:
    if not isinstance(payload, dict):
        raise ValueError("Expected an invoice object")
    return payload


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    runtime, api = _api()
    match event:
        case {"rawPath": str(path), "requestContext": {"http": {"method": "POST"}}} if (
            path.endswith("/invoices")
        ):
            reply = runtime.observer.timed("AdmissionLatency", lambda: api.handle(event))
        case _:
            reply = api.handle(event)
    return proxy_response(reply)


def proxy_response(reply: HttpResponse) -> dict[str, JsonValue]:
    return {"statusCode": reply.status_code, "headers": dict(reply.headers), "body": reply.body}
