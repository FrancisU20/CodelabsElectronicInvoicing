from aws_cdk import ArnFormat, CfnOutput, Duration, Stack
from aws_cdk import aws_apigatewayv2 as gateway
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_sns as sns
from constructs import Construct

from infra.m2m_events import monitor_m2m
from infra.stage2_settings import MANAGED_DEV_CLIENT, Stage2Settings
from invoicing.handlers.m2m_route import (
    BATCH_UPLOADS,
    BATCHES,
    DELIVERY_CAPACITY,
    FEED,
    READ,
    SERIES,
    WRITE,
)

API_ROUTES = {
    "POST /v1/issuers/{issuerId}/invoices": WRITE,
    "GET /v1/documents/{documentId}": READ,
    "POST /v1/documents/{documentId}/download-urls": READ,
    f"GET /v1/issuers/{{issuerId}}/{DELIVERY_CAPACITY}": READ,
    "GET /v1/issuers/{issuerId}/changes": FEED,
    "GET /v1/issuers/{issuerId}/snapshot": FEED,
    "POST /v1/issuers/{issuerId}/series/{seriesId}/gap-resolutions": SERIES,
    "POST /v1/issuers/{issuerId}/credit-notes": WRITE,
    "POST /v1/issuers/{issuerId}/debit-notes": WRITE,
    "POST /v1/issuers/{issuerId}/purchase-settlements": WRITE,
    "POST /v1/issuers/{issuerId}/waybills": WRITE,
    "POST /v1/issuers/{issuerId}/withholding-certificates": WRITE,
    "POST /v1/documents/{documentId}/deliveries": WRITE,
    "POST /v1/documents/{documentId}/cancellation-requests": WRITE,
    "POST /v1/documents/{documentId}/corrections": WRITE,
    f"POST /v1/issuers/{{issuerId}}/{BATCH_UPLOADS}": WRITE,
    f"POST /v1/issuers/{{issuerId}}/{BATCHES}": WRITE,
    f"GET /v1/{BATCHES}/{{batchId}}": READ,
    f"GET /v1/{BATCHES}/{{batchId}}/items": READ,
}
BREVO_ROUTE = "POST /webhooks/brevo"
RESOURCE_SERVER = "invoicing"


def create_pilot_api(
    scope: Construct,
    function: lambda_.Function,
    mail_events: lambda_.Function,
    *,
    environment: str,
    settings: Stage2Settings,
    alarm_topic: sns.ITopic,
) -> str | None:
    pool, audiences, managed_client = _identity(scope, environment, settings, alarm_topic)
    api = gateway.CfnApi(scope, "PilotApi", protocol_type="HTTP", name=f"invoicing-{environment}")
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
    _default_stage(scope, api)
    api_target = _target(scope, api, "Application", function, "/*/*/v1/*")
    webhook_target = _target(scope, api, "Webhook", mail_events, "/*/POST/webhooks/brevo")
    tuple(
        gateway.CfnRoute(
            scope,
            f"PilotRoute{index}",
            api_id=api.ref,
            route_key=route,
            authorization_type="JWT",
            authorizer_id=authorizer.ref,
            authorization_scopes=[permission],
            target=f"integrations/{api_target.ref}",
        )
        for index, (route, permission) in enumerate(API_ROUTES.items())
    )
    gateway.CfnRoute(
        scope,
        "BrevoWebhook",
        api_id=api.ref,
        route_key=BREVO_ROUTE,
        authorization_type="NONE",
        target=f"integrations/{webhook_target.ref}",
    )
    CfnOutput(scope, "InvoicingApiUrl", value=api.attr_api_endpoint)
    CfnOutput(scope, "PilotUserPoolId", value=pool.user_pool_id)
    return managed_client


def _identity(
    scope: Construct, environment: str, settings: Stage2Settings, alarm_topic: sns.ITopic
) -> tuple[cognito.UserPool, tuple[str, ...], str | None]:
    pool = cognito.UserPool(scope, "MachineIdentity", self_sign_up_enabled=False)
    scopes = [
        cognito.ResourceServerScope(
            scope_name=scope_name.split("/")[1], scope_description=scope_name
        )
        for scope_name in (READ, WRITE, FEED, SERIES)
    ]
    resource = pool.add_resource_server(
        "InvoicingScopes", identifier=RESOURCE_SERVER, scopes=scopes
    )
    audiences = settings.audiences(environment)
    if environment != "dev":
        if MANAGED_DEV_CLIENT in audiences:
            raise ValueError("The managed M2M client is only available in dev")
        return pool, audiences, None
    managed_client = None
    if MANAGED_DEV_CLIENT in audiences:
        client = pool.add_client(
            "DevConnector",
            generate_secret=True,
            access_token_validity=Duration.hours(4),
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(client_credentials=True),
                scopes=[cognito.OAuthScope.resource_server(resource, item) for item in scopes],
            ),
        )
        managed_client = client.user_pool_client_id
        audiences = tuple(
            managed_client if item == MANAGED_DEV_CLIENT else item for item in audiences
        )
        CfnOutput(scope, "PilotClientId", value=managed_client)
    stack = Stack.of(scope)
    domain = pool.add_domain(
        "DevIssuerDomain",
        cognito_domain=cognito.CognitoDomainOptions(
            domain_prefix=f"invoicing-dev-{stack.account}-{stack.region}"
        ),
    )
    CfnOutput(scope, "DevTokenEndpoint", value=domain.base_url() + "/oauth2/token")
    monitor_m2m(
        scope,
        pool.user_pool_id,
        audiences,
        settings.management_trail,
        threshold=settings.token_alarm_threshold,
        alarm_topic=alarm_topic,
    )
    return pool, audiences, managed_client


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


def _default_stage(scope: Construct, api: gateway.CfnApi) -> None:
    group = logs.LogGroup(scope, "ApiAccessLog", retention=logs.RetentionDays.ONE_WEEK)
    gateway.CfnStage(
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
