from dataclasses import dataclass
from re import fullmatch

from invoicing.adapters.recovery.pilot_route import BASE_EXPORT, STREAM_EXPORT, base_reference
from invoicing.application.restore.pilot_binding import CONTROL
from invoicing.application.restore.pilot_destination import PilotDestination
from invoicing.application.restore.switch_package import PUBLISHER
from invoicing.domain.hashing.canonical_json import JsonValue

TABLE_ARN = BASE_EXPORT + r"FnGetAttInvoicing([A-F0-9]{8})Arn[A-F0-9]{8}"
INDEX = "/index/GSI_DUE"
RECONCILER = "reconciler"
QUERY = "dynamodb:Query"
GET = "dynamodb:GetItem"
LIST = "dynamodb:ListStreams"
READERS = {"api", "signer"}
CHECK = "dynamodb:ConditionCheckItem"
WRITES = {"dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"}
TABLE_ACTIONS = {GET, QUERY, CHECK, *WRITES}
CONTROL_CONDITION: dict[str, JsonValue] = {
    "ForAllValues:StringEquals": {"dynamodb:LeadingKeys": [CONTROL.partition_key]},
    "Null": {"dynamodb:LeadingKeys": "false"},
    "ForAnyValue:StringEquals": {"dynamodb:EnclosingOperation": ["TransactWriteItems"]},
}
READ_STREAM = {"dynamodb:DescribeStream", "dynamodb:GetRecords", "dynamodb:GetShardIterator"}


def _actions(value: JsonValue) -> set[str]:
    actions = [value] if isinstance(value, str) else value
    if not isinstance(actions, list) or not actions:
        raise ValueError("Invalid pilot policy action")
    names = {action for action in actions if isinstance(action, str)}
    if len(names) != len(actions) or "*" in names:
        raise ValueError("Unexpected pilot policy action")
    return names


def _business_partitions(condition: JsonValue) -> bool:
    match condition:
        case {"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": list(keys)}} | {
            "ForAllValues:StringLike": {"dynamodb:LeadingKeys": list(keys)}
        }:
            return bool(keys) and all(
                isinstance(key, str)
                and fullmatch(r"[A-Z_]+#.+", key)
                and key.partition("#")[0] != CONTROL.partition_key.partition("#")[0]
                for key in keys
            )
    return False


def _statements(policy: dict[str, JsonValue]) -> tuple[str, list[JsonValue]]:
    match policy:
        case {"Roles": [{"Ref": str(role)}], "PolicyDocument": {"Statement": list(rules)}}:
            return role, rules
    raise ValueError("Unexpected pilot policy")


def _role(worker: dict[str, JsonValue]) -> str:
    match worker.get("Role"):
        case {"Fn::GetAtt": [str(role), "Arn"]}:
            return role
    raise ValueError("Missing pilot worker role")


@dataclass(frozen=True, slots=True)
class PilotPermissions:
    stream: JsonValue
    destination: PilotDestination | None

    def verify(
        self,
        workers: dict[str, dict[str, JsonValue]],
        policies: dict[str, dict[str, JsonValue]],
        definitions: dict[str, dict[str, JsonValue]],
    ) -> None:
        roles = {_role(worker): name for name, worker in workers.items()}
        if len(roles) != len(workers):
            raise ValueError("Shared pilot worker role")
        if any(
            definitions.get(role, {}).get("RoleName") != workers[name]["FunctionName"]
            or definitions[role].get("Policies")
            or definitions[role].get("ManagedPolicyArns")
            or definitions[role].get("Path", "/") != "/"
            for role, name in roles.items()
        ):
            raise ValueError("Unexpected pilot role binding")
        access = {
            (roles.get(role), permission)
            for role, rules in map(_statements, policies.values())
            for rule in rules
            for permission in self._access(roles.get(role), rule)
        }
        writers = workers.keys() - READERS
        if (
            not all((name, GET) in access for name in workers)
            or any((name, CHECK) not in access or (name, "write") not in access for name in writers)
            or (RECONCILER in workers and (RECONCILER, INDEX) not in access)
            or (PUBLISHER, LIST) not in access
            or (PUBLISHER, "stream") not in access
        ):
            raise ValueError("Incomplete pilot table permissions")

    def _access(self, worker: str | None, rule: JsonValue) -> set[str]:
        if not isinstance(rule, dict):
            raise ValueError("Invalid pilot permission")
        actions = _actions(rule.get("Action"))
        if not any(action.lower().startswith("dynamodb:") for action in actions):
            return set()
        if not worker or rule.get("Effect") != "Allow":
            raise ValueError("Unexpected pilot permission")
        resource = rule.get("Resource")
        if actions == {LIST} and worker == PUBLISHER and resource == "*":
            return {LIST}
        if actions == READ_STREAM and worker == PUBLISHER and resource == self.stream:
            return {"stream"}
        if actions == {QUERY} and worker == RECONCILER and self._index_matches(resource):
            return {INDEX}
        return self._table_access(worker, actions, rule)

    def _table_access(self, worker: str, actions: set[str], rule: dict[str, JsonValue]) -> set[str]:
        if not actions <= TABLE_ACTIONS or not self._table_matches(rule.get("Resource")):
            raise ValueError("Unexpected pilot permission target")
        if worker in READERS and not actions <= {GET, QUERY}:
            raise ValueError("Unexpected pilot reader permissions")
        if actions == {CHECK} and rule.get("Condition") == CONTROL_CONDITION:
            return {CHECK}
        if not _business_partitions(rule.get("Condition")):
            raise ValueError("Unsafe pilot table partitions")
        permissions = actions & {GET, QUERY}
        if actions & WRITES:
            permissions.add("write")
        return permissions

    def _table_matches(self, resource: JsonValue) -> bool:
        if self.destination:
            return resource == self.destination.table_arn
        return base_reference(resource, TABLE_ARN) == base_reference(self.stream, STREAM_EXPORT)

    def _index_matches(self, resource: JsonValue) -> bool:
        if self.destination:
            return resource == self.destination.table_arn + INDEX
        match resource:
            case {"Fn::Join": ["", [table, suffix]]} if suffix == INDEX:
                return self._table_matches(table)
        return False
