from base64 import urlsafe_b64decode, urlsafe_b64encode
from secrets import token_bytes

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_BYTES = 12


class MemoryRecipientEncryption:
    def __init__(self, key: bytes) -> None:
        self._cipher = AESGCM(key)

    def seal(self, recipient: str, binding: str) -> str:
        nonce = token_bytes(NONCE_BYTES)
        encrypted = self._cipher.encrypt(nonce, recipient.encode(), binding.encode())
        return urlsafe_b64encode(nonce + encrypted).decode("ascii")

    def open(self, sealed: str, binding: str) -> str:
        content = urlsafe_b64decode(sealed)
        return self._cipher.decrypt(
            content[:NONCE_BYTES], content[NONCE_BYTES:], binding.encode()
        ).decode()
