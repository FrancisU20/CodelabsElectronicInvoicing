from aws_cdk import Stack
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions

MONTHLY_LIMIT_USD = 10
ALERTS = (("ACTUAL", 80), ("ACTUAL", 100), ("FORECASTED", 100))


def create_cost_notice(stack: Stack, deployment: str, notifier: lambda_.IFunction) -> None:
    name = f"invoicing-{deployment}-costs"
    topic = sns.Topic(stack, "CostNotices", topic_name=name, enforce_ssl=True)
    topic.add_subscription(subscriptions.LambdaSubscription(notifier))
    policy = topic.add_to_resource_policy(
        iam.PolicyStatement(
            principals=[iam.ServicePrincipal("budgets.amazonaws.com")],
            actions=["sns:Publish"],
            resources=[topic.topic_arn],
            conditions={"StringEquals": {"aws:SourceAccount": stack.account}},
        )
    )
    budget = budgets.CfnBudget(
        stack,
        "MonthlyCosts",
        budget=budgets.CfnBudget.BudgetDataProperty(
            budget_name=name,
            budget_type="COST",
            time_unit="MONTHLY",
            budget_limit=budgets.CfnBudget.SpendProperty(amount=MONTHLY_LIMIT_USD, unit="USD"),
        ),
        notifications_with_subscribers=[
            _notification(kind, percentage, topic) for kind, percentage in ALERTS
        ],
    )
    if policy.policy_dependable is not None:
        budget.node.add_dependency(policy.policy_dependable)


def _notification(
    kind: str, percentage: int, topic: sns.ITopic
) -> budgets.CfnBudget.NotificationWithSubscribersProperty:
    return budgets.CfnBudget.NotificationWithSubscribersProperty(
        notification=budgets.CfnBudget.NotificationProperty(
            notification_type=kind,
            comparison_operator="GREATER_THAN",
            threshold=percentage,
            threshold_type="PERCENTAGE",
        ),
        subscribers=[
            budgets.CfnBudget.SubscriberProperty(subscription_type="SNS", address=topic.topic_arn)
        ],
    )
