from aws_cdk import ArnFormat, Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3

from infra.certificate_access_target import CertificateAccessTarget
from infra.deployment_names import DEV_CELCER_FOUNDATION, DEV_FOUNDATION
from infra.foundation_stack import FoundationStack
from infra.foundation_table import DUE_INDEX
from infra.signer_certificate_access import ISSUER_TAG, create_certificate_access
from infra.stage2_functions import ADMISSION_SWEEPER, BATCH_IMPORTER
from infra.stage2_target import Stage2Target
from infra.state_access import (
    CHECK,
    CUSTODY,
    DELETE,
    FEED,
    GET,
    PROJECTORS,
    PUT,
    QUERY,
    RECONCILE,
    REPUTATION,
    SUSPENSION,
    TRANSACTION_WRITES,
    worker_access,
)
from infra.storage_kind import StorageKind
from invoicing.adapters.recovery.pilot_permissions import PILOT_ADMISSIONS
from invoicing.application.delivery.brevo_watch import partition as report_partition
from invoicing.application.restore.pilot_binding import CONTROL
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.composition.production_pilot import PILOT_READER
from invoicing.ports.services.certificate_scope import password_path

GET_OBJECT = (
    "s3:GetObject",
    "s3:GetObjectVersion",
    "s3:GetObjectVersionTagging",
    "s3:GetObjectTagging",
)
CREATE_TAGGED_OBJECT = ("s3:PutObject", "s3:PutObjectTagging")
PUT_OBJECT = (*CREATE_TAGGED_OBJECT, "s3:PutObjectVersionTagging")


def permit_data(
    stack: Stack,
    functions: dict[str, lambda_.Function],
    target: Stage2Target,
) -> None:
    foundation, fiscal = target.foundation, target.fiscal
    preparing = target.production_pilot
    api_role = "invoice-api" if preparing and preparing.invoice_series else "read-api"
    grants = {
        (api_role if preparing and name == "api" else name): function
        for name, function in functions.items()
    }
    tuple(map(lambda pair: _table(pair[1], target, pair[0]), grants.items()))
    tuple(
        map(
            lambda pair: _evidence(
                pair[1],
                foundation,
                pair[0],
                polling=bool(preparing) and pair[0] == "brevo-reconciler",
            ),
            grants.items(),
        )
    )
    if preparing:
        writers = (
            function for name, function in grants.items() if name not in {"read-api", "signer"}
        )
        tuple(map(lambda worker: _permit_writer_check(worker, target), writers))
        _partition_access(
            functions["reconciler"],
            target.table.table_arn,
            QUERY,
            (RECONCILE.format(fiscal=fiscal),),
        )
    _signing_access(stack, functions, target)


def _signing_access(
    stack: Stack, functions: dict[str, lambda_.Function], target: Stage2Target
) -> None:
    foundation, fiscal, preparing = target.foundation, target.fiscal, target.production_pilot
    signer = functions["signer"]
    if "custody" in functions:
        _custody(functions, target, preparing.issuer if preparing else "*")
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
            isolated=foundation.stack_name == DEV_CELCER_FOUNDATION,
        ),
    )
    if preparing:
        signer.add_environment(PILOT_READER, certificate_access.role_name)
        signer.add_to_role_policy(
            iam.PolicyStatement(
                effect=iam.Effect.DENY,
                actions=["sts:AssumeRole", "sts:TagSession"],
                resources=[certificate_access.role_arn],
                conditions={"StringNotEquals": {f"aws:RequestTag/{ISSUER_TAG}": preparing.issuer}},
            )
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


def permit_template_reader(
    function: lambda_.Function, target: Stage2Target, scope: TemplateScope
) -> None:
    _partition_access(function, target.table.table_arn, GET, (scope.key("OWNER").partition_key,))


def _permit_writer_check(function: lambda_.Function, target: Stage2Target) -> None:
    _partition_access(function, target.table.table_arn, CHECK, (CONTROL.partition_key,))


def permit_template_publisher(
    function: lambda_.Function, target: Stage2Target, scope: TemplateScope
) -> None:
    foundation = target.foundation
    if target.production_pilot:
        _permit_writer_check(function, target)
    key = scope.key("OWNER").partition_key
    function.add_to_role_policy(
        iam.PolicyStatement(
            actions=[
                "dynamodb:GetItem",
                "dynamodb:PutItem",
                "dynamodb:ConditionCheckItem",
                "dynamodb:Query",
            ],
            resources=[target.table.table_arn],
            conditions={"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": [key]}},
        )
    )
    prefix = f"templates/{scope.environment}/{scope.issuer_id}/*"
    _evidence(function, foundation, "template-publisher", template_prefix=prefix)


def _table(function: lambda_.Function, target: Stage2Target, name: str) -> None:
    foundation, fiscal = target.foundation, target.fiscal
    table = target.table.table_arn
    selected = function.node.try_get_context("invoicing:deferredFeed")
    if selected not in (None, "dev"):
        raise ValueError("Deferred feed is restricted to dev")
    enabled = selected == "dev" and foundation.stack_name == DEV_FOUNDATION
    grants = worker_access(
        "api" if name == "read-api" else name, foundation.stack_name, fiscal, enabled
    )
    if target.production_pilot and name in {"brevo-reconciler", "delivery-worker"}:
        tracking = report_partition(target.production_pilot.issuer)
        extra = (
            worker_access("email-events-ingress", foundation.stack_name, fiscal)
            if name == "brevo-reconciler"
            else {}
        )
        issuer = target.production_pilot.issuer
        limits = {
            REPUTATION.format(fiscal=fiscal): f"REPUTATION#{fiscal}#{issuer}",
            SUSPENSION: f"EMAIL_SUSPENSION#{issuer}",
        }
        required = (GET, PUT) if name == "delivery-worker" else (QUERY, PUT, DELETE)
        grants = {
            action: (
                *grants.get(action, ()),
                *(limits.get(scope, scope) for scope in extra.get(action, ())),
                *((tracking,) if action in required else ()),
            )
            for action in dict.fromkeys((*grants, *extra, *required))
        }
    if name == "read-api":
        grants = {action: grants[action] for action in (GET, QUERY)}
    if enabled and (name in PROJECTORS or FEED.format(fiscal=fiscal) in grants.get(GET, ())):
        function.add_environment("DEFERRED_FEED", "enabled")
    tuple(map(lambda grant: _partition_access(function, table, *grant), grants.items()))
    if name == "reconciler":
        _allow(function, (QUERY,), [f"{table}/index/{DUE_INDEX}"])


def _partition_access(
    function: lambda_.Function, table: str, action: str, partitions: tuple[str, ...]
) -> None:
    match = "StringLike" if any("*" in partition for partition in partitions) else "StringEquals"
    conditions: dict[str, dict[str, str | list[str]]] = {
        f"ForAllValues:{match}": {"dynamodb:LeadingKeys": list(partitions)},
        "Null": {"dynamodb:LeadingKeys": "false"},
    }
    if action in TRANSACTION_WRITES:
        conditions["ForAnyValue:StringEquals"] = {
            "dynamodb:EnclosingOperation": ["TransactWriteItems"],
        }
    function.add_to_role_policy(
        iam.PolicyStatement(actions=[action], resources=[table], conditions=conditions)
    )


def _evidence(
    function: lambda_.Function,
    foundation: FoundationStack,
    name: str,
    *,
    template_prefix: str | None = None,
    polling: bool = False,
) -> None:
    fiscal = foundation.buckets[StorageKind.FISCAL]
    journal = foundation.buckets[StorageKind.JOURNAL]
    _batch_storage(function, foundation, name)
    read_fiscal = {
        "read-api": ("signed/*", "authorized/*", "delivered/*"),
        "invoice-api": ("signed/*", "authorized/*", "delivered/*"),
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
        ADMISSION_SWEEPER: ("admissions/*",),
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
    if name == "invoice-api":
        read_journal = write_journal = (PILOT_ADMISSIONS,)
    if polling:
        read_fiscal = tuple(
            f"deliveries/PRODUCTION/*/*/{suffix}"
            for suffix in ("request.json", "*.attempt.json", "*.result.json", "*.blocked.json")
        )
        read_journal = write_journal = ("suppressions/*", "email-events/*")
    _allow(
        function,
        ("s3:GetObject", "s3:GetObjectVersionTagging") if polling else GET_OBJECT,
        [*map(fiscal.arn_for_objects, read_fiscal), *map(journal.arn_for_objects, read_journal)],
    )
    _allow(
        function,
        ("s3:PutObject",)
        if polling
        else CREATE_TAGGED_OBJECT
        if name in {"ride-generator", "template-publisher"}
        else PUT_OBJECT,
        [*map(fiscal.arn_for_objects, write_fiscal), *map(journal.arn_for_objects, write_journal)],
    )
    admissions = journal.arn_for_objects(
        PILOT_ADMISSIONS if name == "invoice-api" else "admissions/*"
    )
    if name in {"api", "invoice-api", "reconciler", ADMISSION_SWEEPER}:
        _allow(function, ("s3:PutObjectRetention",), [admissions])
    if name in {"reconciler", ADMISSION_SWEEPER}:
        _allow(function, ("s3:GetObjectRetention",), [admissions])
    if name == ADMISSION_SWEEPER:
        _allow(function, ("s3:DeleteObjectVersion",), [admissions])
        function.add_to_role_policy(
            iam.PolicyStatement(
                actions=["s3:ListBucketVersions"],
                resources=[journal.bucket_arn],
                conditions={"StringLike": {"s3:prefix": "admissions/*"}},
            )
        )
    if name == "admission-activator":
        _allow(function, ("s3:PutObjectVersionTagging",), [journal.arn_for_objects("admissions/*")])
    _list_for_missing_objects(function, fiscal, read_fiscal)
    _list_for_missing_objects(function, journal, read_journal)
    resources = [
        *([fiscal.bucket_arn] if read_fiscal or write_fiscal else []),
        *([journal.bucket_arn] if read_journal or write_journal else []),
    ]
    if name == BATCH_IMPORTER:
        resources.append(journal.bucket_arn)
    if name == "api":
        resources.append(foundation.buckets[StorageKind.STAGING].bucket_arn)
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


def _batch_storage(function: lambda_.Function, foundation: FoundationStack, name: str) -> None:
    journal = foundation.buckets[StorageKind.JOURNAL]
    manifests = journal.arn_for_objects("manifests/*")
    if name in {BATCH_IMPORTER, "issue-bulk", "delivery-worker", "api"}:
        _allow(function, ("s3:GetObjectVersion",), [manifests])
    if name == BATCH_IMPORTER:
        _allow(
            function,
            ("s3:GetObject", "s3:GetObjectVersionTagging"),
            [journal.arn_for_objects("admissions/*")],
        )
    if name in {"api", "reconciler"}:
        _allow(function, ("s3:GetObjectRetention", "s3:PutObjectRetention"), [manifests])
    if name == "api":
        staging = foundation.buckets[StorageKind.STAGING]
        _allow(
            function,
            ("s3:PutObject", "s3:GetObjectVersion"),
            [staging.arn_for_objects("staging/*")],
        )
        _allow(function, ("s3:PutObject",), [manifests])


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


def _custody(
    functions: dict[str, lambda_.Function],
    target: Stage2Target,
    issuer: str,
) -> None:
    foundation, fiscal = target.foundation, target.fiscal
    custody = functions["custody"]
    signer = functions["signer"]
    _invoke_signer(custody, signer)
    partition = (CUSTODY.format(fiscal=fiscal),)
    table = target.table.table_arn
    _partition_access(signer, table, GET, partition)
    bucket = foundation.buckets[StorageKind.CERTIFICATES]
    custody.add_environment("CERTIFICATE_BUCKET", bucket.bucket_name)
    key_id = foundation.certificate_key.key_arn
    custody.add_environment("CERTIFICATE_KEY", key_id)
    stack = Stack.of(custody)
    path = bucket.arn_for_objects(f"{fiscal}/{issuer}/*.p12")
    parameter_path = stack.format_arn(
        service="ssm",
        resource="parameter",
        resource_name=password_path(
            fiscal, issuer, "*", isolated=foundation.stack_name == DEV_CELCER_FOUNDATION
        ).lstrip("/"),
    )
    custody.add_to_role_policy(
        iam.PolicyStatement(
            actions=["s3:PutObject"],
            resources=[path],
            conditions={
                "StringEquals": {
                    "s3:if-none-match": "*",
                    "s3:x-amz-server-side-encryption-aws-kms-key-id": key_id,
                }
            },
        )
    )
    custody.add_to_role_policy(
        iam.PolicyStatement(
            actions=["ssm:PutParameter"],
            resources=[parameter_path],
            conditions={"StringEquals": {"ssm:Overwrite": "false"}},
        )
    )
    _encryption(custody, foundation, "s3", path)
    _encryption(custody, foundation, "ssm", parameter_path)


def _encryption(
    function: lambda_.Function, foundation: FoundationStack, service: str, path: str
) -> None:
    stack = Stack.of(function)
    action, context = (
        ("kms:Encrypt", "PARAMETER_ARN")
        if service == "ssm"
        else ("kms:GenerateDataKey", "aws:s3:arn")
    )
    function.add_to_role_policy(
        iam.PolicyStatement(
            actions=[action],
            resources=[foundation.certificate_key.key_arn],
            conditions={
                "StringEquals": {"kms:ViaService": f"{service}.{stack.region}.{stack.url_suffix}"},
                "StringLike": {f"kms:EncryptionContext:{context}": path},
            },
        )
    )
