from dataclasses import dataclass
from re import fullmatch

from invoicing.adapters.recovery.pilot_route import BASE_EXPORT, STREAM_EXPORT, base_reference
from invoicing.application.delivery.brevo_credit_ledger import BREVO_CREDITS
from invoicing.application.restore.pilot_binding import CONTROL
from invoicing.application.restore.pilot_destination import PilotDestination
from invoicing.application.restore.switch_package import APPROVED_ISSUER, APPROVED_SERIES, PUBLISHER
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

TABLE_ARN = BASE_EXPORT + r"FnGetAttInvoicing([A-F0-9]{8})Arn[A-F0-9]{8}"
INDEX = "/index/GSI_DUE"
RECONCILER = "reconciler"
QUERY = "dynamodb:Query"
GET = "dynamodb:GetItem"
LIST = "dynamodb:ListStreams"
READERS = {"api", "signer"}
CHECK = "dynamodb:ConditionCheckItem"
WRITES = {"dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"}
FISCAL = FiscalEnvironment.PRODUCTION
PILOT_ADMISSIONS = f"admissions/{FISCAL}/{APPROVED_ISSUER}/*"
PILOT_BUSINESS = f"ISSUER#{APPROVED_ISSUER}#{FISCAL}"
PILOT_FEED = f"FEED#{FISCAL}#{APPROVED_ISSUER}"
PILOT_SERIES = (
    f"SERIES#{FISCAL}#?????????????#{APPROVED_SERIES.replace('-', '#')}#{DocumentFamily.INVOICE}"
)
INVOICE_READS = {
    GET: (
        "DOC#*",
        "BATCH#*",
        "ADMISSION#*",
        "ISSUER#*",
        "CLIENT#*",
        f"SERIES#{FISCAL}#*",
        f"FEED#{FISCAL}#*",
        "EMAIL_SUSPENSION#*",
        BREVO_CREDITS.partition_key,
    ),
    QUERY: (f"FEED#{FISCAL}#*", "BATCH#*"),
}
INVOICE_WRITES = {
    "dynamodb:PutItem": (
        "DOC#*",
        "ADMISSION#*",
        PILOT_BUSINESS,
        PILOT_SERIES,
        PILOT_FEED,
        "IDEM#*",
    ),
    "dynamodb:UpdateItem": ("DOC#*", "ADMISSION#*", PILOT_BUSINESS, PILOT_FEED),
    CHECK: (f"ISSUER#{APPROVED_ISSUER}",),
}
JOURNAL_WRITES = {
    "s3:PutObject",
    "s3:PutObjectTagging",
    "s3:PutObjectVersionTagging",
    "s3:PutObjectRetention",
}
JOURNAL_EXPORT = BASE_EXPORT + r"FnGetAttJournal[A-F0-9]{8}Arn[A-F0-9]{8}"
DATA_KEY_EXPORT = BASE_EXPORT + r"FnGetAttDataKey[A-F0-9]{8}Arn[A-F0-9]{8}"
JOURNAL_READS = {
    "s3:GetObject",
    "s3:GetObjectVersion",
    "s3:GetObjectTagging",
    "s3:GetObjectVersionTagging",
}
JOURNAL_CIPHER = {"kms:GenerateDataKey", "kms:Decrypt"}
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


def _invoice_access(actions: set[str], condition: JsonValue) -> set[str]:
    if len(actions) == 1 and actions <= INVOICE_READS.keys():
        (read,) = actions
        if condition != {
            "ForAllValues:StringLike": {"dynamodb:LeadingKeys": list(INVOICE_READS[read])},
            "Null": CONTROL_CONDITION["Null"],
        }:
            raise ValueError("Unexpected invoice read partitions")
        return actions
    if len(actions) != 1 or not actions <= INVOICE_WRITES.keys():
        raise ValueError("Unexpected invoice operation")
    (action,) = actions
    operator = "StringEquals" if action == CHECK else "StringLike"
    if condition != {
        f"ForAllValues:{operator}": {"dynamodb:LeadingKeys": list(INVOICE_WRITES[action])},
        "Null": CONTROL_CONDITION["Null"],
        "ForAnyValue:StringEquals": CONTROL_CONDITION["ForAnyValue:StringEquals"],
    }:
        raise ValueError("Unexpected invoice partitions or transaction")
    return {"profile"} if action == CHECK else {action, "write"}


def _journal_access(rule: dict[str, JsonValue], actions: set[str]) -> set[str]:
    match rule:
        case {
            "Effect": "Allow",
            "Resource": {"Fn::Join": ["", [{"Fn::ImportValue": str(export)}, suffix]]},
        } if (
            actions <= JOURNAL_WRITES
            and suffix == "/" + PILOT_ADMISSIONS
            and fullmatch(JOURNAL_EXPORT, export)
        ):
            return actions
    raise ValueError("Unexpected invoice journal access")


def _journal_bucket(resource: JsonValue) -> bool:
    match resource:
        case {"Fn::ImportValue": str(export)}:
            return bool(fullmatch(JOURNAL_EXPORT, export))
    return False


def _journal_read(rule: dict[str, JsonValue], actions: set[str]) -> set[str]:
    if rule.get("Effect") != "Allow":
        return set()
    match rule:
        case {"Resource": list(objects)} if actions == JOURNAL_READS:
            return actions if any(_journal_object(resource) for resource in objects) else set()
        case {"Resource": bucket, "Condition": {"StringLikeIfExists": {"s3:prefix": [prefix]}}} if (
            actions == {"s3:ListBucket"}
        ):
            return actions if prefix == PILOT_ADMISSIONS and _journal_bucket(bucket) else set()
        case {
            "Resource": {"Fn::ImportValue": str(export)},
            "Condition": {
                "StringEquals": {
                    "kms:ViaService": {"Fn::Join": ["", [str(service), {"Ref": "AWS::URLSuffix"}]]},
                    "kms:EncryptionContext:aws:s3:arn": list(buckets),
                }
            },
        } if actions == JOURNAL_CIPHER:
            if (
                fullmatch(DATA_KEY_EXPORT, export)
                and fullmatch(r"s3[.][a-z0-9-]+[.]", service)
                and any(map(_journal_bucket, buckets))
            ):
                return actions
    return set()


def _journal_object(resource: JsonValue) -> bool:
    match resource:
        case {"Fn::Join": ["", [bucket, suffix]]}:
            return suffix == "/" + PILOT_ADMISSIONS and _journal_bucket(bucket)
    return False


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
    invoice_writer: bool = False

    @property
    def readers(self) -> set[str]:
        return READERS - {"api"} if self.invoice_writer else READERS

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
        writers = workers.keys() - self.readers
        required = {
            "profile",
            "s3:ListBucket",
            *JOURNAL_READS,
            *JOURNAL_CIPHER,
            *JOURNAL_WRITES,
            *INVOICE_READS,
            *INVOICE_WRITES,
        }
        if (
            not all((name, GET) in access for name in workers)
            or (self.invoice_writer and not all(("api", action) in access for action in required))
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
        if worker == "api" and any(
            action.lower().startswith("s3:") and not action.startswith(("s3:Get", "s3:List"))
            for action in actions
        ):
            if not self.invoice_writer:
                raise ValueError("Unexpected pilot journal writer")
            return _journal_access(rule, actions)
        if not any(action.lower().startswith("dynamodb:") for action in actions):
            return (
                _journal_read(rule, actions) if worker == "api" and self.invoice_writer else set()
            )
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
        if worker in self.readers and not actions <= {GET, QUERY}:
            raise ValueError("Unexpected pilot reader permissions")
        if actions == {CHECK} and rule.get("Condition") == CONTROL_CONDITION:
            return {CHECK}
        if worker == "api" and self.invoice_writer:
            return _invoice_access(actions, rule.get("Condition"))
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
