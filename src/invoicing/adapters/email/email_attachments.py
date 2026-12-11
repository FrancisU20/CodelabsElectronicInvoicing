from gzip import decompress

from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore


def attachment(objects: ObjectStore, reference: ObjectRef) -> tuple[str, bytes, str]:
    stored = objects.get(reference.key, version_id=reference.version_id)
    if stored is None:
        raise ValueError("Immutable delivery attachment is missing")
    name = reference.key.rsplit("/", 1)[-1]
    if name.endswith(".xml.gz"):
        return name.removesuffix(".gz"), decompress(stored.content), "application/xml"
    if name.endswith(".pdf"):
        return name, stored.content, "application/pdf"
    raise ValueError("Unsupported delivery attachment")
