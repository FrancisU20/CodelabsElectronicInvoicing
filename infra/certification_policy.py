from collections.abc import Sequence
from dataclasses import replace
from json import dumps
from re import fullmatch
from subprocess import run
from sys import argv, stdin

from infra.certification_boundaries import boundaries
from infra.certification_execution import foundation, identities, processing
from infra.certification_grants import Grant, allow, document
from infra.certification_scope import PREFIX, STAGE, STAGE_OWNER, CertificationScope
from infra.certification_statement import CertificationStatement
from infra.foundation_scope import FoundationScope
from infra.production_scope import ProductionScope
from infra.settings import Targets

PROFILE = "codelabs-invoicing-prod"
DATA_KEY = "DataKey17AFBB84"
CERTIFICATE_KEY = "CertificateKeyF39219A0"
POOL_ACTIONS = (
    "cognito-idp:DescribeUserPool cognito-idp:UpdateUserPool cognito-idp:DeleteUserPool "
    "cognito-idp:CreateUserPoolClient cognito-idp:DescribeUserPoolClient "
    "cognito-idp:UpdateUserPoolClient "
    "cognito-idp:DeleteUserPoolClient cognito-idp:CreateResourceServer "
    "cognito-idp:DescribeResourceServer "
    "cognito-idp:UpdateResourceServer cognito-idp:DeleteResourceServer "
    "cognito-idp:CreateUserPoolDomain "
    "cognito-idp:UpdateUserPoolDomain cognito-idp:DeleteUserPoolDomain "
    "cognito-idp:ListTagsForResource "
    "cognito-idp:TagResource cognito-idp:UntagResource"
)
LOG_ACTIONS = (
    "logs:CreateLogGroup logs:DeleteLogGroup logs:PutRetentionPolicy logs:DeleteRetentionPolicy "
    "logs:TagResource logs:UntagResource logs:ListTagsForResource logs:TagLogGroup "
    "logs:UntagLogGroup "
    "logs:ListTagsLogGroup logs:GetDataProtectionPolicy logs:DeleteDataProtectionPolicy"
)


def access(scope: CertificationScope, api_id: str | None) -> Grant:
    root = f"arn:aws:apigateway:{scope.region}::/apis"
    groups = [
        scope.regional("logs", f"log-group:{path}")
        for path in (f"/aws/lambda/{PREFIX}-*", f"{STAGE}-ApiAccessLog*")
    ]
    return document(
        *_logging(scope, groups, api_id),
        *_pool(scope),
        allow("apigateway:POST", root, {"StringEquals": {"apigateway:Request/ApiName": PREFIX}}),
        allow("apigateway:GET", f"{root}/??????????", STAGE_OWNER),
        allow(
            "apigateway:DELETE apigateway:PATCH",
            f"{root}/??????????",
            {
                "StringEquals": {
                    "apigateway:Resource/ApiName": PREFIX,
                    **STAGE_OWNER["StringEquals"],
                }
            },
        ),
        *_children(root, api_id, scope.region),
    )


def _logging(
    scope: CertificationScope, groups: list[str], api_id: str | None
) -> list[CertificationStatement]:
    regional = {"aws:RequestedRegion": scope.region}
    grants = [
        allow(
            "logs:DescribeLogGroups logs:DescribeIndexPolicies logs:DescribeResourcePolicies "
            "cognito-idp:DescribeUserPoolDomain",
            "*",
            {"StringEquals": {"aws:RequestedRegion": scope.region}},
        ),
        allow(LOG_ACTIONS, groups),
    ]
    if api_id is not None:
        grants.append(
            allow(
                "logs:CreateLogDelivery logs:UpdateLogDelivery logs:DeleteLogDelivery "
                "logs:PutResourcePolicy logs:GetLogDelivery logs:ListLogDeliveries",
                "*",
                {"StringEquals": {**regional, "aws:CalledViaLast": "apigateway.amazonaws.com"}},
            )
        )
    return grants


def _pool(scope: CertificationScope) -> list[CertificationStatement]:
    return [
        allow(
            "cognito-idp:CreateUserPool",
            "*",
            {
                "StringEquals": {
                    "aws:RequestedRegion": scope.region,
                    "aws:RequestTag/InvoicingScope": PREFIX,
                }
            },
        ),
        allow(POOL_ACTIONS, scope.regional("cognito-idp", "userpool/*"), STAGE_OWNER),
        allow(
            "cognito-idp:TagResource",
            scope.regional("cognito-idp", "userpool/*"),
            {
                "StringEquals": {
                    "aws:RequestTag/aws:cloudformation:stack-name": STAGE,
                    "aws:RequestTag/InvoicingScope": PREFIX,
                }
            },
        ),
    ]


def _children(root: str, api_id: str | None, region: str) -> list[CertificationStatement]:
    if api_id is None:
        return []
    if not fullmatch("[a-z0-9]{10}", api_id):
        raise ValueError("Expected one physical certification HTTP API identifier")
    paths = [
        f"{root}/{api_id}/{child}" for child in ("authorizers", "routes", "integrations", "stages")
    ]
    return [
        allow("apigateway:POST", paths),
        allow(
            "apigateway:TagResource",
            f"{root}/{api_id}/stages",
            {"StringEquals": {"aws:RequestedRegion": region}},
        ),
        allow("apigateway:GET apigateway:PATCH apigateway:DELETE", [f"{path}/*" for path in paths]),
    ]


def _read(scope: FoundationScope, operation: Sequence[str]) -> str:
    command = [
        "aws",
        "--profile",
        PROFILE,
        "--region",
        scope.region,
        "--no-cli-pager",
        "--output",
        "text",
        *operation,
    ]
    completed = run(command, capture_output=True, text=True, check=False)
    if completed.returncode:
        raise ValueError("Could not verify foundation ownership")
    return completed.stdout.strip()


def _verify_account(scope: FoundationScope) -> None:
    account = _read(scope, ["sts", "get-caller-identity", "--query", "Account"])
    if account != scope.account:
        raise ValueError(f"Unexpected {scope.environment} account")
    if isinstance(scope, ProductionScope):
        principal = _read(scope, ["sts", "get-caller-identity", "--query", "Arn"])
        if not principal.startswith(f"arn:aws:sts::{account}:assumed-role/AWSReservedSSO_"):
            raise ValueError("Expected production SSO session")


def imported_keys[Scope: FoundationScope](scope: Scope, receipts: Sequence[str]) -> Scope:
    _verify_account(scope)
    inventory = _read(
        scope,
        [
            "cloudformation",
            "list-stack-resources",
            "--stack-name",
            scope.stack_name,
            "--query",
            "StackResourceSummaries[?ResourceType=='AWS::KMS::Key' && "
            "contains(['IMPORT_COMPLETE','UPDATE_COMPLETE'],ResourceStatus)]."
            "[LogicalResourceId,PhysicalResourceId]",
        ],
    )
    entries = [line.split() for line in inventory.splitlines()]
    if len(entries) != 2 or any(len(entry) != 2 for entry in entries):
        raise ValueError("Unexpected foundation key inventory")
    keys = {name: physical for name, physical in entries}
    if keys.keys() != {DATA_KEY, CERTIFICATE_KEY}:
        raise ValueError("Unexpected foundation logical keys")
    verified = replace(scope, data_key_id=keys[DATA_KEY], certificate_key_id=keys[CERTIFICATE_KEY])
    if list(receipts) != [verified.key(), verified.key(certificate=True)]:
        raise ValueError("Foundation keys do not match provisioning records")
    return verified


def deployed_api(scope: CertificationScope) -> str:
    _verify_account(scope)
    return _read(
        scope,
        [
            "cloudformation",
            "list-stack-resources",
            "--stack-name",
            STAGE,
            "--query",
            "StackResourceSummaries[?ResourceType=='AWS::ApiGatewayV2::Api' && "
            "starts_with(LogicalResourceId, 'PilotApi') && "
            "contains(['CREATE_COMPLETE','UPDATE_COMPLETE'],ResourceStatus)].PhysicalResourceId",
        ],
    )


def policies(scope: CertificationScope, api_id: str | None) -> dict[str, Grant]:
    return {
        **boundaries(scope),
        "CertificationIdentities": identities(scope),
        "CertificationFoundation": foundation(scope),
        "CertificationProcessing": processing(scope),
        "CertificationAccess": access(scope, api_id),
    }


def main(arguments: Sequence[str]) -> None:
    if list(arguments) not in (["initial"], ["deployed"]):
        raise SystemExit("Usage: python -m infra.certification_policy <initial|deployed>")
    if stdin.isatty():
        raise SystemExit("Provide the private key inventory on standard input")
    scope = imported_keys(CertificationScope(Targets.from_environment()), stdin.read().splitlines())
    api_id = deployed_api(scope) if arguments[0] == "deployed" else None
    print(dumps(policies(scope, api_id), separators=(",", ":")))


if __name__ == "__main__":
    main(argv[1:])
