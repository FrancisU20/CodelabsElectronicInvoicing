from argparse import ArgumentParser
from fnmatch import fnmatchcase
from json import dumps, loads
from pathlib import Path
from re import fullmatch

from aws_cdk.assertions import Match, Template

from infra.deployment_names import PRODUCTION_FOUNDATION
from infra.pilot_api import BREVO_ROUTE, INVOICE_ROUTE, RESOURCE_SERVER, ROUTE_BINDINGS
from infra.stage2_functions import ADMISSION_SWEEPER, CUSTODY, TEMPLATE_PUBLISHER, WORKERS
from infra.stage2_queues import QUEUE_NAMES
from infra.stage2_settings import MANAGED_CERTIFICATION_CLIENT, Stage2Settings
from invoicing.adapters.recovery.stage2_package import pilot_stream_matches, read_package
from invoicing.application.restore.switch_package import (
    INVOICE_CLIENT,
    INVOICE_SETTINGS,
    PUBLISHER,
    pilot_worker_binding,
)
from invoicing.composition.brevo_reconcile import API_KEY_SETTING
from invoicing.composition.production_pilot import (
    BREVO_PARAMETER,
    BREVO_SEND_KEY,
    PILOT_ISSUER,
    PILOT_READER,
    PILOT_STREAM,
    SES_CONFIGURATION,
    SES_SENDER,
)
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.handlers.custody_handler import ADMIN, ROUTES
from invoicing.handlers.m2m_route import FEED, READ, WRITE
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.bulk_recovery_groups import BULK_RECOVERY_GROUPS, BulkRecoveryGroups

DEPLOYMENT = "production"
WORKER_PREFIX = f"invoicing-{DEPLOYMENT}-"
MAPPINGS = (PUBLISHER, *QUEUE_NAMES)
SCHEDULES = ("reconciler", ADMISSION_SWEEPER, "brevo-reconciler")
FUNCTION = "AWS::Lambda::Function"
EVENT_SOURCE = "AWS::Lambda::EventSourceMapping"
RULE = "AWS::Events::Rule"
AUTHORIZER = "AWS::ApiGatewayV2::Authorizer"


def _worker(template: Template, name: str) -> str | None:
    variables = {
        "DEPLOYMENT_ENVIRONMENT": DEPLOYMENT,
        "FISCAL_ENVIRONMENT": FiscalEnvironment.PRODUCTION.value,
        "SRI_SIMULATOR_URL": Match.absent(),
        "EMAIL_SIMULATOR_ARN": Match.absent(),
    }
    properties = {"FunctionName": WORKER_PREFIX + name, "Environment": {"Variables": variables}}
    matches = template.find_resources(FUNCTION, {"Properties": properties})
    return next(iter(matches)) if len(matches) == 1 else None


def _mapped(template: Template, name: str, worker: str) -> bool:
    bindings = template.find_resources(
        EVENT_SOURCE, {"Properties": {"FunctionName": {"Ref": worker}}}
    )
    if len(bindings) != 1:
        return False
    properties = next(iter(bindings.values()))["Properties"]
    if properties.get("Enabled") is not True:
        return False
    origin = properties.get("EventSourceArn")
    if name == PUBLISHER:
        variables = template.find_resources(FUNCTION)[worker]["Properties"]["Environment"][
            "Variables"
        ]
        if PILOT_ISSUER in variables and (
            variables.get(PILOT_STREAM) != origin or not pilot_stream_matches(properties)
        ):
            return False
        if isinstance(origin, str):
            return PILOT_ISSUER in variables
        match origin:
            case {"Fn::ImportValue": str(stream)}:
                return (
                    fullmatch(
                        PRODUCTION_FOUNDATION
                        + r":ExportsOutputFnGetAttInvoicing[A-F0-9]{8}StreamArn[A-F0-9]{8}",
                        stream,
                    )
                    is not None
                )
            case _:
                return False
    queues = template.find_resources(
        "AWS::SQS::Queue", {"Properties": {"QueueName": WORKER_PREFIX + name}}
    )
    return len(queues) == 1 and origin == {"Fn::GetAtt": [next(iter(queues)), "Arn"]}


def _connected(template: Template, name: str) -> bool:
    worker = _worker(template, name)
    if worker is None:
        return False
    if name in MAPPINGS:
        return _mapped(template, name, worker)
    target = Match.object_like({"Arn": {"Fn::GetAtt": [worker, "Arn"]}})
    schedule = {
        "State": "ENABLED",
        "ScheduleExpression": Match.any_value(),
        "Targets": Match.array_with([target]),
    }
    rules = template.find_resources(RULE, {"Properties": schedule})
    if name == "brevo-reconciler":
        return len(rules) == 2 and {
            (
                rule["Properties"]["ScheduleExpression"],
                rule["Properties"]["Targets"][0].get("Input"),
            )
            for rule in rules.values()
            if len(rule["Properties"]["Targets"]) == 1
        } == {("rate(1 hour)", None), ("rate(1 minute)", '{"operation":"brevo-events"}')}
    return len(rules) == 1


def _has_audience(template: Template) -> bool:
    authorizers = template.find_resources(
        AUTHORIZER, {"Properties": {"AuthorizerType": "JWT", "Name": "M2mJwt"}}
    )
    if len(authorizers) != 1:
        return False
    audiences = (
        next(iter(authorizers.values()))["Properties"].get("JwtConfiguration", {}).get("Audience")
    )
    if _prepared(template):
        return _managed_access(template)
    defaults = Stage2Settings()
    disabled = {
        *defaults.production_audiences,
        *defaults.certification_audiences,
        *defaults.dev_audiences,
        MANAGED_CERTIFICATION_CLIENT,
    }
    return (
        isinstance(audiences, list)
        and bool(audiences)
        and all(
            isinstance(client, str)
            and client
            and client == client.strip()
            and client not in disabled
            for client in audiences
        )
    )


def _prepared(template: Template) -> bool:
    variables = {PILOT_ISSUER: Match.any_value()}
    return bool(
        template.find_resources(FUNCTION, {"Properties": {"Environment": {"Variables": variables}}})
    )


def _same_issuer(template: Template) -> bool:
    workers = (*WORKERS, CUSTODY, TEMPLATE_PUBLISHER)
    functions = template.find_resources(FUNCTION)
    identifiers = [_worker(template, spec.component) for spec in workers]
    settings = [
        functions[name]["Properties"]["Environment"]["Variables"]
        for name in identifiers
        if name is not None
    ]
    if len(settings) != len(workers):
        return False
    issuer = settings[0].get(PILOT_ISSUER)
    binding = pilot_worker_binding(settings[0])
    return (
        binding is not None
        and isinstance(issuer, str)
        and bool(issuer)
        and all(
            variables.get(PILOT_ISSUER) == issuer
            and pilot_worker_binding(variables) == binding
            and BulkRecoveryGroups.matches_pilot(issuer, variables.get(BULK_RECOVERY_GROUPS))
            for variables in settings
        )
    )


def _api_settings(template: Template) -> dict[str, JsonValue]:
    logical = _worker(template, "api")
    if not logical:
        return {}
    variables: dict[str, JsonValue] = template.find_resources(FUNCTION)[logical]["Properties"][
        "Environment"
    ]["Variables"]
    return variables


def _managed_access(template: Template) -> bool:
    pools = template.find_resources("AWS::Cognito::UserPool")
    if len(pools) != 1:
        return False
    pool = next(iter(pools))
    server = template.find_resources(
        "AWS::Cognito::UserPoolResourceServer",
        {"Properties": {"UserPoolId": {"Ref": pool}, "Identifier": RESOURCE_SERVER}},
    )
    if len(server) != 1:
        return False
    reference = {"Ref": next(iter(server))}

    def client(scopes: tuple[str, ...]) -> str | None:
        grants = [
            {"Fn::Join": ["", [reference, scope.removeprefix(RESOURCE_SERVER)]]} for scope in scopes
        ]
        properties = {
            "UserPoolId": {"Ref": pool},
            "AllowedOAuthFlows": ["client_credentials"],
            "GenerateSecret": True,
            "AllowedOAuthScopes": grants,
        }
        matches = template.find_resources(
            "AWS::Cognito::UserPoolClient", {"Properties": properties}
        )
        return next(iter(matches)) if len(matches) == 1 else None

    settings = _api_settings(template)
    writing = bool(INVOICE_SETTINGS.intersection(settings))
    connector, admin = client((READ, FEED, WRITE) if writing else (READ, FEED)), client((ADMIN,))
    if len(template.find_resources("AWS::Cognito::UserPoolClient")) != 2 or (
        writing and settings.get(INVOICE_CLIENT) != {"Ref": connector}
    ):
        return False
    configuration = {
        "Audience": [{"Ref": connector}, {"Ref": admin}],
        "Issuer": {"Fn::GetAtt": [pool, "ProviderURL"]},
    }
    authorizers = template.find_resources(
        AUTHORIZER, {"Properties": {"JwtConfiguration": configuration}}
    )
    return bool(
        connector
        and admin
        and connector != admin
        and len(authorizers) == 1
        and _pilot_routes(template, next(iter(authorizers)), writing)
    )


def _pilot_routes(template: Template, authorizer: str, writing: bool) -> bool:
    expected = {
        route: scope
        for route, scope in (*ROUTE_BINDINGS.values(), *ROUTES.values())
        if scope in (READ, FEED, ADMIN)
    }
    routes = template.find_resources("AWS::ApiGatewayV2::Route")
    if writing:
        route, scope = ROUTE_BINDINGS[INVOICE_ROUTE]
        expected[route] = scope
    expected[BREVO_ROUTE] = ""
    actual = {entry["Properties"]["RouteKey"]: entry["Properties"] for entry in routes.values()}
    if len(routes) != len(expected) or actual.keys() != expected.keys():
        return False
    return all(
        actual[key].get("AuthorizationType") == ("JWT" if scope else "NONE")
        and actual[key].get("AuthorizerId") == ({"Ref": authorizer} if scope else None)
        and actual[key].get("AuthorizationScopes") == ([scope] if scope else None)
        and _integrated(template, actual[key].get("Target"), scope)
        for key, scope in expected.items()
    )


def _integrated(template: Template, target: object, scope: str) -> bool:
    component = (
        CUSTODY.component if scope == ADMIN else ("api" if scope else "email-events-ingress")
    )
    worker = _worker(template, component)
    if not worker:
        return False
    bindings = template.find_resources(
        "AWS::ApiGatewayV2::Integration",
        {
            "Properties": {
                "IntegrationUri": {"Fn::GetAtt": [worker, "Arn"]},
                "IntegrationType": "AWS_PROXY",
            }
        },
    )
    return len(bindings) == 1 and target == {
        "Fn::Join": ["", ["integrations/", {"Ref": next(iter(bindings))}]]
    }


def _ses_events(template: Template, configuration: object) -> bool:
    ingress = _worker(template, "email-events-ingress")
    if not ingress:
        return False
    variables = template.find_resources(FUNCTION)[ingress]["Properties"]["Environment"]["Variables"]
    topic = variables.get("SES_TOPIC_ARN")
    subscriptions = template.find_resources(
        "AWS::SNS::Subscription",
        {
            "Properties": {
                "Endpoint": {"Fn::GetAtt": [ingress, "Arn"]},
                "Protocol": "lambda",
                "TopicArn": topic,
            }
        },
    )
    destinations = template.find_resources(
        "AWS::SES::ConfigurationSetEventDestination",
        {
            "Properties": {
                "ConfigurationSetName": configuration,
                "EventDestination": {
                    "Enabled": True,
                    "SnsDestination": {"TopicARN": topic},
                    "MatchingEventTypes": ["DELIVERY", "BOUNCE", "COMPLAINT", "DELIVERY_DELAY"],
                },
            }
        },
    )
    return bool(
        topic
        and configuration
        and len(destinations) == len(subscriptions) == 1
        and variables.get("BREVO_WEBHOOK_KEY") == "/invoicing/production/email/brevo-webhook"
    )


def _has_mail_control(template: Template) -> bool:
    consumers = ("delivery-worker", "email-events-ingress", "reconciler", "brevo-reconciler")
    functions = template.find_resources(FUNCTION)
    return all(
        (worker := _worker(template, component)) is not None
        and functions[worker]["Properties"]["Environment"]["Variables"].get("EMAIL_CONTROL")
        == "/invoicing/production/email/control"
        for component in consumers
    )


def _brevo_policy_role(properties: JsonValue, key: JsonValue, account: str) -> str | None:
    match properties:
        case {"Roles": [{"Ref": str(role)}], "PolicyDocument": {"Statement": list(rules)}}:
            grants = [rule for rule in rules if BREVO_PARAMETER in dumps(rule)]
        case _:
            return None
    match grants:
        case [
            {"Action": "ssm:GetParameter", "Effect": "Allow", "Resource": parameter},
            {
                "Action": "kms:Decrypt",
                "Effect": "Allow",
                "Resource": resource,
                "Condition": {
                    "StringEquals": {
                        "kms:EncryptionContext:PARAMETER_ARN": context,
                        "kms:ViaService": {
                            "Fn::Join": ["", [str(service), {"Ref": "AWS::URLSuffix"}]]
                        },
                    }
                },
            },
        ] if parameter == context and resource == key and key:
            region = service.removeprefix("ssm.").removesuffix(".")
            suffix = f":ssm:{region}:{account}:parameter{BREVO_PARAMETER}"
            expected = {"Fn::Join": ["", ["arn:", {"Ref": "AWS::Partition"}, suffix]]}
            if service == f"ssm.{region}." and parameter == expected:
                return role
    return None


def _broad_secret_read(rule: JsonValue) -> bool:
    if not isinstance(rule, dict) or rule.get("Effect") != "Allow":
        return False
    if "NotAction" in rule:
        return True
    action = rule.get("Action")
    actions = action if isinstance(action, list) else [action]
    reads = ("getparameter", "getparameters", "getparameterhistory", "getparametersbypath")
    if not any(
        isinstance(name, str) and fnmatchcase("ssm:" + read, name.lower())
        for name in actions
        for read in reads
    ):
        return False
    match rule.get("Resource"):
        case {"Fn::Join": ["", ["arn:", {"Ref": "AWS::Partition"}, str(suffix)]]}:
            return action != "ssm:GetParameter" or "*" in suffix or "?" in suffix
    return True


def _brevo_readers_match(template: Template, delivery: str, balance: str) -> bool:
    functions = template.find_resources(FUNCTION)
    sender = functions[delivery]["Properties"]["Environment"]["Variables"]
    policies = template.find_resources("AWS::IAM::Policy").values()
    if any(
        _broad_secret_read(rule)
        for policy in policies
        for rule in policy["Properties"]["PolicyDocument"]["Statement"]
    ):
        return False
    readers = [
        _brevo_policy_role(
            policy["Properties"], sender.get("MAIL_DATA_KEY"), sender.get("DEPLOYMENT_ACCOUNT", "")
        )
        for policy in policies
        if BREVO_PARAMETER in dumps(policy)
    ]
    expected = [functions[worker]["Properties"].get("Role") for worker in (delivery, balance)]
    return (
        len(readers) == 2
        and None not in readers
        and expected[0] != expected[1]
        and all({"Fn::GetAtt": [role, "Arn"]} in expected for role in readers)
        and readers[0] != readers[1]
    )


def _has_contingency(template: Template) -> bool:
    delivery = _worker(template, "delivery-worker")
    balance = _worker(template, "brevo-reconciler")
    if not delivery or not balance:
        return False
    settings = template.find_resources(FUNCTION)[delivery]["Properties"]["Environment"]["Variables"]
    reader = template.find_resources(FUNCTION)[balance]["Properties"]["Environment"]["Variables"]
    credits = settings.get("BREVO_CREDIT_CAPACITY")
    return (
        isinstance(credits, str)
        and credits.isascii()
        and credits.isdecimal()
        and int(credits) > 0
        and _has_mail_control(template)
        and settings.get(BREVO_SEND_KEY) == BREVO_PARAMETER
        and API_KEY_SETTING not in settings
        and reader.get(API_KEY_SETTING) == BREVO_PARAMETER
        and reader.get("RECIPIENT_HMAC_KEY") == "/invoicing/production/email/recipient-hmac"
        and bool(reader.get("MAIL_DATA_KEY"))
        and reader.get("MAIL_DATA_KEY") == settings.get("MAIL_DATA_KEY")
        and _brevo_readers_match(template, delivery, balance)
        and BREVO_SEND_KEY not in reader
        and bool(settings.get(SES_SENDER))
        and _ses_events(template, settings.get(SES_CONFIGURATION))
    )


def _valid_pilot_route(template: Template) -> bool:
    try:
        package = read_package(dumps(template.to_json()).encode(), WORKER_PREFIX)
    except (ValueError, KeyError, TypeError):
        return False
    return package.pilot is not None


def _has_certificate_reader(template: Template) -> bool:
    signer = _worker(template, "signer")
    readers = [
        logical
        for logical in template.find_resources("AWS::IAM::Role")
        if fullmatch(r"ScopedCertificateReader[A-F0-9]{8}", logical)
    ]
    if signer is None or len(readers) != 1:
        return False
    variables: dict[str, JsonValue] = template.find_resources(FUNCTION)[signer]["Properties"][
        "Environment"
    ]["Variables"]
    return variables.get(PILOT_READER) == {"Ref": readers[0]} and variables.get(
        "CERTIFICATE_ROLE"
    ) == {"Fn::GetAtt": [readers[0], "Arn"]}


def blockers(template: Template) -> tuple[str, ...]:
    missing = [
        name for name in ("api", "signer", CUSTODY.component) if _worker(template, name) is None
    ]
    disconnected = [name for name in (*MAPPINGS, *SCHEDULES) if not _connected(template, name)]
    checks = {
        "erp-audience": _has_audience(template),
        "pilot-issuer": not _prepared(template) or _same_issuer(template),
        "pilot-route": not _prepared(template) or _valid_pilot_route(template),
        "certificate-reader": not _prepared(template) or _has_certificate_reader(template),
        "mail-contingency": _has_contingency(template),
    }
    closed = (
        ("erp-write-closed",)
        if _prepared(template) and not INVOICE_SETTINGS.intersection(_api_settings(template))
        else ()
    )
    return (
        *missing,
        *disconnected,
        *(name for name, ready in checks.items() if not ready),
        *closed,
    )


def main() -> int:
    parser = ArgumentParser(description="Check structural prerequisites in a Stage 2 template.")
    parser.add_argument("template", type=Path)
    parser.add_argument("--prepared", action="store_true")
    arguments = parser.parse_args()
    path: Path = arguments.template
    failures = blockers(Template.from_json(loads(path.read_text(encoding="utf-8"))))
    if arguments.prepared:
        if failures == ("erp-write-closed",):
            print("Preparation verified. ERP writes remain closed.")
            return 0
        print("Unexpected preparation state", *failures, sep="\n")
        return 1
    if failures:
        print("Missing or inactive production prerequisites", *failures, sep="\n")
        return 1
    print("Structural checks passed. Runtime validation and release approval remain required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
