import logging
import re
from datetime import datetime
from hashlib import sha256
from secrets import token_hex

from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.security.access_error import AccessError
from invoicing.application.security.access_error_code import AccessErrorCode
from invoicing.application.security.url_expiry import remaining_url_seconds
from invoicing.domain.hashing.canonical_json import canonical_json_bytes
from invoicing.ports.objects.upload_url_signer import UploadUrlSigner
from invoicing.ports.services.clock import Clock

LOGGER = logging.getLogger(__name__)
NONCE_BYTES = 16
NONCE_LENGTH = NONCE_BYTES * 2
UPLOAD_ID = re.compile(r"[0-9a-f]{64}")


def _owner(scope: AdmissionScope) -> str:
    identity = canonical_json_bytes([scope.environment, scope.client_id, scope.issuer_id])
    return sha256(identity).hexdigest()


def _identifier(owner: str, nonce: str) -> str:
    binding = sha256((owner + nonce).encode()).hexdigest()
    return nonce + binding[:NONCE_LENGTH]


def staging_key(scope: AdmissionScope, upload_id: str) -> str:
    owner = _owner(scope)
    if not UPLOAD_ID.fullmatch(upload_id) or upload_id != _identifier(
        owner, upload_id[:NONCE_LENGTH]
    ):
        raise ValueError("Invalid upload identifier")
    return _key(owner, upload_id)


def _key(owner: str, upload_id: str) -> str:
    return f"staging/{owner}/{upload_id}"


class BatchUploads:
    def __init__(self, signer: UploadUrlSigner, clock: Clock) -> None:
        self._signer = signer
        self._clock = clock

    def issue(self, scope: AdmissionScope, checked_at: datetime) -> tuple[str, str]:
        owner = _owner(scope)
        upload_id = _identifier(owner, token_hex(NONCE_BYTES))
        key = _key(owner, upload_id)
        expires = remaining_url_seconds(checked_at, self._clock.now())
        try:
            return upload_id, self._signer.sign(key, expires)
        except Exception as error:
            LOGGER.warning("upload_url_unavailable", extra={"error_type": type(error).__name__})
            raise AccessError(AccessErrorCode.AUTHORIZATION_UNAVAILABLE) from None
