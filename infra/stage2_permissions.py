from aws_cdk import ArnFormat, Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3

from infra.certificate_access_target import CertificateAccessTarget
from infra.foundation_stack import FoundationStack
from infra.signer_certificate_access import create_certificate_access
from infra.storage_kind import StorageKind
from invoicing.application.delivery.brevo_credit_ledger import BREVO_CREDITS, RESERVATION_PARTITION
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

GET_OBJECT = (
    "s3:GetObject",
    "s3:GetObjectVersion",
    "s3:GetObjectVersionTagging",
    "s3:GetObjectTagging",
)
CREATE_TAGGED_OBJECT = ("s3:PutObject", "s3:PutObjectTagging")
PUT_OBJECT = (*CREATE_TAGGED_OBJECT, "s3:PutObjectVersionTagging")
READ_DYNAMO = ("dynamodb:GetItem", "dynamodb:Query")
WRITE_DYNAMO = (
    "dynamodb:PutItem",
    "dynamodb:UpdateItem",
    "dynamodb:DeleteItem",
    "dynamodb:ConditionCheckItem",
)


def permit_data(
    stack: Stack,
    functions: dict[str, lambda_.Function],
    foundation: FoundationStack,
    fiscal: FiscalEnvironment,
) -> None:
    tuple(map(lambda pair: _table(pair[1], foundation, pair[0]), functions.items()))
    tuple(map(lambda pair: _evidence(pair[1], foundation, pair[0]), functions.items()))
    signer = functions["signer"]
    if signer.role is None:
        raise ValueError("The signer requires an execution role")
    certificates = foundation.buckets[StorageKind.CERTIFICATES]
    certificate_access = create_certificate_access(
        stack,
        CertificateAccessTarget(
            signer.role,
            certificates,
            foundation.certificate_key,
            foundation.certificate_key,
            fiscal,
        ),
    )
    signer.add_environment("CERTIFICATE_ROLE", certificate_access.role_arn)
    signer.add_environment("CERTIFICATE_BUCKET", certificates.bucket_name)
    tuple(
        map(
            lambda worker: _invoke_signer(functions[worker], signer),
            ("issue-interactive", "issue-bulk"),
        )
    )


def _invoke_signer(worker: lambda_.Function, signer: lambda_.Function) -> None:
    signer.grant_invoke(worker)
    worker.add_environment("SIGNER_ARN", signer.function_arn)


def permit_ride_evidence(function: lambda_.Function, foundation: FoundationStack) -> None:
    _evidence(function, foundation, "ride-generator")


def permit_template_publisher(
    function: lambda_.Function, foundation: FoundationStack, scope: TemplateScope
) -> None:
    key = scope.key("OWNER").partition_key
    function.add_to_role_policy(
        iam.PolicyStatement(
            actions=[
                "dynamodb:GetItem",
                "dynamodb:PutItem",
                "dynamodb:ConditionCheckItem",
                "dynamodb:Query",
            ],
            resources=[foundation.table.table_arn],
            conditions={"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": [key]}},
        )
    )
    prefix = f"templates/{scope.environment}/{scope.issuer_id}/*"
    _evidence(function, foundation, "template-publisher", template_prefix=prefix)


def _table(function: lambda_.Function, foundation: FoundationStack, name: str) -> None:
    table = foundation.table.table_arn
    if name == "brevo-reconciler":
        _brevo_ledger(function, table)
        return
    if name == "reactivate-issuer-mail":
        _reputation_reactivation(function, table)
        return
    if name == "signer":
        _allow(function, ("dynamodb:GetItem",), [table])
        return
    if name == "initialize-series":
        _allow(function, ("dynamodb:GetItem", "dynamodb:PutItem"), [table])
        return
    _allow(function, (*READ_DYNAMO, *WRITE_DYNAMO), [table])
    if name == "reconciler":
        _allow(function, ("dynamodb:Query",), [f"{table}/index/GSI_DUE"])


def _brevo_ledger(function: lambda_.Function, table: str) -> None:
    tuple(
        map(
            lambda grant: function.add_to_role_policy(
                iam.PolicyStatement(
                    actions=list(grant[0]),
                    resources=[table],
                    conditions={"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": [grant[1]]}},
                )
            ),
            (
                (("dynamodb:GetItem", "dynamodb:UpdateItem"), BREVO_CREDITS.partition_key),
                (("dynamodb:Query",), RESERVATION_PARTITION),
            ),
        )
    )


def _reputation_reactivation(function: lambda_.Function, table: str) -> None:
    tuple(
        map(
            lambda grant: function.add_to_role_policy(
                iam.PolicyStatement(
                    actions=list(grant[0]),
                    resources=[table],
                    conditions={"ForAllValues:StringLike": {"dynamodb:LeadingKeys": [grant[1]]}},
                )
            ),
            (
                (("dynamodb:GetItem", "dynamodb:DeleteItem"), "EMAIL_SUSPENSION#*"),
                (("dynamodb:PutItem",), "REPUTATION#*"),
            ),
        )
    )


def _evidence(
    function: lambda_.Function,
    foundation: FoundationStack,
    name: str,
    *,
    template_prefix: str | None = None,
) -> None:
    fiscal = foundation.buckets[StorageKind.FISCAL]
    journal = foundation.buckets[StorageKind.JOURNAL]
    read_fiscal = {
        "api": ("signed/*", "authorized/*", "delivered/*", "claim/*"),
        "issue-interactive": ("claim/*", "signed/*", "attempts/*"),
        "issue-bulk": ("claim/*", "signed/*", "attempts/*"),
        "authorization-poller": ("signed/*", "authorized/*"),
        "delivery-worker": (
            "signed/*",
            "authorized/*",
            "delivered/*",
            "deliveries/*",
            "templates/*",
        ),
        "ride-generator": ("signed/*", "delivered/*", "templates/*"),
        "template-publisher": (template_prefix,) if template_prefix is not None else (),
    }.get(name, ())
    write_fiscal = {
        "api": ("claim/*",),
        "issue-interactive": ("claim/*", "signed/*", "attempts/*"),
        "issue-bulk": ("claim/*", "signed/*", "attempts/*"),
        "authorization-poller": ("authorized/*",),
        "delivery-worker": ("delivered/*", "deliveries/*"),
        "ride-generator": ("delivered/*",),
        "template-publisher": (template_prefix,) if template_prefix is not None else (),
    }.get(name, ())
    read_journal = {
        "api": ("admissions/*",),
        "admission-activator": ("admissions/*",),
        "reconciler": ("admissions/*", "suppressions/*"),
        "issue-interactive": ("admissions/*",),
        "issue-bulk": ("admissions/*",),
        "delivery-worker": ("admissions/*",),
        "email-events-ingress": ("suppressions/*", "email-events/*"),
    }.get(name, ())
    write_journal = {
        "api": ("admissions/*",),
        "reconciler": ("admissions/*",),
        "email-events-ingress": ("suppressions/*", "email-events/*"),
    }.get(name, ())
    _allow(
        function,
        GET_OBJECT,
        [*map(fiscal.arn_for_objects, read_fiscal), *map(journal.arn_for_objects, read_journal)],
    )
    _allow(
        function,
        CREATE_TAGGED_OBJECT if name in {"ride-generator", "template-publisher"} else PUT_OBJECT,
        [*map(fiscal.arn_for_objects, write_fiscal), *map(journal.arn_for_objects, write_journal)],
    )
    if name == "admission-activator":
        _allow(function, ("s3:PutObjectVersionTagging",), [journal.arn_for_objects("admissions/*")])
    _list_for_missing_objects(function, fiscal, read_fiscal)
    _list_for_missing_objects(function, journal, read_journal)
    resources = [
        *([fiscal.bucket_arn] if read_fiscal or write_fiscal else []),
        *([journal.bucket_arn] if read_journal or write_journal else []),
    ]
    if resources:
        stack = Stack.of(function)
        function.add_to_role_policy(
            iam.PolicyStatement(
                actions=[
                    "kms:Decrypt",
                    *(["kms:GenerateDataKey"] if write_fiscal or write_journal else []),
                ],
                resources=[foundation.storage_key.key_arn],
                conditions={
                    "StringEquals": {
                        "kms:ViaService": f"s3.{stack.region}.{stack.url_suffix}",
                        "kms:EncryptionContext:aws:s3:arn": resources,
                    }
                },
            )
        )


def _list_for_missing_objects(
    function: lambda_.Function, bucket: s3.IBucket, readable_prefixes: tuple[str, ...]
) -> None:
    if readable_prefixes:
        function.add_to_role_policy(
            iam.PolicyStatement(
                actions=["s3:ListBucket"],
                resources=[bucket.bucket_arn],
                conditions={"StringLikeIfExists": {"s3:prefix": list(readable_prefixes)}},
            )
        )


def parameter(
    function: lambda_.Function,
    foundation: FoundationStack,
    variable: str,
    path: str,
    *,
    secret: bool,
) -> None:
    stack = Stack.of(function)
    arn = stack.format_arn(
        service="ssm",
        resource="parameter",
        resource_name=path.lstrip("/"),
        arn_format=ArnFormat.SLASH_RESOURCE_NAME,
    )
    _allow(function, ("ssm:GetParameter",), [arn])
    function.add_environment(variable, path)
    if secret:
        function.add_to_role_policy(
            iam.PolicyStatement(
                actions=["kms:Decrypt"],
                resources=[foundation.storage_key.key_arn],
                conditions={
                    "StringEquals": {
                        "kms:ViaService": f"ssm.{stack.region}.{stack.url_suffix}",
                        "kms:EncryptionContext:PARAMETER_ARN": arn,
                    }
                },
            )
        )


def _allow(function: lambda_.Function, actions: tuple[str, ...], resources: list[str]) -> None:
    if resources:
        function.add_to_role_policy(iam.PolicyStatement(actions=list(actions), resources=resources))
