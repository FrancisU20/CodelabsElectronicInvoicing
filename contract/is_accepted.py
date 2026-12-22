from hashlib import sha256

from invoicing.domain.hashing.canonical_json import JsonValue


def is_accepted(content: bytes, decision: JsonValue) -> bool:
    match decision:
        case {"contractSha256": str(digest), "reason": str(reason), "decidedAt": str(moment)}:
            return bool(reason and moment) and digest == sha256(content).hexdigest()
        case _:
            return False
