from datetime import datetime
from json import loads

from invoicing.application.delivery.suppression_replay_page import SuppressionReplayPage
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


class SuppressionReplay:
    def __init__(
        self, environment: FiscalEnvironment, objects: ObjectStore, suppressions: SuppressionStore
    ) -> None:
        self._environment = environment
        self._objects = objects
        self._suppressions = suppressions

    def page(
        self, generation: int, *, limit: int, cursor: str | None = None
    ) -> SuppressionReplayPage:
        if generation < 0:
            raise ValueError("Invalid ingress generation")
        page = self._objects.list_prefix(
            f"suppressions/gen-{generation}/", limit=limit, cursor=cursor
        )
        applied = sum(map(self.apply, page.objects))
        return SuppressionReplayPage(len(page.objects), applied, page.next_cursor)

    def apply(self, reference: ObjectRef) -> bool:
        stored = self._objects.get(reference.key, version_id=reference.version_id)
        if stored is None:
            return False
        record: object = loads(stored.content)
        match record:
            case {
                "environment": environment,
                "recipientHmac": str(recipient),
                "eventId": str(event),
                "at": str(stamp),
            } if environment == self._environment and reference.key.endswith(f"/{event}.json"):
                self._suppressions.put_barrier(
                    recipient,
                    event,
                    reference.key,
                    datetime.fromisoformat(stamp),
                    environment=self._environment,
                )
                self._suppressions.apply(recipient, event)
                return self._suppressions.applied(recipient, event)
            case _:
                raise ValueError("Suppression evidence does not match its environment")
