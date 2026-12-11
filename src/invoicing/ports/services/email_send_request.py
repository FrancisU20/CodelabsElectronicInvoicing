from collections.abc import Callable
from dataclasses import dataclass

from invoicing.ports.objects.object_ref import ObjectRef


@dataclass(frozen=True, slots=True)
class EmailSendRequest:
    delivery_attempt_id: str
    recipient: str
    attachments: tuple[ObjectRef, ...]
    permitted: Callable[[], bool] | None = None
