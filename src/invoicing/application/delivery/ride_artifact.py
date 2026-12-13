from hashlib import sha256

from invoicing.application.document_progress import DocumentProgress
from invoicing.ports.objects.stored_object import StoredObject

RIDE_DIGEST_TAG = "sha256"


def ride_key(progress: DocumentProgress, *, authorized: bool) -> str:
    variant = "authorized" if authorized else "signed"
    target = progress.target
    return (
        f"delivered/{target.environment}/{target.issuer_id}/{progress.identifier}/"
        f"rev-{progress.revision}.{variant}.ride.pdf"
    )


def valid_ride_digest(stored: StoredObject) -> bool:
    return stored.tags.get(RIDE_DIGEST_TAG) == sha256(stored.content).hexdigest()
