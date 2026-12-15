from dataclasses import dataclass
from datetime import datetime

from invoicing.ports.objects.object_ref import ObjectRef


@dataclass(frozen=True)
class ObjectVersion:
    reference: ObjectRef
    created: datetime
