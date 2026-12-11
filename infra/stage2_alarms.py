from collections.abc import Mapping

from aws_cdk import Duration
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_cloudwatch_actions as actions
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_sns as sns
from constructs import Construct

from invoicing.composition.metrics import METRIC_NAMESPACE

STATE_ALARMS = (
    "AdmissionPendingOverdue",
    "CommittedAdmissionOverdue",
    "ExpiredIntent",
    "ReconcileOverdue",
    "GAP_DECISION_REQUIRED",
    "CONFLICT",
    "SoapLimiterSaturated",
    "CertificateNotActive",
    "SigningBlocked",
    "UNCERTAIN",
    "DEFERRED_QUOTA",
    "FeedWriteConflict",
)


def create_alarms(
    scope: Construct,
    deployment: str,
    functions: Mapping[str, lambda_.Function],
    alarm_topic: sns.ITopic,
) -> None:
    alarms = (
        *(_alarm(scope, metric, _metric(deployment, metric), 1) for metric in STATE_ALARMS),
        *(_credits(scope, deployment, level) for level in (50, 20, 5)),
        _alarm(
            scope, "EmailControlClosed", _metric(deployment, "EmailControlClosed"), 1, periods=30
        ),
        *_function_alarms(scope, functions),
        *(_ses_reputation(scope) if deployment != "certification" else ()),
    )
    action = actions.SnsAction(alarm_topic)
    tuple(map(lambda alarm: alarm.add_alarm_action(action), alarms))


def _function_alarms(
    scope: Construct, functions: Mapping[str, lambda_.Function]
) -> tuple[cw.Alarm, ...]:
    return (
        *(
            _alarm(scope, f"{name}Throttled", function.metric_throttles(statistic="Sum"), 1)
            for name, function in functions.items()
            if name != "reconciler"
        ),
        _alarm(
            scope,
            "ReconcilerAsyncEventAge",
            functions["reconciler"].metric(
                "AsyncEventAge",
                statistic="Maximum",
                period=Duration.minutes(1),
            ),
            Duration.seconds(300).to_milliseconds(),
            comparison=cw.ComparisonOperator.GREATER_THAN_THRESHOLD,
        ),
        *(
            _alarm(
                scope,
                f"{name}Errors",
                functions[name].metric_errors(statistic="Sum", period=Duration.minutes(5)),
                1,
            )
            for name in ("api", "email-events-ingress")
        ),
    )


def _metric(deployment: str, metric: str, *, statistic: str = "Sum") -> cw.Metric:
    return cw.Metric(
        namespace=METRIC_NAMESPACE,
        metric_name=metric,
        dimensions_map={"Environment": deployment},
        statistic=statistic,
        period=Duration.minutes(1),
    )


def _alarm(
    scope: Construct,
    name: str,
    metric: cw.Metric,
    threshold: float,
    *,
    periods: int = 1,
    comparison: cw.ComparisonOperator = cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
) -> cw.Alarm:
    return cw.Alarm(
        scope,
        name,
        metric=metric,
        threshold=threshold,
        evaluation_periods=periods,
        comparison_operator=comparison,
        treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
    )


def _credits(scope: Construct, deployment: str, level: int) -> cw.Alarm:
    return cw.Alarm(
        scope,
        f"BrevoCredits{level}",
        metric=_metric(deployment, "BrevoCreditPercent", statistic="Minimum"),
        threshold=level,
        evaluation_periods=1,
        treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
        comparison_operator=cw.ComparisonOperator.LESS_THAN_OR_EQUAL_TO_THRESHOLD,
    )


def _ses_reputation(scope: Construct) -> tuple[cw.Alarm, ...]:
    return tuple(
        _alarm(
            scope,
            f"Ses{label}{suffix}",
            cw.Metric(
                namespace="AWS/SES",
                metric_name=f"Reputation.{label}Rate",
                statistic="Maximum",
                period=Duration.minutes(5),
            ),
            threshold,
        )
        for label, suffix, threshold in (
            ("Bounce", "Warning", 0.04),
            ("Bounce", "Critical", 0.08),
            ("Complaint", "Warning", 0.0008),
            ("Complaint", "Critical", 0.004),
        )
    )
