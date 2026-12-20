from argparse import ArgumentParser
from json import loads
from pathlib import Path
from re import fullmatch

from aws_cdk.assertions import Match, Template

from infra.deployment_names import PRODUCTION_FOUNDATION
from infra.stage2_functions import ADMISSION_SWEEPER, CUSTODY
from infra.stage2_queues import QUEUE_NAMES
from infra.stage2_settings import MANAGED_CERTIFICATION_CLIENT, Stage2Settings
from invoicing.application.restore.switch_package import PUBLISHER
from invoicing.composition.brevo_reconcile import API_KEY_SETTING
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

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
    return len(template.find_resources(RULE, {"Properties": schedule})) == 1


def _has_audience(template: Template) -> bool:
    authorizers = template.find_resources(
        AUTHORIZER, {"Properties": {"AuthorizerType": "JWT", "Name": "M2mJwt"}}
    )
    if len(authorizers) != 1:
        return False
    audiences = (
        next(iter(authorizers.values()))["Properties"].get("JwtConfiguration", {}).get("Audience")
    )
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


def _has_contingency(template: Template) -> bool:
    delivery = _worker(template, "delivery-worker")
    if not delivery:
        return False
    settings = template.find_resources(FUNCTION)[delivery]["Properties"]["Environment"]["Variables"]
    credits = settings.get("BREVO_CREDIT_CAPACITY")
    return (
        isinstance(credits, str)
        and credits.isascii()
        and credits.isdecimal()
        and int(credits) > 0
        and settings.get(API_KEY_SETTING) == "/invoicing/production/email/brevo-api-key"
    )


def blockers(template: Template) -> tuple[str, ...]:
    missing = [
        name for name in ("api", "signer", CUSTODY.component) if _worker(template, name) is None
    ]
    disconnected = [name for name in (*MAPPINGS, *SCHEDULES) if not _connected(template, name)]
    checks = {
        "erp-audience": _has_audience(template),
        "mail-contingency": _has_contingency(template),
    }
    return (*missing, *disconnected, *(name for name, ready in checks.items() if not ready))


def main() -> int:
    parser = ArgumentParser(description="Check structural prerequisites in a Stage 2 template.")
    parser.add_argument("template", type=Path)
    path: Path = parser.parse_args().template
    failures = blockers(Template.from_json(loads(path.read_text(encoding="utf-8"))))
    if failures:
        print("Missing or inactive production prerequisites", *failures, sep="\n")
        return 1
    print("Structural checks passed. Runtime validation and release approval remain required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
