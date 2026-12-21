import json

import pytest
from aws_cdk.assertions import Match, Template

pytestmark = pytest.mark.arch("Anexo 02 §A6")


def test_production_trust_requires_the_four_exact_oidc_claims(prod_oidc: Template) -> None:
    expected = {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": (
            "repo:FrancisU20@97714806/CodelabsElectronicInvoicing@1490581780:ref:refs/heads/master"
        ),
        "token.actions.githubusercontent.com:job_workflow_ref": (
            "FrancisU20/CodelabsElectronicInvoicing/.github/workflows/deploy-prod.yml@refs/heads/master"
        ),
        "token.actions.githubusercontent.com:workflow": "Deploy prod dispatch",
    }
    prod_oidc.has_resource_properties(
        "AWS::IAM::Role",
        {
            "RoleName": "GithubDeployProd",
            "AssumeRolePolicyDocument": {
                "Statement": [
                    Match.object_like(
                        {
                            "Action": "sts:AssumeRoleWithWebIdentity",
                            "Condition": Match.exact({"StringEquals": expected}),
                        }
                    )
                ]
            },
        },
    )


def test_dev_role_isolate_deploy_permissions_from_prod_and_evidence(
    dev_oidc: Template,
    evidence: Template,
    dev_foundation: Template,
) -> None:
    roles = json.dumps(dev_oidc.find_resources("AWS::IAM::Role"))
    assert "111111111111" in roles
    assert "parameter/cdk-bootstrap/" in roles
    assert all(
        value not in roles
        for value in (
            "invoicing-dev-foundation",
            "iam:PassRole",
            "s3:PutObject",
            "cloudformation:CreateChangeSet",
        )
    )
    assert all(account not in roles for account in ("222222222222", "333333333333"))
    assert all(action not in roles for action in ('sts:AssumeRole"', "cloudformation:*", "iam:*"))
    evidence.resource_count_is("AWS::IAM::OIDCProvider", 0)
    dev_foundation.resource_count_is("AWS::IAM::Role", 0)


def test_production_role_passes_only_local_bootstrap_role(prod_oidc: Template) -> None:
    statement = {
        "Action": "iam:PassRole",
        "Condition": {"StringEquals": {"iam:PassedToService": "cloudformation.amazonaws.com"}},
        "Resource": {
            "Fn::Join": [
                "",
                [
                    "arn:",
                    {"Ref": "AWS::Partition"},
                    ":iam::222222222222:role/cdk-hnb659fds-cfn-exec-role-222222222222-us-east-1",
                ],
            ]
        },
    }
    prod_oidc.has_resource_properties(
        "AWS::IAM::Role",
        {
            "Policies": Match.array_with(
                [
                    Match.object_like(
                        {
                            "PolicyDocument": {
                                "Statement": Match.array_with([Match.object_like(statement)])
                            }
                        }
                    )
                ]
            )
        },
    )
