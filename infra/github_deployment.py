GITHUB_OIDC_HOST = "token.actions.githubusercontent.com"
GITHUB_OIDC_AUDIENCE = "sts.amazonaws.com"
GITHUB_REPOSITORY = "FrancisU20/CodelabsElectronicInvoicing"
GITHUB_IMMUTABLE_REPOSITORY = "FrancisU20@97714806/CodelabsElectronicInvoicing@1490581780"
PROD_REF = "refs/heads/master"
DEV_REF = "refs/heads/dev"
PROD_REUSABLE_WORKFLOW = f"{GITHUB_REPOSITORY}/.github/workflows/deploy-prod.yml@{PROD_REF}"
PROD_DISPATCH_NAME = "Deploy prod dispatch"
PROD_ROLE_NAME = "GithubDeployProd"
DEV_ROLE_NAME = "GithubDeployDev"


def github_subject(branch_ref: str) -> str:
    return f"repo:{GITHUB_IMMUTABLE_REPOSITORY}:ref:{branch_ref}"
