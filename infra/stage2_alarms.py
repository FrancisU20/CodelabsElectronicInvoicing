from collections.abc import Mapping

from aws_cdk import Duration
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_cloudwatch_actions as actions
from aws_cdk import aws_lambda as lambda_
from constructs import Construct

from infra.alarm_texts import ALARM_TEXTS
from infra.stage2_queues import QUEUE_NAMES
from invoicing.application.admission.source_payload import SOURCE_PAYLOAD_UNAVAILABLE
from invoicing.application.authorization.authorization_schedule import RECONCILE_OVERDUE
from invoicing.application.delivery.brevo_credit_ledger import CREDIT_PERCENT
from invoicing.application.delivery.brevo_poll import FAILED, HEALTHY
from invoicing.application.delivery.mail_reputation import ISSUER_EMAIL_SUSPENDED
from invoicing.application.reconcile_failure import FAILURE_METRIC
from invoicing.application.signing.custody_watch import EXPIRING
from invoicing.application.signing.sign_invoice import SIGNING_BLOCKED_METRIC
from invoicing.composition.metrics import METRIC_NAMESPACE
from invoicing.domain.states.fiscal_status import FiscalStatus

WINDOW = Duration.minutes(5)
MAIL_EVENTS = "email-events-ingress"
BREVO_WORKER = "brevo-reconciler"
SIGNAL_GROUPS: Mapping[str, tuple[str, ...]] = {
    "InvoiceRejected": (FiscalStatus.RETURNED, FiscalStatus.NOT_AUTHORIZED),
    "InvoiceStuck": (
        "AdmissionPendingOverdue",
        "CommittedAdmissionOverdue",
        "ExpiredIntent",
        RECONCILE_OVERDUE,
        FAILURE_METRIC,
    ),
    "DecisionRequired": (
        FiscalStatus.CONFLICT,
        FiscalStatus.GAP_DECISION_REQUIRED,
        SOURCE_PAYLOAD_UNAVAILABLE,
    ),
    "SigningUnavailable": (SIGNING_BLOCKED_METRIC, "CertificateNotActive"),
}
BACKUP_MAIL = "BackupMailAtRisk"
BACKUP_WINDOW = Duration.minutes(15)
MINIMUM_CREDIT_PERCENT = 20
MAIL_SIGNALS = ("UNCERTAIN", "DEFERRED_QUOTA", ISSUER_EMAIL_SUSPENDED)


def create_alarms(
    scope: Construct,
    deployment: str,
    functions: Mapping[str, lambda_.Function],
    notifier: lambda_.Function,
    *,
    api_id: str,
    scheduled: bool,
) -> None:
    alarms = (
        *(
            _combined(scope, name, [_metric(deployment, signal) for signal in signals])
            for name, signals in SIGNAL_GROUPS.items()
        ),
        _combined(scope, "FailedWork", _dead_letters(deployment)),
        _mail_undelivered(scope, deployment, functions[MAIL_EVENTS]),
        _api_failures(scope, api_id),
        _mail_control(scope, deployment, scheduled=scheduled),
        *_ses_reputation(scope),
        *((_backup_mail(scope, deployment),) if BREVO_WORKER in functions else ()),
        *(_custody(scope, deployment) if "custody" in functions else ()),
    )
    action = actions.LambdaAction(notifier, use_unique_permission_id=True)
    tuple(map(lambda alarm: alarm.add_alarm_action(action), alarms))


def _mail_undelivered(scope: Construct, deployment: str, events: lambda_.Function) -> cw.Alarm:
    signals = [_metric(deployment, signal) for signal in MAIL_SIGNALS]
    errors = events.metric_errors(statistic="Sum", period=WINDOW)
    return _combined(scope, "MailUndelivered", [*signals, errors])


def _api_failures(scope: Construct, api_id: str) -> cw.Alarm:
    failures = cw.Metric(
        namespace="AWS/ApiGateway",
        metric_name="5xx",
        dimensions_map={"ApiId": api_id},
        statistic="Sum",
        period=WINDOW,
    )
    return _alarm(scope, "ApiFailures", failures, 1)


def _dead_letters(deployment: str) -> list[cw.Metric]:
    return [
        cw.Metric(
            namespace="AWS/SQS",
            metric_name="ApproximateNumberOfMessagesVisible",
            dimensions_map={"QueueName": f"invoicing-{deployment}-{label}-dlq"},
            statistic="Maximum",
            period=WINDOW,
        )
        for label in (*QUEUE_NAMES, "outbox", "reconciler")
    ]


def _mail_control(scope: Construct, deployment: str, *, scheduled: bool) -> cw.Alarm:
    return _alarm(
        scope,
        "ReconcilerStoppedOrMailPaused",
        _metric(deployment, "EmailControlClosed", statistic="Minimum"),
        1,
        periods=6,
        missing=cw.TreatMissingData.BREACHING if scheduled else cw.TreatMissingData.NOT_BREACHING,
    )


def _backup_mail(scope: Construct, deployment: str) -> cw.Alarm:
    metrics: dict[str, cw.IMetric] = {
        name: _metric(deployment, metric, statistic=statistic).with_(period=BACKUP_WINDOW)
        for name, metric, statistic in (
            ("credit", CREDIT_PERCENT, "Minimum"),
            ("failed", FAILED, "Sum"),
            ("current", HEALTHY, "Sum"),
        )
    }
    risk = cw.MathExpression(
        expression=f"IF(FILL(credit, 100) < {MINIMUM_CREDIT_PERCENT}, 1, 0)"
        " + FILL(failed, 0) + IF(FILL(current, 0) < 1, 1, 0)",
        using_metrics=metrics,
        period=BACKUP_WINDOW,
    )
    return _alarm(scope, BACKUP_MAIL, risk, 1, missing=cw.TreatMissingData.BREACHING)


def _custody(scope: Construct, deployment: str) -> tuple[cw.Alarm, ...]:
    return (
        _alarm(scope, EXPIRING, _metric(deployment, EXPIRING), 1),
        _alarm(
            scope,
            "CustodyMonitorOverdue",
            _metric(deployment, "CustodyMonitorSucceeded"),
            1,
            periods=3,
            comparison=cw.ComparisonOperator.LESS_THAN_THRESHOLD,
            missing=cw.TreatMissingData.BREACHING,
        ),
    )


def _ses_reputation(scope: Construct) -> tuple[cw.Alarm, ...]:
    return tuple(
        _alarm(
            scope,
            f"Ses{label}Critical",
            cw.Metric(
                namespace="AWS/SES",
                metric_name=f"Reputation.{label}Rate",
                statistic="Maximum",
                period=WINDOW,
            ),
            threshold,
        )
        for label, threshold in (("Bounce", 0.08), ("Complaint", 0.004))
    )


def _metric(deployment: str, metric: str, *, statistic: str = "Sum") -> cw.Metric:
    return cw.Metric(
        namespace=METRIC_NAMESPACE,
        metric_name=metric,
        dimensions_map={"Environment": deployment},
        statistic=statistic,
        period=WINDOW,
    )


def _combined(scope: Construct, name: str, metrics: list[cw.Metric]) -> cw.Alarm:
    signals: dict[str, cw.IMetric] = {
        f"signal{index}": metric for index, metric in enumerate(metrics)
    }
    total = cw.MathExpression(
        expression=" + ".join(f"FILL({signal}, 0)" for signal in signals),
        using_metrics=signals,
        period=WINDOW,
    )
    return _alarm(scope, name, total, 1)


def _alarm(
    scope: Construct,
    name: str,
    metric: cw.IMetric,
    threshold: float,
    *,
    periods: int = 1,
    comparison: cw.ComparisonOperator = cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
    missing: cw.TreatMissingData = cw.TreatMissingData.NOT_BREACHING,
) -> cw.Alarm:
    return cw.Alarm(
        scope,
        name,
        alarm_description=ALARM_TEXTS[name].description,
        metric=metric,
        threshold=threshold,
        evaluation_periods=periods,
        comparison_operator=comparison,
        treat_missing_data=missing,
    )
