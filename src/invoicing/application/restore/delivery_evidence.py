from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from itertools import chain
from json import loads

from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.unknown_delivery_attempt import UnknownDeliveryAttempt
from invoicing.application.restore.object_pages import object_pages
from invoicing.application.restore.restore_run import RestoreRun
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

PAGE_SIZE = 500


@dataclass(frozen=True)
class DeliveryEvidence:
    objects: ObjectStore
    attempts: DeliveryAttemptIndex

    def reconcile(self, environment: FiscalEnvironment, *, suppressions: bool = False) -> int:
        def replay(reference: ObjectRef) -> bool:
            record = self.record(reference)
            if record.get("environment") != environment:
                return False
            if not reference.key.endswith(f"/{record.get('eventId')}.json"):
                raise ValueError("Invalid email event path")
            try:
                self.attempts.replay(environment, record)
            except UnknownDeliveryAttempt:
                if not reference.key.startswith("suppressions/"):
                    raise
                return False
            return True

        prefixes = ("email-events/", "suppressions/") if suppressions else ("email-events/",)
        return sum(map(replay, chain.from_iterable(map(self.references, prefixes))))

    def references(self, prefix: str) -> Iterator[ObjectRef]:
        return (
            reference
            for page in object_pages(self.objects, prefix, PAGE_SIZE)
            for reference in page.objects
        )

    def record(self, reference: ObjectRef) -> dict[str, JsonValue]:
        stored = self.objects.get(reference.key, version_id=reference.version_id)
        if stored is None:
            raise ValueError("Missing immutable delivery evidence")
        record: JsonValue = loads(stored.content)
        if not isinstance(record, dict):
            raise ValueError("Invalid delivery evidence")
        return record

    def pending(self, run: RestoreRun) -> set[EmailProvider]:
        return {
            provider
            for reference in self.references(f"deliveries/{run.environment}/")
            if reference.key.endswith(".attempt.json")
            and (provider := self._pending(run, reference)) is not None
        }

    def _pending(self, run: RestoreRun, reference: ObjectRef) -> EmailProvider | None:
        match self.record(reference):
            case {"at": str(stamp), "deliveryAttemptId": str(attempt), "provider": str(channel)}:
                provider = EmailProvider(channel)
            case _:
                raise ValueError("Invalid delivery attempt")
        if not reference.key.endswith(f"/{attempt}.attempt.json"):
            raise ValueError("Mismatched delivery attempt")
        if datetime.fromisoformat(stamp) < run.point or provider == EmailProvider.SIMULATOR:
            return None
        blocked = reference.key.removesuffix(".attempt.json") + ".blocked.json"
        stop = self.objects.get(blocked)
        if stop is not None:
            match loads(stop.content):
                case {"deliveryAttemptId": str(bound)} if bound == attempt:
                    return None
            raise ValueError("Invalid blocked delivery evidence")
        if self.attempts.pending(run.environment, attempt, provider):
            return provider
        return None
