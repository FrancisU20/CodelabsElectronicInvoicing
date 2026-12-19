from hashlib import sha256
from json import loads

from invoicing.application.restore.rehearsal_binding import REHEARSAL_PREFIX, RehearsalBinding
from invoicing.application.restore.switch_package import PUBLISHER, SwitchPackage
from invoicing.domain.hashing.canonical_json import JsonValue, json_object

FUNCTION = "AWS::Lambda::Function"
MAPPING = "AWS::Lambda::EventSourceMapping"
STATELESS = frozenset({"ride-generator", "client-codelabs"})
TABLE = "STATE_TABLE"
STREAM_START = "TRIM_HORIZON"
PARTIAL_FAILURES = "ReportBatchItemFailures"


def read_package(
    template: bytes, prefix: str, *, binding: RehearsalBinding | None = None
) -> SwitchPackage:
    resources = _mapping(_mapping(loads(template, object_pairs_hook=json_object))["Resources"])
    functions = {
        logical: _function(properties, prefix, binding)
        for logical, properties in _resources(resources, FUNCTION).items()
    }
    stateful = frozenset(name for name, bound in functions.values() if bound)
    unbound = frozenset(name for name, bound in functions.values() if not bound)
    if (
        not prefix
        or not unbound.issubset(STATELESS)
        or STATELESS.intersection(stateful)
        or len(stateful | unbound) != len(functions)
    ):
        raise ValueError("Invalid package functions")
    mappings = _resources(resources, MAPPING)
    if binding:
        if prefix != REHEARSAL_PREFIX or stateful != binding.workers or unbound != STATELESS:
            raise ValueError("Unexpected rehearsal inventory")
        if len(mappings) != 1:
            raise ValueError("Unexpected rehearsal mappings")
    publishers = [
        mapping.get("FunctionName") for mapping in mappings.values() if _stream(mapping, binding)
    ]
    if len(publishers) != 1 or not any(
        name == PUBLISHER and publishers[0] == {"Ref": logical}
        for logical, (name, _) in functions.items()
    ):
        raise ValueError("Unexpected package stream mapping")
    if prefix == REHEARSAL_PREFIX and binding is None:
        raise ValueError("Missing rehearsal binding")
    return SwitchPackage(sha256(template).hexdigest(), stateful, unbound, binding)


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
        case {"Fn::ImportValue": str(export)} if "StreamArn" in export:
            return True
        case {"Fn::GetAtt": [str(), "Arn"]}:
            return False
    raise ValueError("Unrecognized event source")


def _mapping(value: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise ValueError("Invalid package resource")
    return value
