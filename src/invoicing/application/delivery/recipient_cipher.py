from hmac import digest
from unicodedata import normalize

from invoicing.ports.services.recipient_encryption import RecipientEncryption

KEY_BYTES = 32


class RecipientCipher:
    def __init__(self, encryption: RecipientEncryption, matching_key: bytes) -> None:
        if len(matching_key) != KEY_BYTES:
            raise ValueError("Suppression requires a 256-bit matching key")
        self._encryption = encryption
        self._matching = matching_key

    def fingerprint(self, recipient: str) -> str:
        address = normalize("NFC", recipient.strip()).casefold()
        return digest(self._matching, address.encode(), "sha256").hex()

    def seal(self, recipient: str, binding: str) -> str:
        return self._encryption.seal(recipient, binding)

    def open(self, sealed: str, binding: str) -> str:
        return self._encryption.open(sealed, binding)
