from collections.abc import Mapping

from aws_cdk import Duration
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_cloudwatch_actions as actions
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_sns as sns
from constructs import Construct

from infra.stage2_functions import ADMISSION_SWEEPER
from invoicing.application.admission.source_payload import SOURCE_PAYLOAD_UNAVAILABLE
from invoicing.application.delivery.brevo_poll import FAILED, HEALTHY
from invoicing.application.delivery.brevo_reconciliation import BREVO_RECONCILE_SUCCEEDED
from invoicing.application.delivery.mail_reputation import ISSUER_EMAIL_SUSPENDED
from invoicing.application.reconcile_failure import FAILURE_METRIC, SWEEP_FAILURE
from invoicing.application.reconciliation_round import POSITION_DEFERRED
from invoicing.composition.dev_celcer import DEV_CELCER
from invoicing.composition.metrics import METRIC_NAMESPACE
from invoicing.ports.services.brevo_balance_unavailable import BrevoBalanceUnavailable

STAGING_WARNING_BYTES = 1024**3
STATE_ALARMS = (
    SOURCE_PAYLOAD_UNAVAILABLE,
    "AdmissionPendingOverdue",
    "CommittedAdmissionOverdue",
    "ExpiredIntent",
    "ReconcileOverdue",
    "GAP_DECISION_REQUIRED",
    "CONFLICT",
    "SoapLimiterSaturated",
    "CertificateNotActive",
    "SigningBlocked",
)
EMAIL_ALARMS = (
    "UNCERTAIN",
    "DEFERRED_QUOTA",
    ISSUER_EMAIL_SUSPENDED,
    BrevoBalanceUnavailable.INVALID,
)


def create_alarms(
    scope: Construct,
    deployment: str,
    functions: Mapping[str, lambda_.Function],
    alarm_topic: sns.ITopic,
    *,
    brevo_capacity: int,
    pilot: bool,
) -> None:
    celcer_mail = deployment == DEV_CELCER and "email-events-ingress" in functions
    alarms = (
        _feed_conflicts(scope, deployment),
        _alarm(scope, POSITION_DEFERRED, _metric(deployment, POSITION_DEFERRED), 1, periods=3),
        *(_alarm(scope, metric, _metric(deployment, metric), 1) for metric in STATE_ALARMS),
        _alarm(
            scope,
            FAILURE_METRIC,
            _metric(deployment, FAILURE_METRIC).with_(period=Duration.minutes(5)),
            1,
        ),
        _alarm(
            scope,
            SWEEP_FAILURE,
            _metric(deployment, SWEEP_FAILURE).with_(period=Duration.days(1)),
            1,
        ),
        _alarm(
            scope,
            "AdmissionSweepErrors",
            functions[ADMISSION_SWEEPER].metric_errors(statistic="Sum", period=Duration.days(1)),
            1,
        ),
        *_email_alarms(scope, deployment, brevo_capacity),
        *(
            (
                _freshness(scope, deployment, "BrevoEventsOverdue", HEALTHY, Duration.minutes(5)),
                _alarm(scope, FAILED, _metric(deployment, FAILED), 1),
            )
            if pilot and "brevo-reconciler" in functions
            else ()
        ),
        *(
            (
                _alarm(scope, metric, _metric(deployment, metric), 1)
                for metric in ("UNCERTAIN", "DEFERRED_QUOTA", ISSUER_EMAIL_SUSPENDED)
            )
            if celcer_mail
            else ()
        ),
        *_function_alarms(scope, deployment, functions),
        *(
            (
                _alarm(
                    scope,
                    "CertificateExpiring",
                    _metric(deployment, "CertificateExpiring").with_(period=Duration.minutes(5)),
                    1,
                ),
                _freshness(
                    scope,
                    deployment,
                    "CustodyMonitorOverdue",
                    "CustodyMonitorSucceeded",
                    Duration.minutes(5),
                ),
            )
            if "custody" in functions
            else ()
        ),
        *(
            (
                _freshness(
                    scope,
                    deployment,
                    "BrevoReconciliationOverdue",
                    BREVO_RECONCILE_SUCCEEDED,
                    Duration.hours(1),
                ),
            )
            if brevo_capacity > 0 and "brevo-reconciler" in functions
            else ()
        ),
        *(
            _ses_reputation(scope)
            if celcer_mail or deployment not in {"certification", DEV_CELCER}
            else ()
        ),
    )
    action = actions.SnsAction(alarm_topic)
    tuple(map(lambda alarm: alarm.add_alarm_action(action), alarms))


def _email_alarms(scope: Construct, deployment: str, brevo_capacity: int) -> tuple[cw.Alarm, ...]:
    if deployment == DEV_CELCER:
        return ()
    levels = () if deployment == "dev" and brevo_capacity == 0 else (50, 20, 5)
    return (
        *(_alarm(scope, metric, _metric(deployment, metric), 1) for metric in EMAIL_ALARMS),
        *(_credits(scope, deployment, level) for level in levels),
        _alarm(
            scope, "EmailControlClosed", _metric(deployment, "EmailControlClosed"), 1, periods=30
        ),
    )


def _feed_conflicts(scope: Construct, deployment: str) -> cw.Alarm:
    conflicts = "FeedWriteConflict"
    pressure = cw.MathExpression(
        expression=(
            "IF((FILL(conflicts, 0) >= 10) AND (FILL(conflicts, 0) > 0.1 * FILL(writes, 0)), 1, 0)"
        ),
        using_metrics={
            "conflicts": _metric(deployment, conflicts),
            "writes": _metric(deployment, "FeedWrite"),
        },
        period=Duration.minutes(5),
    )
    return _alarm(scope, conflicts, pressure, 1, periods=3)


def monitor_staging(scope: Construct, bucket: str, topic: sns.ITopic) -> None:
    usage = cw.Metric(
        namespace="AWS/S3",
        metric_name="BucketSizeBytes",
        dimensions_map={"BucketName": bucket, "StorageType": "StandardStorage"},
        statistic="Average",
        period=Duration.days(1),
    )
    _alarm(scope, "StagingSize", usage, STAGING_WARNING_BYTES).add_alarm_action(
        actions.SnsAction(topic)
    )


def _throttle_alarms(
    scope: Construct, deployment: str, functions: Mapping[str, lambda_.Function]
) -> tuple[cw.Alarm, ...]:
    if deployment == DEV_CELCER:
        regional = lambda_.Function.metric_all_throttles(
            statistic="Sum", period=Duration.minutes(5)
        )
        return (_alarm(scope, "RegionalLambdaThrottles", regional, 1),)
    return tuple(
        _alarm(scope, f"{name}Throttled", function.metric_throttles(statistic="Sum"), 1)
        for name, function in functions.items()
    )


def _function_alarms(
    scope: Construct, deployment: str, functions: Mapping[str, lambda_.Function]
) -> tuple[cw.Alarm, ...]:
    return (
        *_throttle_alarms(scope, deployment, functions),
        _alarm(
            scope,
            "ReconcilerAsyncEventAge",
            functions["reconciler"].metric(
                "AsyncEventAge",
                statistic="Maximum",
                period=Duration.minutes(1),
            ),
            Duration.seconds(60).to_milliseconds(),
            periods=2,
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
            if name in functions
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
    metric: cw.IMetric,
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


def _freshness(
    scope: Construct, deployment: str, name: str, metric: str, period: Duration
) -> cw.Alarm:
    return cw.Alarm(
        scope,
        name,
        metric=_metric(deployment, metric).with_(period=period),
        threshold=1,
        evaluation_periods=3,
        datapoints_to_alarm=3,
        comparison_operator=cw.ComparisonOperator.LESS_THAN_THRESHOLD,
        treat_missing_data=cw.TreatMissingData.BREACHING,
    )
