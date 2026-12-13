from functools import cache
from os import environ

from boto3.session import Session

from invoicing.adapters.ride.branded_invoice_layout import BrandedInvoiceLayout
from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.adapters.s3.evidence_buckets import EvidenceBuckets
from invoicing.adapters.s3.s3_object_store import S3ObjectStore
from invoicing.application.delivery.ride_archive import RideArchive
from invoicing.application.delivery.ride_request import RECOVERY_SELECTION_MISSING, RideRequest
from invoicing.application.delivery.ride_selection_missing import RideSelectionMissing
from invoicing.composition.runtime import S3_CONFIG
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@cache
def _archive() -> RideArchive:
    fiscal_bucket = environ["FISCAL_BUCKET"]
    client = Session(region_name=environ["AWS_REGION"]).client("s3", config=S3_CONFIG)
    return RideArchive(
        S3ObjectStore(client, EvidenceBuckets("", fiscal_bucket)),
        InvoiceRide(),
        lambda style, logo: InvoiceRide(BrandedInvoiceLayout(style, logo)),
    )


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    request = RideRequest.decode(event, FiscalEnvironment(environ["FISCAL_ENVIRONMENT"]))
    try:
        reference = _archive().generate(request)
    except RideSelectionMissing:
        if not request.recover_only:
            raise
        return {"status": RECOVERY_SELECTION_MISSING}
    return {"key": reference.key, "versionId": reference.version_id}
