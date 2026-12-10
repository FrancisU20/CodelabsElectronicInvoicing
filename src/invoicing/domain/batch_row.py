import re
from uuid import NAMESPACE_URL, uuid5

BATCH_ROW_NAMESPACE = uuid5(NAMESPACE_URL, "urn:codelabs:invoicing:batch-row:v1")
CANONICAL_ULID = re.compile(r"[0-7][0-9A-HJKMNP-TV-Z]{25}")


def row_document_id(batch_id: str, position: int) -> str:
    if not CANONICAL_ULID.fullmatch(batch_id):
        raise ValueError("Batch ID must be a canonical ULID")
    if type(position) is not int or position < 1:
        raise ValueError("Batch row position must be a positive integer")
    return str(uuid5(BATCH_ROW_NAMESPACE, f"{batch_id}:{position}"))
