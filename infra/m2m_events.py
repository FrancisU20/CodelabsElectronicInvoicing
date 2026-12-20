from aws_cdk import ArnFormat, Duration, RemovalPolicy, Stack
from aws_cdk import aws_cloudtrail as cloudtrail
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_cloudwatch_actions as actions
from aws_cdk import aws_events as events
from aws_cdk import aws_iam as iam
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sns as sns
from constructs import Construct

from infra.deployment_names import storage_name
from infra.management_trail import ManagementTrail
from invoicing.composition.metrics import METRIC_NAMESPACE

ISSUED = "M2mTokensIssued"
CLOUDTRAIL_STATE = "ENABLED_WITH_ALL_CLOUDTRAIL_MANAGEMENT_EVENTS"


def token_event_pattern(
    pool_id: str, clients: tuple[str, ...], *, basic: bool = False
) -> dict[str, object]:
    request_client = [{"exists": False}] if basic else list(clients)
    return {
        "source": ["aws.cognito-idp"],
        "detail-type": ["AWS Service Event via CloudTrail"],
        "detail": {
            "eventSource": ["cognito-idp.amazonaws.com"],
            "eventName": ["Token_POST"],
            "additionalEventData": {
                "userPoolId": [pool_id],
                "requestParameters": {
                    "grant_type": ["client_credentials"],
                    "client_id": request_client,
                },
                "responseParameters": {"status": [200]},
                **({"clientId": list(clients)} if basic else {}),
            },
        },
    }


def monitor_m2m(
    scope: Construct,
    pool_id: str,
    clients: tuple[str, ...],
    mode: ManagementTrail,
    *,
    threshold: int,
    alarm_topic: sns.ITopic,
    deployment: str = "dev",
) -> None:
    if mode is ManagementTrail.CREATE:
        create_management_trail(scope)
    group = logs.LogGroup(
        scope,
        "TokenEvents",
        retention=logs.RetentionDays.ONE_WEEK,
        log_group_name=f"/aws/events/invoicing-{deployment}-m2m",
    )
    group.add_to_resource_policy(_event_log_policy(group))
    _token_rule(scope, group, token_event_pattern(pool_id, clients))
    _token_rule(scope, group, token_event_pattern(pool_id, clients, basic=True), basic=True)
    logs.CfnMetricFilter(
        scope,
        "TokenMetric",
        log_group_name=group.log_group_name,
        filter_pattern='{ $.ClientId = "*" }',
        metric_transformations=[
            logs.CfnMetricFilter.MetricTransformationProperty(
                metric_name=ISSUED,
                metric_namespace=METRIC_NAMESPACE,
                metric_value="1",
                dimensions=[
                    logs.CfnMetricFilter.DimensionProperty(key="ClientId", value="$.ClientId")
                ],
            )
        ],
    )
    action = actions.SnsAction(alarm_topic)
    tuple(
        map(
            lambda alarm: alarm.add_alarm_action(action),
            (_alarm(scope, index, client, threshold) for index, client in enumerate(clients)),
        )
    )


def _token_rule(
    scope: Construct, group: logs.ILogGroup, pattern: dict[str, object], *, basic: bool = False
) -> None:
    rule = events.CfnRule(
        scope,
        "M2mBasicEvents" if basic else "M2mEvents",
        state=CLOUDTRAIL_STATE,
        event_pattern=pattern,
        targets=[
            events.CfnRule.TargetProperty(
                arn=group.log_group_arn,
                id="LogIssuedTokens",
                input_transformer=events.CfnRule.InputTransformerProperty(
                    input_paths_map={
                        "client": (
                            "$.detail.additionalEventData.clientId"
                            if basic
                            else "$.detail.additionalEventData.requestParameters.client_id[0]"
                        ),
                        "timestamp": "$.time",
                    },
                    input_template=r'{"timestamp":<timestamp>,"message":"{\"ClientId\":\"<client>\"}"}',
                ),
            )
        ],
    )
    rule.node.add_dependency(group)


def _alarm(scope: Construct, index: int, client: str, threshold: int) -> cloudwatch.Alarm:
    return cloudwatch.Alarm(
        scope,
        f"M2mClient{index}",
        evaluation_periods=1,
        threshold=threshold,
        treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        metric=cloudwatch.Metric(
            namespace=METRIC_NAMESPACE,
            metric_name=ISSUED,
            dimensions_map={"ClientId": client},
            statistic="Sum",
            period=Duration.hours(1),
        ),
    )


def create_management_trail(scope: Construct) -> None:
    stack = Stack.of(scope)
    bucket = s3.Bucket(
        scope,
        "ManagementEvents",
        bucket_name=storage_name("dev", "management-trail", stack.account, stack.region),
        encryption=s3.BucketEncryption.S3_MANAGED,
        block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
        enforce_ssl=True,
        lifecycle_rules=[s3.LifecycleRule(expiration=Duration.days(30))],
        removal_policy=RemovalPolicy.RETAIN,
    )
    cloudtrail.Trail(
        scope,
        "ManagementTrail",
        bucket=bucket,
        is_multi_region_trail=False,
        include_global_service_events=False,
        management_events=cloudtrail.ReadWriteType.ALL,
    )


def _event_log_policy(group: logs.ILogGroup) -> iam.PolicyStatement:
    return iam.PolicyStatement(
        principals=[
            iam.ServicePrincipal("events.amazonaws.com"),
            iam.ServicePrincipal("delivery.logs.amazonaws.com"),
        ],
        actions=["logs:CreateLogStream", "logs:PutLogEvents"],
        resources=[
            Stack.of(group).format_arn(
                service="logs",
                resource="log-group",
                resource_name=f"{group.log_group_name}:*",
                arn_format=ArnFormat.COLON_RESOURCE_NAME,
            )
        ],
    )
