from typing import Protocol

from invoicing.ports.objects.object_ref import ObjectRef


class DownloadUrlSigner(Protocol):
    def sign(self, reference: ObjectRef, expires_in: int) -> str: ...
