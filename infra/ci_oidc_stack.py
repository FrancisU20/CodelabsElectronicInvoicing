from aws_cdk import Environment, Stack
from aws_cdk import aws_iam as iam
from constructs import Construct

from infra.deployment_names import DEV_FOUNDATION, PROD_FOUNDATIONS
from infra.deployment_policy import deployment_policy
from infra.github_deployment import (
    DEV_REF,
    DEV_ROLE_NAME,
    GITHUB_OIDC_AUDIENCE,
    GITHUB_OIDC_HOST,
    PROD_DISPATCH_NAME,
    PROD_REF,
    PROD_REUSABLE_WORKFLOW,
    PROD_ROLE_NAME,
    github_subject,
)


class CiOidcStack(Stack):
    def __init__(self, scope: Construct, env: Environment, *, production: bool) -> None:
        stage_name = "prod" if production else "dev"
        stack_name = f"invoicing-{stage_name}-oidc"
        super().__init__(
            scope, stack_name, env=env, stack_name=stack_name, termination_protection=True
        )
        provider = iam.CfnOIDCProvider(
            self,
            "GithubProvider",
            client_id_list=[GITHUB_OIDC_AUDIENCE],
            url=f"https://{GITHUB_OIDC_HOST}",
        )
        claims = _trust_claims(production)
        iam.Role(
            self,
            "GithubDeploy",
            role_name=PROD_ROLE_NAME if production else DEV_ROLE_NAME,
            assumed_by=iam.FederatedPrincipal(
                provider.attr_arn,
                conditions={"StringEquals": claims},
                assume_role_action="sts:AssumeRoleWithWebIdentity",
            ),
            inline_policies={
                "DeployFoundations": deployment_policy(
                    self, PROD_FOUNDATIONS if production else (DEV_FOUNDATION,)
                )
            },
        )


def _trust_claims(production: bool) -> dict[str, str]:
    claims = {
        f"{GITHUB_OIDC_HOST}:aud": GITHUB_OIDC_AUDIENCE,
        f"{GITHUB_OIDC_HOST}:sub": github_subject(PROD_REF if production else DEV_REF),
    }
    if production:
        claims.update(
            {
                f"{GITHUB_OIDC_HOST}:job_workflow_ref": PROD_REUSABLE_WORKFLOW,
                f"{GITHUB_OIDC_HOST}:workflow": PROD_DISPATCH_NAME,
            }
        )
    return claims
