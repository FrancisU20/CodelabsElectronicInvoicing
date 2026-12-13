from collections.abc import Mapping
from dataclasses import dataclass

from invoicing.ports.objects.object_ref import ObjectRef


@dataclass(frozen=True, slots=True)
class TemplateEvidence:
    object_ref: ObjectRef
    digest: str

    def attributes(self) -> dict[str, str]:
        return {
            "templateKey": self.object_ref.key,
            "templateVersionId": self.object_ref.version_id,
            "templateSha256": self.digest,
        }

    @classmethod
    def read(cls, attributes: Mapping[str, object]) -> "TemplateEvidence | None":
        match attributes:
            case {
                "templateKey": str(key),
                "templateVersionId": str(version),
                "templateSha256": str(digest),
            }:
                return cls(ObjectRef(key, version), digest)
            case _ if any(
                name in attributes
                for name in ("templateKey", "templateVersionId", "templateSha256")
            ):
                raise ValueError("Invalid template evidence reference")
            case _:
                return None
