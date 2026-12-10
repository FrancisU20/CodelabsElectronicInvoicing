from aws_cdk import Stack

CDK_BOOTSTRAP_QUALIFIER = "hnb659fds"
DEV_FOUNDATION = "invoicing-dev-foundation"
CERTIFICATION_FOUNDATION = "invoicing-certification-foundation"
PRODUCTION_FOUNDATION = "invoicing-production-foundation"
PROD_FOUNDATIONS = (CERTIFICATION_FOUNDATION, PRODUCTION_FOUNDATION)


def execution_role_arn(stack: Stack) -> str:
    role_name = f"cdk-{CDK_BOOTSTRAP_QUALIFIER}-cfn-exec-role-{stack.account}-{stack.region}"
    return f"arn:{stack.partition}:iam::{stack.account}:role/{role_name}"


def storage_name(environment: str, purpose: str, account: str, region: str) -> str:
    return f"invoicing-{environment}-{purpose}-{account}-{region}"


def replication_role_name(environment: str) -> str:
    return f"invoicing-replicate-{environment}"
