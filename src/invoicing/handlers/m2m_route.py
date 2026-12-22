from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote

READ = "invoicing/documents.read"
WRITE = "invoicing/documents.write"
FEED = "invoicing/feed.read"
SERIES = "invoicing/series.manage"
BATCH_UPLOADS = "batch-uploads"
DOWNLOAD = "download-urls"
REDELIVERIES = "deliveries"
CANCELLATIONS = "cancellation-requests"
INVOICE = "invoices"
CREDIT_NOTE = "credit-notes"
DEBIT_NOTE = "debit-notes"
PURCHASE_SETTLEMENT = "purchase-settlements"
WAYBILL = "waybills"
WITHHOLDING = "withholding-certificates"
CORRECTIONS = "corrections"
BATCHES = "batches"
PILOT_ACTIONS = frozenset(
    {
        INVOICE,
        CREDIT_NOTE,
        DEBIT_NOTE,
        PURCHASE_SETTLEMENT,
        WAYBILL,
        WITHHOLDING,
        BATCHES,
        CORRECTIONS,
        REDELIVERIES,
        CANCELLATIONS,
    }
)
BATCH = "batch"
BATCH_ITEMS = "items"
BATCH_READS = {BATCH, BATCH_ITEMS}
DOCUMENT = ""
DELIVERY_CAPACITY = "delivery-capacity"
ISSUER_PATH = re.compile(r"/v1/issuers/([^/]+)/(.+)")
DOCUMENT_PATH = re.compile(r"/v1/documents/([^/]+)(?:/([^/]+))?")
BATCH_PATH = re.compile(r"/v1/batches/([^/]+)(?:/(items))?")
SERIES_PATH = re.compile(r"series/[^/]+/gap-resolutions")
ISSUER_ROUTES = {
    ("POST", INVOICE): WRITE,
    ("POST", PURCHASE_SETTLEMENT): WRITE,
    ("POST", CREDIT_NOTE): WRITE,
    ("POST", DEBIT_NOTE): WRITE,
    ("POST", WAYBILL): WRITE,
    ("POST", WITHHOLDING): WRITE,
    ("POST", BATCHES): WRITE,
    ("POST", BATCH_UPLOADS): WRITE,
    ("GET", "changes"): FEED,
    ("GET", DELIVERY_CAPACITY): READ,
    ("GET", "snapshot"): FEED,
}
DOCUMENT_ROUTES = {
    ("GET", DOCUMENT): READ,
    ("POST", DOWNLOAD): READ,
    ("POST", CORRECTIONS): WRITE,
    ("POST", REDELIVERIES): WRITE,
    ("POST", CANCELLATIONS): WRITE,
}


@dataclass(frozen=True, slots=True)
class M2mRoute:
    scope: str
    action: str
    resource_id: str
    is_issuer: bool = False

    @classmethod
    def match(cls, method: str, path: str) -> M2mRoute | None:
        issuer = ISSUER_PATH.fullmatch(path)
        if issuer:
            action = issuer[2]
            scope = ISSUER_ROUTES.get((method, action))
            if method == "POST" and SERIES_PATH.fullmatch(action):
                scope = SERIES
            return cls(scope, action, _identifier(issuer[1]), True) if scope else None
        document = DOCUMENT_PATH.fullmatch(path)
        if document:
            action = document[2] or DOCUMENT
            scope = DOCUMENT_ROUTES.get((method, action))
            return cls(scope, action, _identifier(document[1])) if scope else None
        batch = BATCH_PATH.fullmatch(path)
        return (
            cls(READ, batch[2] or BATCH, _identifier(batch[1]))
            if batch and method == "GET"
            else None
        )


def _identifier(segment: str) -> str:
    identifier = unquote(segment, errors="strict")
    if not identifier.strip() or any(character in identifier for character in "/#?"):
        raise ValueError("Invalid path identifier")
    return identifier
