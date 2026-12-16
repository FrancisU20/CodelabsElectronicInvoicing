from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.series.series_identity import MAX_SEQUENTIAL, SeriesIdentity
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_store import StateStore


def indexed_document(
    store: StateStore, series: SeriesIdentity, number: int
) -> DocumentProgress | None:
    indexed = indexed_header(store, series, number)
    return indexed[0] if indexed else None


def indexed_header(
    store: StateStore, series: SeriesIdentity, number: int
) -> tuple[DocumentProgress, StateItem] | None:
    if number > MAX_SEQUENTIAL:
        return None
    indexed = store.get_strong(series.number(number))
    if indexed is None:
        return None
    identifier = indexed.attributes.get("documentId")
    if not isinstance(identifier, str):
        raise ValueError("Invalid series number record")
    header = store.get_strong(document_header_key(identifier))
    if header is None:
        raise ValueError("Indexed document missing")
    issuer = header.attributes.get("issuerId")
    revision = header.attributes.get("revision")
    if (
        not isinstance(issuer, str)
        or type(revision) is not int
        or header.attributes.get("fiscalEnvironment") != series.environment
        or header.attributes.get("seriesKey") != series.partition
        or header.attributes.get("sequential") != number
    ):
        raise ValueError("Invalid indexed document")
    return DocumentProgress(
        AdmissionTarget(issuer, series.environment), identifier, revision
    ), header
