CDK_BOOTSTRAP_QUALIFIER = "hnb659fds"
DEV_CELCER_FOUNDATION = "invoicing-dev-celcer-foundation"
DEV_FOUNDATION = "invoicing-dev-foundation"
DEV_SIMULATORS = "invoicing-dev-simulators"
DEV_SRI_SIMULATOR = "invoicing-dev-sri-simulator"
DEV_EMAIL_SIMULATOR = "invoicing-dev-email-simulator"
DEV_SIMULATOR_FUNCTIONS = (DEV_SRI_SIMULATOR, DEV_EMAIL_SIMULATOR)
CERTIFICATION_FOUNDATION = "invoicing-certification-foundation"
PRODUCTION_FOUNDATION = "invoicing-production-foundation"
PROD_FOUNDATIONS = (PRODUCTION_FOUNDATION,)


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
