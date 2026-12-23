from aws_cdk import ArnFormat, CfnOutput, Duration, Stack
from aws_cdk import aws_apigatewayv2 as gateway
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from constructs import Construct

from infra.m2m_events import monitor_m2m
from infra.management_trail import ManagementTrail
from infra.stage2_settings import (
    DISABLED_CERTIFICATION,
    MANAGED_CERTIFICATION_CLIENT,
    MANAGED_DEV_CLIENT,
)
from infra.stage2_target import Stage2Target
from invoicing.application.restore.switch_package import INVOICE_CLIENT, INVOICE_SERIES
from invoicing.handlers.custody_handler import ADMIN, ROUTES
from invoicing.handlers.m2m_route import (
    BATCH_UPLOADS,
    BATCHES,
    DELIVERY_CAPACITY,
    FEED,
    READ,
    SERIES,
    WRITE,
)

ROUTE_BINDINGS = {
    "PilotRoute0": ("POST /v1/issuers/{issuerId}/invoices", WRITE),
    "PilotRoute1": ("GET /v1/documents/{documentId}", READ),
    "PilotRoute2": ("POST /v1/documents/{documentId}/download-urls", READ),
    "PilotRoute3": (f"GET /v1/issuers/{{issuerId}}/{DELIVERY_CAPACITY}", READ),
    "PilotRoute4": ("GET /v1/issuers/{issuerId}/changes", FEED),
    "PilotRoute5": ("GET /v1/issuers/{issuerId}/snapshot", FEED),
    "PilotRoute6": ("POST /v1/issuers/{issuerId}/series/{seriesId}/gap-resolutions", SERIES),
    "PilotRoute7": ("POST /v1/issuers/{issuerId}/credit-notes", WRITE),
    "PilotRoute8": ("POST /v1/documents/{documentId}/deliveries", WRITE),
    "PilotRoute9": ("POST /v1/documents/{documentId}/cancellation-requests", WRITE),
    "PilotRoute10": ("POST /v1/documents/{documentId}/corrections", WRITE),
    "PilotRoute11": ("POST /v1/issuers/{issuerId}/debit-notes", WRITE),
    "PilotRoute12": ("POST /v1/issuers/{issuerId}/purchase-settlements", WRITE),
    "PilotRoute13": ("POST /v1/issuers/{issuerId}/waybills", WRITE),
    "PilotRoute14": ("POST /v1/issuers/{issuerId}/withholding-certificates", WRITE),
    "PilotRoute15": (f"POST /v1/issuers/{{issuerId}}/{BATCH_UPLOADS}", WRITE),
    "PilotRoute16": (f"POST /v1/issuers/{{issuerId}}/{BATCHES}", WRITE),
    "PilotRoute17": (f"GET /v1/{BATCHES}/{{batchId}}", READ),
    "PilotRoute18": (f"GET /v1/{BATCHES}/{{batchId}}/items", READ),
}
INVOICE_ROUTES = frozenset(
    {
        "POST /v1/issuers/{issuerId}/invoices",
        "POST /v1/issuers/{issuerId}/credit-notes",
        "POST /v1/issuers/{issuerId}/debit-notes",
        "POST /v1/issuers/{issuerId}/purchase-settlements",
        "POST /v1/issuers/{issuerId}/waybills",
        "POST /v1/issuers/{issuerId}/withholding-certificates",
        f"POST /v1/issuers/{{issuerId}}/{BATCHES}",
        "POST /v1/documents/{documentId}/corrections",
        "POST /v1/documents/{documentId}/deliveries",
        "POST /v1/documents/{documentId}/cancellation-requests",
    }
)
CERTIFICATION_ROUTES = frozenset(
    {
        "POST /v1/issuers/{issuerId}/invoices",
        "GET /v1/documents/{documentId}",
        "POST /v1/documents/{documentId}/corrections",
        "POST /v1/issuers/{issuerId}/credit-notes",
        "POST /v1/issuers/{issuerId}/debit-notes",
        "POST /v1/issuers/{issuerId}/purchase-settlements",
        "POST /v1/issuers/{issuerId}/waybills",
        "POST /v1/issuers/{issuerId}/withholding-certificates",
    }
)
API_ROUTES = dict(ROUTE_BINDINGS.values())
BREVO_ROUTE = "POST /webhooks/brevo"
RESOURCE_SERVER = "invoicing"


def create_pilot_api(
    scope: Construct,
    function: lambda_.Function,
    mail_events: lambda_.Function | None,
    *,
    target: Stage2Target,
    custody: lambda_.Function | None = None,
) -> tuple[str, str | None]:
    pool, audiences, managed_client = _identity(scope, target, custody is not None)
    api = gateway.CfnApi(scope, "PilotApi", protocol_type="HTTP", name=f"invoicing-{target.name}")
    CfnOutput(scope, "InvoicingApiUrl", value=api.attr_api_endpoint)
    CfnOutput(scope, "PilotUserPoolId", value=pool.user_pool_id)
    if target.name == "certification" and audiences == DISABLED_CERTIFICATION:
        return api.ref, None
    authorizer = gateway.CfnAuthorizer(
        scope,
        "M2mJwt",
        api_id=api.ref,
        authorizer_type="JWT",
        identity_source=["$request.header.Authorization"],
        name="M2mJwt",
        jwt_configuration=gateway.CfnAuthorizer.JWTConfigurationProperty(
            audience=list(audiences),
            issuer=pool.user_pool_provider_url,
        ),
    )
    _custom_domain(scope, _default_stage(scope, api), target)
    series = target.production_pilot.invoice_series if target.production_pilot else None
    if series and managed_client:
        function.add_environment(INVOICE_SERIES, series)
        function.add_environment(INVOICE_CLIENT, managed_client)
    _routes(
        api,
        authorizer,
        function,
        {
            name: binding
            for name, binding in ROUTE_BINDINGS.items()
            if (not target.pilot or binding[0] in CERTIFICATION_ROUTES)
            and (
                not target.production_pilot
                or binding[1] in (READ, FEED)
                or (series and binding[0] in INVOICE_ROUTES)
            )
        },
    )
    if custody is not None:
        _routes(api, authorizer, custody, ROUTES, name="Custody")
    if not target.pilot and not target.celcer:
        if mail_events is None:
            raise ValueError("Missing mail events function")
        _webhook(scope, api, mail_events)
    return api.ref, managed_client


def _routes(
    api: gateway.CfnApi,
    authorizer: gateway.CfnAuthorizer,
    function: lambda_.Function,
    bindings: dict[str, tuple[str, str]],
    *,
    name: str = "Application",
) -> None:
    scope = Stack.of(api)
    api_target = _target(scope, api, name, function, "/*/*/v1/*")
    tuple(
        gateway.CfnRoute(
            scope,
            logical_id,
            api_id=api.ref,
            route_key=route,
            authorization_type="JWT",
            authorizer_id=authorizer.ref,
            authorization_scopes=[permission],
            target=f"integrations/{api_target.ref}",
        )
        for logical_id, (route, permission) in bindings.items()
    )


def _webhook(scope: Construct, api: gateway.CfnApi, mail_events: lambda_.Function) -> None:
    webhook_target = _target(scope, api, "Webhook", mail_events, "/*/POST/webhooks/brevo")
    gateway.CfnRoute(
        scope,
        "BrevoWebhook",
        api_id=api.ref,
        route_key=BREVO_ROUTE,
        authorization_type="NONE",
        target=f"integrations/{webhook_target.ref}",
    )


def _identity(
    scope: Construct, target: Stage2Target, custody: bool
) -> tuple[cognito.UserPool, tuple[str, ...], str | None]:
    environment, settings = target.name, target.settings
    pool = cognito.UserPool(scope, "MachineIdentity", self_sign_up_enabled=False)
    permissions: tuple[str, ...] = (READ, WRITE) if target.pilot else (READ, WRITE, FEED, SERIES)
    if target.production_pilot:
        permissions = (
            (READ, FEED, WRITE) if target.production_pilot.invoice_series else (READ, FEED)
        )
    scopes = [
        cognito.ResourceServerScope(
            scope_name=scope_name.split("/")[1], scope_description=scope_name
        )
        for scope_name in permissions
    ]
    extra = (
        [cognito.ResourceServerScope(scope_name=ADMIN.split("/")[1], scope_description=ADMIN)]
        if custody
        else []
    )
    resource = pool.add_resource_server(
        "InvoicingScopes", identifier=RESOURCE_SERVER, scopes=[*scopes, *extra]
    )
    audiences = settings.audiences(environment)
    if environment != "dev" and not target.interactive:
        if MANAGED_DEV_CLIENT in audiences:
            raise ValueError("The managed M2M client is only available in dev")
        return pool, audiences, None
    audiences, managed_client = _connector(target, pool, resource, scopes)
    if custody:
        audiences += (_machine_client(pool, resource, extra, "CustodyAdministration"),)
    if managed_client is not None:
        CfnOutput(scope, "PilotClientId", value=managed_client)
    prefix = (
        "Production" if target.production_pilot else ("Certification" if target.pilot else "Dev")
    )
    stack = Stack.of(scope)
    domain = pool.add_domain(
        f"{prefix}IssuerDomain",
        cognito_domain=cognito.CognitoDomainOptions(
            domain_prefix=f"invoicing-{environment}-{stack.account}-{stack.region}"
        ),
    )
    CfnOutput(scope, f"{prefix}TokenEndpoint", value=domain.base_url() + "/oauth2/token")
    if environment == "dev" or target.celcer or target.production_pilot:
        monitor_m2m(
            scope,
            pool.user_pool_id,
            audiences,
            ManagementTrail.EXISTING if target.production_pilot else settings.management_trail,
            deployment=environment,
        )
    return pool, audiences, managed_client


def _connector(
    target: Stage2Target,
    pool: cognito.UserPool,
    resource: cognito.UserPoolResourceServer,
    scopes: list[cognito.ResourceServerScope],
) -> tuple[tuple[str, ...], str | None]:
    if target.production_pilot:
        connector = _machine_client(pool, resource, scopes, "ProductionConnector")
        return (connector,), connector
    audiences = target.settings.audiences(target.name)
    marker = MANAGED_CERTIFICATION_CLIENT if target.pilot else MANAGED_DEV_CLIENT
    prefix = "Certification" if target.pilot else "Dev"
    if marker not in audiences:
        return audiences, None

    managed_client = _machine_client(pool, resource, scopes, f"{prefix}Connector")
    audiences = tuple(managed_client if audience == marker else audience for audience in audiences)
    return audiences, managed_client


def _target(
    scope: Construct, api: gateway.CfnApi, name: str, function: lambda_.Function, source_suffix: str
) -> gateway.CfnIntegration:
    stack = Stack.of(scope)
    function.add_permission(
        f"{name}HttpApi",
        principal=iam.ServicePrincipal("apigateway.amazonaws.com"),
        source_arn=stack.format_arn(
            service="execute-api",
            resource=api.ref,
            resource_name=source_suffix.lstrip("/"),
            arn_format=ArnFormat.SLASH_RESOURCE_NAME,
        ),
    )
    return gateway.CfnIntegration(
        scope,
        f"{name}Integration",
        api_id=api.ref,
        integration_type="AWS_PROXY",
        integration_uri=function.function_arn,
        payload_format_version="2.0",
    )


def _default_stage(scope: Construct, api: gateway.CfnApi) -> gateway.CfnStage:
    group = logs.LogGroup(scope, "ApiAccessLog", retention=logs.RetentionDays.ONE_WEEK)
    return gateway.CfnStage(
        scope,
        "DefaultHttpStage",
        api_id=api.ref,
        stage_name="$default",
        auto_deploy=True,
        access_log_settings=gateway.CfnStage.AccessLogSettingsProperty(
            destination_arn=group.log_group_arn,
            format='{"requestId":"$context.requestId","route":"$context.routeKey",'
            '"status":"$context.status","latency":"$context.responseLatency"}',
        ),
    )


def _custom_domain(scope: Construct, api_stage: gateway.CfnStage, target: Stage2Target) -> None:
    domain = target.settings.api_domain if target.production_pilot else None
    if domain is None:
        return
    stack = Stack.of(scope)
    if not domain.belongs_to(stack.account, stack.region):
        raise ValueError("The API certificate belongs to another account or region")
    entry = gateway.CfnDomainName(
        scope,
        "ApiDomain",
        domain_name=domain.name,
        domain_name_configurations=[
            gateway.CfnDomainName.DomainNameConfigurationProperty(
                certificate_arn=domain.certificate,
                endpoint_type="REGIONAL",
                security_policy="TLS_1_2",
            )
        ],
    )
    mapping = gateway.CfnApiMapping(
        scope,
        "ApiDomainMapping",
        api_id=api_stage.api_id,
        domain_name=entry.ref,
        stage=api_stage.ref,
    )
    mapping.add_dependency(api_stage)
    CfnOutput(scope, "ApiDomainTarget", value=entry.attr_regional_domain_name)
    CfnOutput(scope, "ApiDomainZone", value=entry.attr_regional_hosted_zone_id)


def _machine_client(
    pool: cognito.UserPool,
    resource: cognito.UserPoolResourceServer,
    scopes: list[cognito.ResourceServerScope],
    name: str,
) -> str:
    client = pool.add_client(
        name,
        generate_secret=True,
        access_token_validity=Duration.hours(4),
        o_auth=cognito.OAuthSettings(
            flows=cognito.OAuthFlows(client_credentials=True),
            scopes=[
                cognito.OAuthScope.resource_server(resource, permission) for permission in scopes
            ],
        ),
    )
    return client.user_pool_client_id
