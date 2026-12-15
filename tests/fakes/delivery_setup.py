from __future__ import annotations

from datetime import timedelta
from gzip import compress
from hashlib import sha256
from typing import TYPE_CHECKING
from unittest.mock import Mock

from invoicing.application.delivery.delivery_source import DeliverySource
from invoicing.application.delivery.delivery_worker import DeliveryWorker
from invoicing.application.delivery.ride_archive import RideArchive
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_delivery_safety import RECIPIENT
from tests.fakes.memory_queue import MemoryQueue

if TYPE_CHECKING:
    from tests.acceptance.test_delivery_guards import GuardRig


def worker(rig: GuardRig, source: DeliverySource) -> DeliveryWorker:
    outbox = OutboxPublisher(
        rig.state,
        MemoryQueue(),
        rig.clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=rig.observer,
    )
    return DeliveryWorker(outbox, source, rig.journal, rig.processor(), rig.clock)


def source(rig: GuardRig, *, recipient: str | None = RECIPIENT) -> DeliverySource:
    admission, renderer = Mock(), Mock()
    admission.payload.return_value = {"deliveryEmail": recipient}
    renderer.render.return_value = b"fixture-pdf"
    return DeliverySource(rig.state, rig.objects, admission, RideArchive(rig.objects, renderer))


def fiscal_artifacts(rig: GuardRig, *, digest: str | None = None) -> ObjectRef:
    from tests.acceptance.test_delivery_guards import HEADER

    signed = rig.objects.put_if_absent("signed/fixture.xml.gz", compress(b"fixture-signed"))
    authorized = rig.objects.put_if_absent(
        "authorized/fixture.xml.gz", compress(b"fixture-authorized")
    )
    rig.fiscal_header(
        fiscalStatus=FiscalStatus.AUTHORIZED,
        authorizedKey=authorized.key,
        authorizedVersionId=authorized.version_id,
        authorizationNumber="fixture",
        authorizedSha256=digest or sha256(b"fixture-authorized").hexdigest(),
    )
    rig.state.transact(
        (
            StatePut(
                StateItem(
                    StateKey(HEADER.partition_key, "REV#1"),
                    {
                        "signedKey": signed.key,
                        "signedVersionId": signed.version_id,
                        "signedSha256": sha256(b"fixture-signed").hexdigest(),
                    },
                )
            ),
        )
    )
    return authorized
