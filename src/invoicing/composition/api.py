from collections.abc import Callable
from functools import cache

from botocore.config import Config

from invoicing.adapters.lambda_invoke.lambda_invoice_mapper import LambdaInvoiceMapper
from invoicing.adapters.s3.s3_download_url_signer import S3DownloadUrlSigner
from invoicing.adapters.s3.s3_upload_url_signer import S3UploadUrlSigner
from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_service import AdmissionService
from invoicing.application.admission.batch_uploads import BatchUploads
from invoicing.application.admission.invoice_size_guard import InvoiceSizeGuard
from invoicing.application.batches.batch_queries import BatchQueries
from invoicing.application.delivery.delivery_capacity import DeliveryCapacity
from invoicing.application.document_actions.action_admission import ActionAdmission
from invoicing.application.feed.change_feed import ChangeFeed
from invoicing.application.restore.switch_package import INVOICE_CLIENT, INVOICE_SERIES
from invoicing.application.security.client_access import ClientAccess
from invoicing.application.security.download_urls import DownloadUrls
from invoicing.application.series.resolve_series_gap import ResolveSeriesGap
from invoicing.application.series.series_claims import SeriesClaims
from invoicing.composition.production_pilot import PILOT_ISSUER
from invoicing.composition.runtime import S3_CONFIG, Runtime
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.handlers.batch_handler import BatchHandler
from invoicing.handlers.document_action_handler import DocumentActionHandler
from invoicing.handlers.feed_handler import FeedHandler
from invoicing.handlers.gap_resolution_handler import GapResolutionHandler
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.handlers.m2m_handler import M2mHandler
from invoicing.ports.services.invoice_mapping_wire import (
    INVOICE_MAPPER_ARN,
    INVOICE_MAPPER_CLIENT,
    INVOICE_MAPPER_ISSUER,
)

MAPPER_TIMEOUT_SECONDS = 5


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
    cursor_key = runtime.secret("FEED_CURSOR_KEY")
    return runtime, M2mHandler(
        ClientAccess(runtime.store, runtime.clock),
        runtime.environment,
        pilot_issuer=runtime.settings.get(PILOT_ISSUER),
        pilot_client=runtime.settings.get(INVOICE_CLIENT),
        invoice=InvoiceHandler(
            service,
            _invoice_fields,
            _invoice_mapper(runtime),
            pilot_series=runtime.settings.get(INVOICE_SERIES),
        ),
        document_actions=DocumentActionHandler(
            ActionAdmission(
                runtime.store, objects, runtime.clock, runtime.faults, observer=runtime.observer
            )
        ),
        batches=BatchHandler(BatchQueries(service, runtime.store, cursor_key)),
        feed=FeedHandler(ChangeFeed(runtime.store, runtime.clock, cursor_key)),
        gaps=GapResolutionHandler(
            ResolveSeriesGap(runtime.store, SeriesClaims(objects), runtime.clock, runtime.observer)
        ),
        uploads=_uploads(runtime),
        downloads=_downloads(runtime),
        capacity=DeliveryCapacity(
            runtime.store,
            runtime.clock,
            int(runtime.settings["BREVO_CREDIT_CAPACITY"]),
            recipients=int(runtime.settings["DELIVERY_RECIPIENTS_PER_DOCUMENT"]),
            notices=int(runtime.settings["DELIVERY_NOTICES_PER_DOCUMENT"]),
        ),
    )


def _invoice_mapper(runtime: Runtime) -> Callable[[AdmissionScope, str], str] | None:
    if not runtime.dev or INVOICE_MAPPER_ARN not in runtime.settings:
        return None
    client = runtime.session.client(
        "lambda",
        config=Config(
            connect_timeout=MAPPER_TIMEOUT_SECONDS,
            read_timeout=MAPPER_TIMEOUT_SECONDS,
            retries={"total_max_attempts": 1},
        ),
    )
    return LambdaInvoiceMapper(
        client,
        runtime.settings[INVOICE_MAPPER_ARN],
        runtime.settings[INVOICE_MAPPER_CLIENT],
        runtime.settings[INVOICE_MAPPER_ISSUER],
    ).prepare


def _uploads(runtime: Runtime) -> BatchUploads | None:
    bucket = runtime.settings.get("STAGING_BUCKET")
    if not bucket:
        return None
    signer = S3UploadUrlSigner(runtime.session.client("s3", config=S3_CONFIG), bucket)
    return BatchUploads(signer, runtime.clock)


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
            path.endswith(
                (
                    "/invoices",
                    "/batches",
                    "/credit-notes",
                    "/debit-notes",
                    "/purchase-settlements",
                    "/waybills",
                    "/withholding-certificates",
                )
            )
        ):
            reply = runtime.observer.timed("AdmissionLatency", lambda: api.handle(event))
        case _:
            reply = api.handle(event)
    return proxy_response(reply)


def proxy_response(reply: HttpResponse) -> dict[str, JsonValue]:
    return {"statusCode": reply.status_code, "headers": dict(reply.headers), "body": reply.body}
