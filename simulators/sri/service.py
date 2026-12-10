from collections.abc import Mapping
from re import fullmatch

from simulators.identifiers import new_id
from simulators.inputs import number, text
from simulators.simulator_record import SimulatorRecord
from simulators.simulator_store import SimulatorStore
from simulators.sri.access_key import TEST_ENVIRONMENT, AccessKey
from simulators.sri.reply import Reply
from simulators.sri.scenario import Scenario

RECEPTION = "validarComprobante"
AUTHORIZATION = "autorizacionComprobante"
LOSS_DELAY_MS = 21_000
MAX_SCENARIO_DELAY_MS = 25_000
PROCESSING_CODE = "70"


def control(store: SimulatorStore, request: Mapping[str, object]) -> dict[str, object]:
    operation = text(request, "operation")
    key = AccessKey(text(request, "accessKey"))
    if key.environment != TEST_ENVIRONMENT:
        raise ValueError("Only synthetic test access keys are supported")
    if operation == "calls":
        calls = [
            entry.attributes
            for entry in store.records(key.partition, "CALL#")
            if entry.attributes.get("accessKey") == key.value
        ]
        return {"count": len(calls), "calls": calls}
    if operation == "register_scenario":
        scenario = Scenario(text(request, "scenario"))
        code = text(request, "code") if scenario is Scenario.RETURNED else ""
        if code and not fullmatch(r"[0-9]{1,3}", code):
            raise ValueError("Invalid return code")
        if code == PROCESSING_CODE:
            raise ValueError("Register PROCESSING for return code 70")
        delay = number(request, "delayMs", 0, MAX_SCENARIO_DELAY_MS)
        authorization_delay = number(request, "authorizationDelayMs", 0, MAX_SCENARIO_DELAY_MS)
        attributes = {
            "scenario": scenario.value,
            "code": code,
            "delayMs": str(delay),
            "authorizationDelayMs": str(authorization_delay),
        }
        store.write(SimulatorRecord(key.partition, key.scenario_key, attributes))
        return {"registered": True}
    raise ValueError("Unknown control operation")


def dispatch(store: SimulatorStore, operation: str, key: AccessKey, environment: str) -> Reply:
    if environment != TEST_ENVIRONMENT or key.environment != TEST_ENVIRONMENT:
        _record_call(store, operation, key, "ENVIRONMENT_REJECTED")
        return Reply("ENVIRONMENT_REJECTED")
    if operation == AUTHORIZATION:
        receipt = store.read(key.partition, key.receipt_key)
        configured = store.read(key.partition, key.scenario_key)
        delay = int(configured.attributes.get("authorizationDelayMs", "0")) if configured else 0
        reply = Reply("AUTORIZADO" if receipt else "NO_MATCHES", delay_ms=delay)
    else:
        reply = _receive(store, key)
    _record_call(store, operation, key, reply.status)
    return reply


def _receive(store: SimulatorStore, key: AccessKey) -> Reply:
    configured = store.read(key.partition, key.scenario_key)
    attributes = configured.attributes if configured else {}
    scenario = Scenario(attributes.get("scenario", Scenario.NORMAL.value))
    delay = int(attributes.get("delayMs", "0"))
    if store.read(key.partition, key.receipt_key) is not None:
        return Reply("DEVUELTA", "43", delay)
    if scenario is Scenario.TIMEOUT_BEFORE_RECEIPT:
        return Reply(scenario.value, delay_ms=max(delay, LOSS_DELAY_MS))
    if scenario is Scenario.RETURNED:
        return Reply("DEVUELTA", attributes["code"], delay)
    accepted = store.write(SimulatorRecord(key.partition, key.receipt_key, {}), unique=True)
    if not accepted:
        return Reply("DEVUELTA", "43", delay)
    if scenario is Scenario.PROCESSING:
        return Reply("DEVUELTA", PROCESSING_CODE, delay)
    if scenario is Scenario.RESPONSE_LOST_AFTER_RECEIPT:
        return Reply(scenario.value, delay_ms=max(delay, LOSS_DELAY_MS))
    return Reply("RECIBIDA", delay_ms=delay)


def _record_call(store: SimulatorStore, operation: str, key: AccessKey, outcome: str) -> None:
    record = {"operation": operation, "accessKey": key.value, "outcome": outcome}
    store.write(SimulatorRecord(key.partition, f"CALL#{new_id()}", record), unique=True)
