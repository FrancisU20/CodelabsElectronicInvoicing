from collections.abc import Mapping
from hashlib import sha256
from json import loads
from re import fullmatch

from invoicing.adapters.recovery.pilot_permissions import PilotPermissions
from invoicing.adapters.recovery.pilot_route import pilot_destination
from invoicing.application.outbox.outbox_intent import INTENT_PREFIX
from invoicing.application.restore.pilot_binding import PilotBinding
from invoicing.application.restore.pilot_destination import PilotDestination
from invoicing.application.restore.rehearsal_binding import REHEARSAL_PREFIX, RehearsalBinding
from invoicing.application.restore.switch_package import (
    APPROVED_ISSUER,
    APPROVED_SERIES,
    INVOICE_CLIENT,
    INVOICE_SERIES,
    INVOICE_SETTINGS,
    PILOT_ISSUER,
    PILOT_KEYS,
    PILOT_STREAM,
    PUBLISHER,
    SwitchPackage,
    pilot_worker_binding,
)
from invoicing.domain.hashing.canonical_json import JsonValue, json_object
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.state.bulk_recovery_groups import BULK_RECOVERY_GROUPS, BulkRecoveryGroups

FUNCTION = "AWS::Lambda::Function"
MAPPING = "AWS::Lambda::EventSourceMapping"
STATELESS = frozenset({"ride-generator", "client-codelabs"})
OPERATIONS = frozenset({"alarm-notifier"})
TABLE = "STATE_TABLE"
STREAM_START = "TRIM_HORIZON"
PARTIAL_FAILURES = "ReportBatchItemFailures"


def pending_intent_pattern() -> dict[str, JsonValue]:
    return {
        "dynamodb": {
            "Keys": {"SK": {"S": [{"prefix": INTENT_PREFIX}]}},
            "NewImage": {"state": {"S": [IntentStatus.PENDING]}},
        }
    }


def pilot_stream_matches(mapping: Mapping[str, object]) -> bool:
    if (
        mapping.get("StartingPosition") != STREAM_START
        or mapping.get("FunctionResponseTypes") != [PARTIAL_FAILURES]
        or mapping.get("FilterCriteriaError")
    ):
        return False
    match mapping.get("FilterCriteria"):
        case {"Filters": list(filters)}:
            try:
                patterns = [_filter_pattern(rule) for rule in filters]
            except ValueError:
                return False
            return pending_intent_pattern() in patterns
        case _:
            return False


def _filter_pattern(rule: object) -> dict[str, JsonValue]:
    match rule:
        case {"Pattern": str(pattern)}:
            return _mapping(loads(pattern, object_pairs_hook=json_object))
        case _:
            raise ValueError("Unreadable stream filter")


def read_package(
    template: bytes, prefix: str, *, binding: RehearsalBinding | None = None
) -> SwitchPackage:
    resources = _mapping(_mapping(loads(template, object_pairs_hook=json_object))["Resources"])
    definitions = _resources(resources, FUNCTION)
    functions = {
        logical: _function(properties, prefix, binding)
        for logical, properties in definitions.items()
    }
    stateful = frozenset(name for name, bound in functions.values() if bound)
    unbound = frozenset(name for name, bound in functions.values() if not bound)
    if (
        not prefix
        or not unbound.issubset(STATELESS | OPERATIONS)
        or (STATELESS | OPERATIONS).intersection(stateful)
        or len(stateful | unbound) != len(functions)
    ):
        raise ValueError("Invalid package functions")
    if binding and (
        prefix != REHEARSAL_PREFIX or stateful != binding.workers or unbound != STATELESS
    ):
        raise ValueError("Unexpected rehearsal inventory")
    publisher, mapping = _publisher_mapping(_resources(resources, MAPPING), functions, binding)
    stream = mapping["EventSourceArn"]
    issuer, pilot, destination = _pilot_binding(definitions, publisher, stream)
    if isinstance(stream, str) and not destination and not binding:
        raise ValueError("Unrecognized event source")
    if prefix == REHEARSAL_PREFIX and binding is None:
        raise ValueError("Missing rehearsal binding")
    writing = False
    if issuer:
        workers = {name: definitions[key] for key, (name, bound) in functions.items() if bound}
        writing = _verify_pilot_access(resources, workers, mapping, destination)
    return SwitchPackage(
        sha256(template).hexdigest(),
        stateful,
        unbound,
        binding,
        issuer,
        pilot,
        destination,
        writing,
    )


def _verify_pilot_access(
    resources: dict[str, JsonValue],
    workers: dict[str, dict[str, JsonValue]],
    mapping: dict[str, JsonValue],
    destination: PilotDestination | None,
) -> bool:
    if _resources(resources, "AWS::IAM::ManagedPolicy") or _resources(
        resources, "AWS::IAM::RolePolicy"
    ):
        raise ValueError("Unexpected pilot policy attachment")
    if mapping.get("Enabled") is not True or not pilot_stream_matches(mapping):
        raise ValueError("Invalid pilot stream mapping")
    settings = _mapping(_mapping(workers["api"]["Environment"])["Variables"])
    writing = INVOICE_CLIENT in settings
    if writing:
        connectors = [
            logical
            for logical in _resources(resources, "AWS::Cognito::UserPoolClient")
            if fullmatch(r"MachineIdentityProductionConnector[A-F0-9]{8}", logical)
        ]
        if len(connectors) != 1 or settings[INVOICE_CLIENT] != {"Ref": connectors[0]}:
            raise ValueError("Invalid pilot connector")
    PilotPermissions(mapping["EventSourceArn"], destination, writing).verify(
        workers,
        _resources(resources, "AWS::IAM::Policy"),
        _resources(resources, "AWS::IAM::Role"),
    )
    return writing


def _publisher_mapping(
    mappings: dict[str, dict[str, JsonValue]],
    functions: dict[str, tuple[str, bool]],
    binding: RehearsalBinding | None,
) -> tuple[str, dict[str, JsonValue]]:
    if binding and len(mappings) != 1:
        raise ValueError("Unexpected rehearsal mappings")
    streams = [entry for entry in mappings.values() if _stream(entry, binding)]
    if len(streams) != 1:
        raise ValueError("Unexpected package stream mapping")
    reference = _mapping(streams[0].get("FunctionName"))
    publisher = reference.get("Ref")
    if (
        len(reference) != 1
        or not isinstance(publisher, str)
        or functions.get(publisher) != (PUBLISHER, True)
    ):
        raise ValueError("Unexpected package stream mapping")
    return publisher, streams[0]


def _pilot_binding(
    definitions: dict[str, dict[str, JsonValue]], publisher_name: str, stream: JsonValue
) -> tuple[str | None, PilotBinding | None, PilotDestination | None]:
    environments = {
        logical: _mapping(_mapping(properties.get("Environment", {})).get("Variables", {}))
        for logical, properties in definitions.items()
    }
    if not any(PILOT_KEYS.intersection(settings) for settings in environments.values()):
        return None, None, None
    if any(
        INVOICE_SETTINGS.intersection(settings)
        and (
            definitions[logical].get("FunctionName") != "invoicing-production-api"
            or not settings.get(TABLE)
            or settings.get(PILOT_ISSUER) != APPROVED_ISSUER
            or settings.get(INVOICE_SERIES) != APPROVED_SERIES
            or INVOICE_CLIENT not in settings
        )
        for logical, settings in environments.items()
    ):
        raise ValueError("Invalid pilot invoice settings")
    workers = tuple(settings for settings in environments.values() if settings.get(TABLE))
    publisher = environments[publisher_name]
    issuer = publisher.get(PILOT_ISSUER)
    pilot = pilot_worker_binding(publisher)
    if (
        pilot is None
        or not isinstance(issuer, str)
        or publisher.get(PILOT_STREAM) != stream
        or any(
            settings.get(PILOT_ISSUER) != issuer
            or pilot_worker_binding(settings) != pilot
            or not BulkRecoveryGroups.matches_pilot(issuer, settings.get(BULK_RECOVERY_GROUPS))
            for settings in workers
        )
    ):
        raise ValueError("Invalid pilot recovery package")
    return issuer, pilot, pilot_destination(stream, pilot, workers)


def _resources(resources: dict[str, JsonValue], kind: str) -> dict[str, dict[str, JsonValue]]:
    return {
        logical: _mapping(resource["Properties"])
        for logical, entry in resources.items()
        if (resource := _mapping(entry))["Type"] == kind
    }


def _function(
    properties: dict[str, JsonValue], prefix: str, binding: RehearsalBinding | None
) -> tuple[str, bool]:
    name = properties["FunctionName"]
    if not isinstance(name, str) or not name.startswith(prefix) or name == prefix:
        raise ValueError("Unexpected package function name")
    environment = _mapping(properties.get("Environment", {}))
    variables = _mapping(environment.get("Variables", {}))
    component = name.removeprefix(prefix)
    if binding:
        reserved = properties.get("ReservedConcurrentExecutions")
        if type(reserved) is not int or reserved != 0:
            raise ValueError("Expected a stopped rehearsal worker")
        binding.require_worker(component, variables)
    return component, bool(variables.get(TABLE))


def _stream(mapping: dict[str, JsonValue], binding: RehearsalBinding | None) -> bool:
    reference = mapping["EventSourceArn"]
    if binding:
        if (
            reference != binding.stream
            or mapping.get("StartingPosition") != STREAM_START
            or mapping.get("Enabled") is not True
            or mapping.get("FunctionResponseTypes") != [PARTIAL_FAILURES]
        ):
            raise ValueError("Unexpected rehearsal stream mapping")
        return True
    match reference:
        case str():
            return True
        case {"Fn::ImportValue": str(export)} if "StreamArn" in export:
            return True
        case {"Fn::GetAtt": [str(), "Arn"]}:
            return False
    raise ValueError("Unrecognized event source")


def _mapping(value: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise ValueError("Invalid package resource")
    return value
