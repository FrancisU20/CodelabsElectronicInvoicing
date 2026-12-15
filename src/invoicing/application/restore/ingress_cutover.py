from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from invoicing.application.delivery.recipient_cipher import RecipientCipher
from invoicing.application.delivery.suppression_replay import SuppressionReplay
from invoicing.application.delivery.suppression_replay_page import SuppressionReplayPage
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.application.restore.table_restore import TableRestore
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.email_control import EmailControl
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.ingress_mode import IngressMode
from invoicing.ports.services.restore_control import RestoreControl

INGRESS_TIMEOUT = timedelta(seconds=30)
DRAIN_MARGIN = timedelta(seconds=60)
INGRESS_DRAIN = INGRESS_TIMEOUT + DRAIN_MARGIN


@dataclass(frozen=True)
class IngressCutover:
    recovery: TableRestore
    cipher: RecipientCipher
    verify_destination: Callable[[str], bool]

    @property
    def target(self) -> EmailControl:
        return EmailControl(
            EmailControlMode.PAUSED_RESTORE,
            False,
            False,
            self.recovery.run.generation + 1,
            IngressMode.S3_THEN_TABLE,
        )

    def seal(self, controls: RestoreControl, *, resumed: bool) -> None:
        self._require_destination()
        current = controls.read_current_email_control()
        if resumed and current == self.target:
            return
        if (
            current.mode != EmailControlMode.PAUSED_RESTORE
            or current.ingress_generation != self.recovery.run.generation
            or current.ingress_mode != IngressMode.S3_ONLY
        ):
            raise ValueError("Expected paused ingress in the frozen generation")
        controls.transition_email_control(current, self.target)
        self.require_sealed(controls)

    def require_sealed(self, controls: RestoreControl) -> None:
        self._require_destination()
        if controls.read_current_email_control() != self.target:
            raise ValueError("Unexpected ingress generation or unpaused mail")

    def _require_destination(self) -> None:
        if self.verify_destination(self.recovery.destination) is not True:
            raise ValueError("Ingress destination unverified")

    def replay(self, objects: ObjectStore) -> SuppressionReplayPage:
        store = self.recovery.tables.state(self.recovery.destination)
        replay = SuppressionReplay(
            self.recovery.run.environment, objects, SuppressionStore(store, self.cipher)
        )
        return replay.scan(range(self.recovery.run.generation + 1))
