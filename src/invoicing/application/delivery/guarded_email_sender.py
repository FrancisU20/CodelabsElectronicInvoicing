from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import timedelta

from invoicing.application.delivery.brevo_credit_ledger import (
    BREVO_CREDITS,
    RESERVATION_PARTITION,
    RESERVATION_TTL,
    ledger_version,
    reservation_prefix,
    version_condition,
)
from invoicing.application.delivery.defer_reason import DeferReason
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.email_reputation_keys import suspension_key
from invoicing.application.delivery.simulated_recipient import simulated_recipient
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.application.document_effects import ABSENT
from invoicing.application.due_index import epoch_ms
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.control_params import ControlParams
from invoicing.ports.services.control_unavailable import ControlUnavailable
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.services.email_sender import EmailSender
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.state.state_value import StateValue
from invoicing.ports.write_conflict import WriteConflict

CIRCUIT_DELAY = timedelta(seconds=30)
BEFORE_FINAL_EMAIL_GUARD = FaultPoint("email.before_final_guard")


class GuardedEmailSender:
    def __init__(
        self,
        store: StateStore,
        control: ControlParams,
        suppressions: SuppressionStore,
        factories: Mapping[EmailProvider, Callable[[], EmailSender]],
        *,
        dev: bool,
        allowlist: Mapping[str, frozenset[str]],
        environment: FiscalEnvironment,
        clock: Clock,
        pilot_issuer: str | None = None,
        faults: FaultInjector | None = None,
    ) -> None:
        self._store = store
        self._control = control
        self._suppressions = suppressions
        self._factories = factories
        self._dev = dev
        self._allowlist = allowlist
        self._environment = environment
        self._clock = clock
        self._pilot_issuer = pilot_issuer
        self._faults = faults

    def select(self, issuer: str, recipient: str) -> EmailProvider | DeliveryStatus | DeferReason:
        if self._pilot_issuer is not None and issuer != self._pilot_issuer:
            return DeferReason.ISSUER_SUSPENDED
        if self._suppressions.blocked(issuer, recipient):
            return DeliveryStatus.SUPPRESSED
        allowed = recipient in self._allowlist.get(issuer, ())
        if self._environment == FiscalEnvironment.CERTIFICATION and not self._dev and not allowed:
            return DeliveryStatus.PHYSICAL_DELIVERY
        if self._store.get_strong(suspension_key(issuer)) is not None:
            return DeferReason.ISSUER_SUSPENDED
        try:
            control = self._control.read_email_control()
        except ControlUnavailable:
            return DeliveryStatus.DEFERRED_QUOTA
        if control.mode == EmailControlMode.PAUSED_RESTORE:
            return DeliveryStatus.DEFERRED_QUOTA
        if self._dev and not allowed:
            return EmailProvider.SIMULATOR
        if (
            control.mode != EmailControlMode.FORCE_BREVO
            and control.ses_enabled
            and EmailProvider.SES in self._factories
            and not self._circuit_open(EmailProvider.SES)
        ):
            return EmailProvider.SES
        return self._fallback(control.brevo_enabled)

    def _fallback(self, enabled: bool) -> EmailProvider | DeliveryStatus:
        if self._dev or EmailProvider.BREVO not in self._factories:
            return DeliveryStatus.DEFERRED_QUOTA
        balance = self._store.get_strong(BREVO_CREDITS)
        credits = balance.attributes.get("remaining") if balance is not None else 0
        if (
            enabled
            and type(credits) is int
            and credits > 0
            and not self._circuit_open(EmailProvider.BREVO)
        ):
            return EmailProvider.BREVO
        return DeliveryStatus.DEFERRED_QUOTA

    def submit(
        self,
        issuer: str,
        provider: EmailProvider,
        request: EmailSendRequest,
        *,
        before_send: Callable[[], bool] | None = None,
    ) -> EmailSendResult | DeliveryStatus | DeferReason | None:
        selected = self.select(issuer, request.recipient)
        if isinstance(selected, (DeliveryStatus, DeferReason)):
            return selected
        if selected != provider:
            return DeliveryStatus.DEFERRED_QUOTA
        if provider == EmailProvider.BREVO and not self._reserve_credit(
            request.delivery_attempt_id
        ):
            return DeliveryStatus.DEFERRED_QUOTA
        sender = self._factories[provider]()
        if before_send is not None and not before_send():
            return None
        if self._suppressions.blocked(issuer, request.recipient):
            return DeliveryStatus.SUPPRESSED
        result = self._send_if_permitted(issuer, provider, request, sender)
        if isinstance(result, EmailSendResult) and (
            result.status in {EmailSendStatus.UNCERTAIN, EmailSendStatus.THROTTLED}
            and provider != EmailProvider.SIMULATOR
        ):
            self._suspend(provider)
        return result

    def _send_if_permitted(
        self, issuer: str, provider: EmailProvider, request: EmailSendRequest, sender: EmailSender
    ) -> EmailSendResult | DeferReason:
        suspended = False

        def permitted() -> bool:
            nonlocal suspended
            suspended = self._store.get_strong(suspension_key(issuer)) is not None
            return not suspended and not self._suppressions.blocked(issuer, request.recipient)

        routed = replace(
            request,
            recipient=simulated_recipient(request.recipient, request.delivery_attempt_id)
            if provider == EmailProvider.SIMULATOR
            else request.recipient,
            permitted=permitted,
        )
        if self._faults is not None:
            self._faults.hit(BEFORE_FINAL_EMAIL_GUARD)
        if self._store.get_strong(suspension_key(issuer)) is not None:
            return DeferReason.ISSUER_SUSPENDED
        result = sender.send(routed)
        return DeferReason.ISSUER_SUSPENDED if suspended else result

    def circuit_deadline(self, provider: EmailProvider) -> int:
        record = self._store.get_strong(StateKey(f"EMAIL_PROVIDER#{provider}", "BREAKER"))
        until = record.attributes.get("openUntil") if record is not None else None
        return until if type(until) is int else epoch_ms(self._clock.now())

    def _circuit_open(self, provider: EmailProvider) -> bool:
        return self.circuit_deadline(provider) > epoch_ms(self._clock.now())

    def _suspend(self, provider: EmailProvider) -> None:
        key = StateKey(f"EMAIL_PROVIDER#{provider}", "BREAKER")
        until = epoch_ms(self._clock.now() + CIRCUIT_DELAY)
        try:
            self._store.transact(
                (
                    StatePatch(
                        key,
                        StateChanges(assign={"openUntil": until}),
                        (
                            StateCondition(absent=frozenset({"openUntil"})),
                            StateCondition(less_than={"openUntil": until}),
                        ),
                    ),
                )
            )
        except PreconditionFailed:
            return

    def _reserve_credit(self, attempt_id: str) -> bool:
        reservation = StateKey(f"CREDIT_RESERVATION#{attempt_id}", "BREVO")
        if self._store.get_strong(reservation) is not None:
            return True
        row = self._store.get_strong(BREVO_CREDITS)
        remaining = row.attributes.get("remaining") if row is not None else None
        if type(remaining) is not int or remaining < 1:
            return False
        version = ledger_version(row)
        now = self._clock.now()
        attributes: dict[str, StateValue] = {
            "reservedAt": epoch_ms(now),
            "expiresAt": int((now + RESERVATION_TTL).timestamp()),
        }
        temporal = StateKey(RESERVATION_PARTITION, f"{reservation_prefix(now)}#{attempt_id}")
        try:
            self._store.transact(
                (
                    StatePatch(
                        BREVO_CREDITS,
                        StateChanges(
                            increment={"remaining": -1}, assign={"version": (version or 0) + 1}
                        ),
                        (version_condition(version, remaining=remaining),),
                    ),
                    StatePut(StateItem(reservation, attributes), (ABSENT,)),
                    StatePut(StateItem(temporal, attributes), (ABSENT,)),
                )
            )
        except (PreconditionFailed, WriteConflict):
            return self._store.get_strong(reservation) is not None
        return True
