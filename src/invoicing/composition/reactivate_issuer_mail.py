from invoicing.application.delivery.mail_reputation import MailReputation
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue

MAX_OPERATIONAL_REASON_LENGTH = 256


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    match event:
        case {"issuerId": str(issuer), "reason": str(reason)} if (
            issuer.strip()
            and not any(character in issuer for character in "/#?")
            and 0 < len(reason.strip()) <= MAX_OPERATIONAL_REASON_LENGTH
            and reason.isprintable()
        ):
            runtime = Runtime()
            runtime.require_issuer(issuer)
            reputation = MailReputation(
                runtime.store,
                runtime.environment,
                runtime.clock,
                runtime.observer.increment,
                runtime.faults,
            )
            return {"reactivated": reputation.reactivate(issuer, reason.strip())}
        case _:
            raise ValueError("Expected issuerId and a non-sensitive operational reason")
