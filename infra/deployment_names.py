from aws_cdk import Stack

CDK_BOOTSTRAP_QUALIFIER = "hnb659fds"
DEV_CELCER_FOUNDATION = "invoicing-dev-celcer-foundation"
DEV_FOUNDATION = "invoicing-dev-foundation"
DEV_SIMULATORS = "invoicing-dev-simulators"
DEV_SRI_SIMULATOR = "invoicing-dev-sri-simulator"
DEV_EMAIL_SIMULATOR = "invoicing-dev-email-simulator"
DEV_SIMULATOR_FUNCTIONS = (DEV_SRI_SIMULATOR, DEV_EMAIL_SIMULATOR)
CERTIFICATION_FOUNDATION = "invoicing-certification-foundation"
PRODUCTION_FOUNDATION = "invoicing-production-foundation"
PROD_FOUNDATIONS = (CERTIFICATION_FOUNDATION, PRODUCTION_FOUNDATION)


def execution_role_arn(stack: Stack) -> str:
    role_name = f"cdk-{CDK_BOOTSTRAP_QUALIFIER}-cfn-exec-role-{stack.account}-{stack.region}"
    return f"arn:{stack.partition}:iam::{stack.account}:role/{role_name}"


def storage_name(environment: str, purpose: str, account: str, region: str) -> str:
    return f"invoicing-{environment}-{purpose}-{account}-{region}"


def bootstrap_bucket_name(account: str, region: str) -> str:
    return f"cdk-{CDK_BOOTSTRAP_QUALIFIER}-assets-{account}-{region}"


def bootstrap_version_arn(account: str, region: str, *, partition: str = "aws") -> str:
    return (
        f"arn:{partition}:ssm:{region}:{account}:"
        f"parameter/cdk-bootstrap/{CDK_BOOTSTRAP_QUALIFIER}/version"
    )


def replication_role_name(environment: str) -> str:
    return f"invoicing-replicate-{environment}"
