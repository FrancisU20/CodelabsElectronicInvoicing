from hashlib import sha256

from simulators.simulator_record import SimulatorRecord
from simulators.sri.access_key import AccessKey
from simulators.sri.receipt_objects import ReceiptObjects

RECEIPT_PREFIX = "synthetic-receipts"


def store_evidence(objects: ReceiptObjects, key: AccessKey, content: bytes) -> dict[str, str]:
    digest = sha256(content).hexdigest()
    object_key = _key(key, digest)
    return {"key": object_key, "versionId": objects.put(object_key, content), "sha256": digest}


def read_evidence(
    objects: ReceiptObjects, key: AccessKey, receipt: SimulatorRecord | None
) -> bytes | None:
    if receipt is None:
        return None
    fields = receipt.attributes
    digest, version, object_key = fields.get("sha256"), fields.get("versionId"), fields.get("key")
    if not digest or not version or object_key != _key(key, digest):
        return None
    content = objects.get(object_key, version)
    return content if content is not None and sha256(content).hexdigest() == digest else None


def _key(key: AccessKey, digest: str) -> str:
    return f"{RECEIPT_PREFIX}/{key.value}/{digest}.xml"
