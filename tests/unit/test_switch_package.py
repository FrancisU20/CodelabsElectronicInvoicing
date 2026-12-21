from dataclasses import replace
from hashlib import sha256
from json import dumps, loads
from unittest.mock import Mock

import pytest

from invoicing.adapters.recovery.pilot_permissions import CONTROL_CONDITION
from invoicing.adapters.recovery.stage2_package import FUNCTION, MAPPING, TABLE, read_package
from invoicing.adapters.recovery.stage2_topology import Stage2Topology
from invoicing.application.restore.pilot_binding import PILOT_IDENTITY, PILOT_RUN
from invoicing.application.restore.switch_inventory import SwitchInventory
from invoicing.application.restore.switch_package import PILOT_GENERATION
from invoicing.composition.dev_celcer import BULK_RECOVERY_GROUPS
from invoicing.composition.production_pilot import PILOT_ISSUER, PILOT_STREAM
from invoicing.composition.runtime import REHEARSAL_SETTINGS
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.ingress_mode import IngressMode

pytestmark = pytest.mark.arch("§7.4 §17 P-12")
ISSUER = "pilot"
GROUPS = dumps([sha256(ISSUER.encode()).hexdigest(), None, None, None])
PREFIX = "synthetic-"
PUBLISHER = "outbox-publisher"
WORKERS = ("admission-sweeper", "api", PUBLISHER)
NAMES = (*WORKERS, "ride-generator")
FUNCTIONS = tuple(PREFIX + name for name in NAMES)
ACCOUNT = "2" * 12
SOURCE = "invoicing-production"
DESTINATION = SOURCE + "-restore-" + "a" * 32
TABLE_ARN = f"arn:aws:dynamodb:us-east-1:{ACCOUNT}:table/{DESTINATION}"
FUNCTION_PREFIX = f"arn:aws:lambda:us-east-1:{ACCOUNT}:function:"
STREAM = TABLE_ARN + "/stream/2026-12-20T10:00:00.000"
GENERATION = "SYNTHETIC_GENERATION"
LATEST = "$LATEST"
ROUTES = tuple((name, DESTINATION, 8) for name in WORKERS)
INVENTORY = SwitchInventory(
    routes=ROUTES,
    streams=((STREAM, ROUTES[-1]),),
    ingress_generation=4,
    ingress_mode=IngressMode.S3_THEN_TABLE,
    previous_writers=0,
    unpublished_events=0,
    admissions_paused=True,
    sweep_paused=True,
)


PILOT_SETTINGS = {
    PILOT_ISSUER: ISSUER,
    BULK_RECOVERY_GROUPS: GROUPS,
    PILOT_GENERATION: "8",
    PILOT_IDENTITY: "b" * 64,
    PILOT_RUN: "a" * 32,
    "FISCAL_ENVIRONMENT": "PRODUCTION",
    "DEPLOYMENT_ENVIRONMENT": "production",
    "DEPLOYMENT_ACCOUNT": ACCOUNT,
}


def _publisher_mapping() -> dict[str, JsonValue]:
    intent = {"SK": {"S": [{"prefix": "INTENT#"}]}}
    pending = {"state": {"S": ["PENDING"]}}
    pattern = dumps({"dynamodb": {"NewImage": pending, "Keys": intent}})
    return {
        "StartingPosition": "TRIM_HORIZON",
        "FunctionResponseTypes": ["ReportBatchItemFailures"],
        "FilterCriteria": {"Filters": [{"Pattern": pattern}]},
    }


def _pilot_access(name: str) -> dict[str, JsonValue]:
    grant: dict[str, JsonValue] = {
        "Effect": "Allow",
        "Resource": TABLE_ARN,
        "Condition": {"ForAllValues:StringLike": {"dynamodb:LeadingKeys": ["DOC#*"]}},
    }
    rules: list[JsonValue] = [{**grant, "Action": "dynamodb:GetItem"}]
    if name != "api":
        rules.extend(
            [
                {**grant, "Action": "dynamodb:UpdateItem"},
                {
                    "Effect": "Allow",
                    "Action": "dynamodb:ConditionCheckItem",
                    "Resource": TABLE_ARN,
                    "Condition": CONTROL_CONDITION,
                },
            ]
        )
    if name == PUBLISHER:
        rules.extend(
            [
                {"Effect": "Allow", "Action": "dynamodb:ListStreams", "Resource": "*"},
                {
                    "Effect": "Allow",
                    "Action": [
                        "dynamodb:DescribeStream",
                        "dynamodb:GetRecords",
                        "dynamodb:GetShardIterator",
                    ],
                    "Resource": STREAM,
                },
            ]
        )
    return {
        name + "Role": {"Type": "AWS::IAM::Role", "Properties": {"RoleName": PREFIX + name}},
        name + "Policy": {
            "Type": "AWS::IAM::Policy",
            "Properties": {
                "Roles": [{"Ref": name + "Role"}],
                "PolicyDocument": {"Statement": rules},
            },
        },
    }


def _template(consumer: str = PUBLISHER, *, pilot: bool = False) -> bytes:
    settings = PILOT_SETTINGS if pilot else {}
    stream = STREAM if pilot else {"Fn::ImportValue": "SourceStreamArn"}
    functions = {
        name: {
            "Type": FUNCTION,
            "Properties": {
                "FunctionName": PREFIX + name,
                "Role": {"Fn::GetAtt": [name + "Role", "Arn"]},
                "Environment": {
                    "Variables": {
                        TABLE: DESTINATION,
                        **settings,
                        **({PILOT_STREAM: stream} if pilot and name == PUBLISHER else {}),
                    }
                    if name in WORKERS
                    else {}
                },
            },
        }
        for name in NAMES
    }
    mapping = {
        "Type": MAPPING,
        "Properties": {
            **(_publisher_mapping() | {"Enabled": True} if pilot else {}),
            "FunctionName": {"Ref": consumer},
            "EventSourceArn": stream,
        },
    }
    access = {key: value for name in WORKERS if pilot for key, value in _pilot_access(name).items()}
    return dumps({"Resources": {**functions, **access, "mapping": mapping}}).encode()


def _functions(names: tuple[str, ...], stream: str, *, pilot: bool = False) -> Mock:
    client = Mock()
    functions = Mock()
    functions.paginate.return_value = [
        {"Functions": [{"FunctionName": name, "Version": LATEST} for name in names[:-1]]},
        {"Functions": [{"FunctionName": names[-1], "Version": LATEST}]},
    ]
    mappings = Mock()
    mappings.paginate.return_value = [
        {"EventSourceMappings": []},
        {
            "EventSourceMappings": [
                {
                    "EventSourceArn": stream,
                    "FunctionArn": (FUNCTION_PREFIX if pilot else "") + PREFIX + PUBLISHER,
                    "State": "Enabled",
                    **(_publisher_mapping() if pilot else {}),
                }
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
            "FunctionArn": (FUNCTION_PREFIX if pilot else "") + name,
            "Role": f"arn:aws:iam::{ACCOUNT}:role/{name}",
            "Version": LATEST,
            "State": "Active",
            "LastUpdateStatus": "Successful",
            "Environment": {
                "Variables": {}
                if name == PREFIX + "ride-generator"
                else {
                    TABLE: DESTINATION,
                    **(PILOT_SETTINGS if pilot else {GENERATION: "8"}),
                    **({PILOT_STREAM: stream} if pilot and name == PREFIX + PUBLISHER else {}),
                }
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
    topology.verify(package, SOURCE, INVENTORY, GENERATION)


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
        topology.verify(package, SOURCE, INVENTORY, GENERATION)


def test_topology_propagates_denied_configuration_read() -> None:
    client = _functions(FUNCTIONS, STREAM)
    client.get_function_configuration.side_effect = PermissionError
    package = read_package(_template(), PREFIX)
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    with pytest.raises(PermissionError):
        topology.verify(package, SOURCE, INVENTORY, GENERATION)


@pytest.mark.parametrize(
    ("field", "value"), [("State", "Pending"), ("LastUpdateStatus", "InProgress")]
)
def test_topology_requires_stable_function_revisions(field: str, value: str) -> None:
    client = _functions(FUNCTIONS, STREAM)
    first, *rest = client.get_function_configuration.side_effect
    client.get_function_configuration.side_effect = [{**first, field: value}, *rest]
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    with pytest.raises(ValueError, match="Unstable"):
        topology.verify(read_package(_template(), PREFIX), SOURCE, INVENTORY, GENERATION)


@pytest.mark.parametrize("qualifier", [LATEST, "prior", "3"])
def test_pilot_topology_accepts_only_latest_configuration_qualifier(qualifier: str) -> None:
    client = _functions(FUNCTIONS, STREAM, pilot=True)
    workers = list(client.get_function_configuration.side_effect)
    workers[WORKERS.index(PUBLISHER)]["FunctionArn"] += f":{qualifier}"
    client.get_function_configuration.side_effect = workers
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    package = read_package(_template(pilot=True), PREFIX)
    if qualifier == LATEST:
        topology.verify(package, SOURCE, INVENTORY, PILOT_GENERATION)
        return
    with pytest.raises(ValueError, match="pilot recovery route"):
        topology.verify(package, SOURCE, INVENTORY, PILOT_GENERATION)


def test_topology_detects_old_stream_using_qualified_publisher() -> None:
    client = _functions(FUNCTIONS, STREAM)
    pages = client.get_paginator("list_event_source_mappings").paginate.return_value
    pages[0]["EventSourceMappings"].append(
        {"EventSourceArn": "old", "FunctionArn": PREFIX + PUBLISHER + ":prior", "State": "Enabled"}
    )
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    with pytest.raises(ValueError, match="stream mapping"):
        topology.verify(read_package(_template(), PREFIX), SOURCE, INVENTORY, GENERATION)


@pytest.mark.parametrize("generation", [None, "7", "08", "4"])
def test_worker_generation_must_match_independently_of_ingress(generation: str | None) -> None:
    client = _functions(FUNCTIONS, STREAM)
    first, *remaining = client.get_function_configuration.side_effect
    variables = first["Environment"]["Variables"]
    if generation is None:
        del variables[GENERATION]
    else:
        variables[GENERATION] = generation
    client.get_function_configuration.side_effect = [first, *remaining]
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    with pytest.raises(ValueError, match="worker generation"):
        topology.verify(read_package(_template(), PREFIX), SOURCE, INVENTORY, GENERATION)


@pytest.mark.parametrize(
    ("name", "table", "version"),
    [
        (PREFIX + "api", DESTINATION, "1"),
        (PREFIX + "ride-generator", SOURCE, "1"),
        ("external", SOURCE, LATEST),
        ("external", f"synthetic:table/{SOURCE}", LATEST),
        ("external", f"synthetic:table/{DESTINATION}", LATEST),
    ],
)
def test_previous_or_external_writers_block_switch(name: str, table: str, version: str) -> None:
    client = _functions(FUNCTIONS, STREAM)
    pages = client.get_paginator("list_functions").paginate.return_value
    pages.append({"Functions": [{"FunctionName": name, "Version": version}]})
    current = list(client.get_function_configuration.side_effect)
    previous = {
        **current[0],
        "FunctionName": name,
        "FunctionArn": name,
        "Version": version,
        "Environment": {"Variables": {TABLE: table, GENERATION: "8"}},
    }
    client.get_function_configuration.side_effect = [*current, previous]
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    with pytest.raises(ValueError, match="table consumer"):
        topology.verify(read_package(_template(), PREFIX), SOURCE, INVENTORY, GENERATION)


def test_stateless_published_version_requires_qualified_read() -> None:
    client = _functions(FUNCTIONS, STREAM)
    listing = client.get_paginator("list_functions").paginate
    name = PREFIX + "ride-generator"
    listing.return_value.append({"Functions": [{"FunctionName": name, "Version": "2"}]})
    current = list(client.get_function_configuration.side_effect)
    published = {**current[-1], "Version": "2"}
    client.get_function_configuration.side_effect = [*current, published]
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    topology.verify(read_package(_template(), PREFIX), SOURCE, INVENTORY, GENERATION)
    listing.assert_called_once_with(FunctionVersion="ALL")
    client.get_function_configuration.assert_called_with(FunctionName=name, Qualifier="2")


@pytest.mark.parametrize(
    "drift",
    [
        {},
        {PILOT_STREAM: "old-stream"},
        {PILOT_STREAM: None},
        {PILOT_ISSUER: None},
        {BULK_RECOVERY_GROUPS: None},
        *({setting: "8"} for setting in sorted(REHEARSAL_SETTINGS)),
        {PILOT_GENERATION: "7"},
        {PILOT_RUN: "c" * 32},
        {PILOT_IDENTITY: "c" * 64},
        {"FISCAL_ENVIRONMENT": "CERTIFICATION"},
        {"DEPLOYMENT_ENVIRONMENT": "dev-celcer"},
    ],
)
def test_pilot_topology_verifies_the_approved_route(drift: dict[str, str | None]) -> None:
    client = _functions(FUNCTIONS, STREAM, pilot=True)
    workers = list(client.get_function_configuration.side_effect)
    publisher = workers[WORKERS.index(PUBLISHER)]["Environment"]
    current = publisher["Variables"]
    publisher["Variables"] = {
        key: value for key, value in (current | drift).items() if value is not None
    }
    client.get_function_configuration.side_effect = workers
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    package = read_package(_template(pilot=True), PREFIX)
    if not drift:
        topology.verify(package, SOURCE, INVENTORY, PILOT_GENERATION)
        return
    with pytest.raises(ValueError, match="pilot"):
        topology.verify(package, SOURCE, INVENTORY, PILOT_GENERATION)


def test_pilot_package_rejects_a_substitute_generation_key_and_rebound_inventory() -> None:
    package = read_package(_template(pilot=True), PREFIX)
    with pytest.raises(ValueError, match="pilot generation key"):
        package.require_source(SOURCE, GENERATION)
    routes = tuple((name, table, 9) for name, table, _ in ROUTES)
    changed = replace(INVENTORY, routes=routes, streams=((STREAM, routes[-1]),))
    with pytest.raises(ValueError, match="pilot worker generation"):
        package.require_routes(changed)


@pytest.mark.parametrize(
    "drift",
    [
        {"StartingPosition": "LATEST"},
        {"FunctionResponseTypes": []},
        {"FilterCriteria": {"Filters": [{"Pattern": '{"dynamodb":{"Keys":{}}}'}]}},
        {"FilterCriteria": {"Filters": [{"Pattern": "{"}]}},
    ],
)
def test_pilot_package_rejects_an_incomplete_publisher(drift: dict[str, JsonValue]) -> None:
    template = loads(_template(pilot=True))
    template["Resources"]["mapping"]["Properties"].update(drift)
    with pytest.raises(ValueError, match="pilot"):
        read_package(dumps(template).encode(), PREFIX)


def test_pilot_topology_rejects_filter_loss_after_package_approval() -> None:
    package = read_package(_template(pilot=True), PREFIX)
    client = _functions(FUNCTIONS, STREAM, pilot=True)
    pages = client.get_paginator("list_event_source_mappings").paginate.return_value
    del pages[1]["EventSourceMappings"][0]["FilterCriteria"]
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    with pytest.raises(ValueError, match="live stream mapping"):
        topology.verify(package, SOURCE, INVENTORY, PILOT_GENERATION)


def test_pilot_rejects_a_consumer_left_on_the_source_stream() -> None:
    client = _functions(FUNCTIONS, STREAM, pilot=True)
    pages = client.get_paginator("list_event_source_mappings").paginate.return_value
    pages[0]["EventSourceMappings"].append(
        {
            "EventSourceArn": STREAM.replace(DESTINATION, SOURCE),
            "FunctionArn": "other",
            "State": "Enabled",
        }
    )
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    with pytest.raises(ValueError, match="live stream mapping"):
        topology.verify(
            read_package(_template(pilot=True), PREFIX), SOURCE, INVENTORY, PILOT_GENERATION
        )


def test_pilot_rejects_a_new_stream_on_the_same_table() -> None:
    package = read_package(_template(pilot=True), PREFIX)
    changed = replace(INVENTORY, streams=((STREAM.replace(".000", ".001"), ROUTES[-1]),))
    with pytest.raises(ValueError, match="pilot destination"):
        package.require_routes(changed)


@pytest.mark.parametrize("fault", ["managed", "guard", "reader"])
def test_pilot_package_rejects_drift_in_worker_access(fault: str) -> None:
    template = loads(_template(pilot=True))
    resources = template["Resources"]
    rules = resources[PUBLISHER + "Policy"]["Properties"]["PolicyDocument"]["Statement"]
    if fault == "managed":
        resources[PUBLISHER + "Role"]["Properties"]["ManagedPolicyArns"] = ["unexpected"]
    elif fault == "guard":
        guard = next(rule for rule in rules if rule["Action"] == "dynamodb:ConditionCheckItem")
        del guard["Condition"]["ForAnyValue:StringEquals"]
    else:
        reader = resources["apiPolicy"]["Properties"]["PolicyDocument"]["Statement"]
        reader.append(next(rule for rule in rules if rule["Action"] == "dynamodb:UpdateItem"))
    with pytest.raises(ValueError, match="pilot"):
        read_package(dumps(template).encode(), PREFIX)


def test_pilot_topology_rejects_reassigned_publisher_role() -> None:
    client = _functions(FUNCTIONS, STREAM, pilot=True)
    workers = list(client.get_function_configuration.side_effect)
    workers[WORKERS.index(PUBLISHER)]["Role"] = workers[WORKERS.index("api")]["Role"]
    client.get_function_configuration.side_effect = workers
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    with pytest.raises(ValueError, match="pilot recovery route"):
        topology.verify(
            read_package(_template(pilot=True), PREFIX), SOURCE, INVENTORY, PILOT_GENERATION
        )


@pytest.mark.parametrize("partition", [None, "RESTORE#CONTROL", "REST*"])
def test_pilot_rejects_writers_that_can_change_their_own_control(partition: str | None) -> None:
    template = loads(_template(pilot=True))
    policy = template["Resources"][PUBLISHER + "Policy"]["Properties"]["PolicyDocument"]
    write = next(rule for rule in policy["Statement"] if rule["Action"] == "dynamodb:UpdateItem")
    if partition is None:
        del write["Condition"]
    else:
        write["Condition"]["ForAllValues:StringLike"]["dynamodb:LeadingKeys"] = [partition]
    with pytest.raises(ValueError, match="pilot table partitions"):
        read_package(dumps(template).encode(), PREFIX)


def test_closed_pilot_rejects_invoice_settings_on_the_live_api() -> None:
    client = _functions(FUNCTIONS, STREAM, pilot=True)
    workers = list(client.get_function_configuration.side_effect)
    workers[WORKERS.index("api")]["Environment"]["Variables"].update(
        PRODUCTION_PILOT_INVOICE_SERIES="001-001", PRODUCTION_PILOT_INVOICE_CLIENT="connector"
    )
    client.get_function_configuration.side_effect = workers
    topology = Stage2Topology(client, lambda: FUNCTIONS, PREFIX)
    package = read_package(_template(pilot=True), PREFIX)
    with pytest.raises(ValueError, match="pilot recovery route"):
        topology.verify(package, SOURCE, INVENTORY, PILOT_GENERATION)
