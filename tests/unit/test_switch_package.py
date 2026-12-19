from json import dumps
from unittest.mock import Mock

import pytest

from invoicing.adapters.recovery.stage2_package import FUNCTION, MAPPING, TABLE, read_package
from invoicing.adapters.recovery.stage2_topology import Stage2Topology

pytestmark = pytest.mark.arch("§7.4 §17 P-12")
PREFIX = "synthetic-"
PUBLISHER = "outbox-publisher"
WORKERS = ("admission-sweeper", "api", PUBLISHER)
NAMES = (*WORKERS, "ride-generator")
FUNCTIONS = tuple(PREFIX + name for name in NAMES)
DESTINATION = "restored"
STREAM = "destination-stream"


def _template(consumer: str = PUBLISHER) -> bytes:
    functions = {
        name: {
            "Type": FUNCTION,
            "Properties": {
                "FunctionName": PREFIX + name,
                "Environment": {"Variables": {TABLE: DESTINATION} if name in WORKERS else {}},
            },
        }
        for name in NAMES
    }
    mapping = {
        "Type": MAPPING,
        "Properties": {
            "FunctionName": {"Ref": consumer},
            "EventSourceArn": {"Fn::ImportValue": "SourceStreamArn"},
        },
    }
    return dumps({"Resources": {**functions, "mapping": mapping}}).encode()


def _functions(names: tuple[str, ...], stream: str) -> Mock:
    client = Mock()
    functions = Mock()
    functions.paginate.return_value = [
        {"Functions": [{"FunctionName": name} for name in names[:-1]]},
        {"Functions": [{"FunctionName": names[-1]}]},
    ]
    mappings = Mock()
    mappings.paginate.return_value = [
        {"EventSourceMappings": []},
        {
            "EventSourceMappings": [
                {"EventSourceArn": stream, "FunctionArn": PREFIX + PUBLISHER, "State": "Enabled"}
            ]
        },
    ]
    client.get_paginator.side_effect = {
        "list_functions": functions,
        "list_event_source_mappings": mappings,
    }.__getitem__
    client.get_function_configuration.side_effect = [
        {
            "FunctionName": name,
            "FunctionArn": name,
            "State": "Active",
            "LastUpdateStatus": "Successful",
            "Environment": {
                "Variables": {} if name == PREFIX + "ride-generator" else {TABLE: DESTINATION}
            },
        }
        for name in names
    ]
    return client


def test_package_and_live_topology_require_the_declared_consumer() -> None:
    with pytest.raises(ValueError, match="mapping"):
        read_package(_template("api"), PREFIX)
    package = read_package(_template(), PREFIX)
    assert package.workers == frozenset(WORKERS)
    topology = Stage2Topology(_functions(FUNCTIONS, STREAM), lambda: FUNCTIONS, PREFIX)
    topology.verify(package, DESTINATION, STREAM)


@pytest.mark.parametrize(
    ("names", "stream", "failure"),
    [
        (FUNCTIONS[:-1], STREAM, "Missing Lambda"),
        ((*FUNCTIONS, "outside"), STREAM, "table consumer"),
        (FUNCTIONS, "previous", "stream mapping"),
    ],
)
def test_topology_rejects_drift_across_pages(
    names: tuple[str, ...], stream: str, failure: str
) -> None:
    package = read_package(_template(), PREFIX)
    topology = Stage2Topology(_functions(names, stream), lambda: FUNCTIONS, PREFIX)
    with pytest.raises(ValueError, match=failure):
        topology.verify(package, DESTINATION, STREAM)


def test_topology_propagates_denied_configuration_read() -> None:
    client = _functions(FUNCTIONS, STREAM)
    client.get_function_configuration.side_effect = PermissionError
    package = read_package(_template(), PREFIX)
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    with pytest.raises(PermissionError):
        topology.verify(package, DESTINATION, STREAM)


@pytest.mark.parametrize(
    ("field", "value"), [("State", "Pending"), ("LastUpdateStatus", "InProgress")]
)
def test_topology_requires_stable_function_revisions(field: str, value: str) -> None:
    client = _functions(FUNCTIONS, STREAM)
    first, *rest = client.get_function_configuration.side_effect
    client.get_function_configuration.side_effect = [{**first, field: value}, *rest]
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    with pytest.raises(ValueError, match="Unstable"):
        topology.verify(read_package(_template(), PREFIX), DESTINATION, STREAM)


def test_topology_detects_old_stream_using_qualified_publisher() -> None:
    client = _functions(FUNCTIONS, STREAM)
    pages = client.get_paginator("list_event_source_mappings").paginate.return_value
    pages[0]["EventSourceMappings"].append(
        {"EventSourceArn": "old", "FunctionArn": PREFIX + PUBLISHER + ":prior", "State": "Enabled"}
    )
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    with pytest.raises(ValueError, match="stream mapping"):
        topology.verify(read_package(_template(), PREFIX), DESTINATION, STREAM)
