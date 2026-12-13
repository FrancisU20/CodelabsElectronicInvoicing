from dataclasses import dataclass
from gzip import decompress
from hashlib import sha256

from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.state.state_item import StateItem


@dataclass(frozen=True, slots=True)
class SignedRevision:
    key: str
    version: str
    digest: str

    @classmethod
    def read(cls, item: StateItem) -> "SignedRevision":
        match item.attributes:
            case {
                "signedKey": str(key),
                "signedVersionId": str(version),
                "signedSha256": str(digest),
            }:
                return cls(key, version, digest)
            case _:
                raise ValueError("Missing signed revision references")

    def content(self, store: ObjectStore) -> bytes:
        source = store.get(self.key, version_id=self.version)
        if source is None:
            raise ValueError("Signed artifact is missing")
        content = decompress(source.content)
        if sha256(content).hexdigest() != self.digest:
            raise ValueError("Signed artifact digest mismatch")
        return content
