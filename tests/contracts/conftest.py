from collections.abc import Callable
from datetime import datetime, timedelta

import pytest

from invoicing.ports.messaging.intent_message import IntentMessage
from invoicing.ports.messaging.queue import Queue
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.control_params import ControlParams
from invoicing.ports.services.email_control import EmailControl
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_sender import EmailSender
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.signing_request import SigningRequest
from invoicing.ports.services.sri_authorization import SriAuthorization
from invoicing.ports.services.sri_client import SriClient
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.services.xml_signer import XmlSigner
from invoicing.ports.state.state_store import StateStore
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_control_params import MemoryControlParams
from tests.fakes.memory_email_sender import MemoryEmailSender
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_queue import MemoryQueue
from tests.fakes.memory_sri_client import MemorySriClient
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.memory_xml_signer import MemoryXmlSigner

type SriFactory = Callable[
    [
        FiscalEnvironment,
        tuple[tuple[bytes, SriReception], ...],
        tuple[tuple[str, SriAuthorization], ...],
    ],
    SriClient,
]
type EmailFactory = Callable[[tuple[tuple[EmailSendRequest, EmailSendResult], ...]], EmailSender]
type SignerFactory = Callable[[tuple[tuple[SigningRequest, bytes], ...]], XmlSigner]
type ClockFactory = Callable[[datetime], tuple[Clock, Callable[[timedelta], None]]]
type FaultInjectorFactory = Callable[[frozenset[FaultPoint]], FaultInjector]


@pytest.fixture
def object_store() -> ObjectStore:
    return MemoryObjectStore()


@pytest.fixture
def state_store() -> StateStore:
    return MemoryStateStore()


@pytest.fixture
def object_store_conflicts() -> tuple[ObjectStore, Callable[[int], None]]:
    store = MemoryObjectStore()
    return store, store.arm_write_conflicts


@pytest.fixture
def state_store_conflicts() -> tuple[StateStore, Callable[[int], None]]:
    store = MemoryStateStore()
    return store, store.arm_write_conflicts


@pytest.fixture
def queue_harness() -> tuple[Queue, Callable[[], tuple[IntentMessage, ...]]]:
    queue = MemoryQueue()
    return queue, queue.messages


@pytest.fixture
def control_harness() -> tuple[ControlParams, Callable[[EmailControl | None], None]]:
    control = MemoryControlParams()
    return control, control.replace_email_control


@pytest.fixture
def sri_factory() -> SriFactory:
    return MemorySriClient


@pytest.fixture
def email_factory() -> EmailFactory:
    return MemoryEmailSender


@pytest.fixture
def signer_factory() -> SignerFactory:
    return MemoryXmlSigner


@pytest.fixture
def clock_factory() -> ClockFactory:
    def make_clock(instant: datetime) -> tuple[Clock, Callable[[timedelta], None]]:
        clock = MemoryClock(instant)
        return clock, clock.advance

    return make_clock


@pytest.fixture
def fault_injector_factory() -> FaultInjectorFactory:
    return MemoryFaultInjector
