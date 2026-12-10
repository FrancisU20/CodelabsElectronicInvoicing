import pytest
from aws_cdk.assertions import Match, Template


@pytest.mark.arch("§7.1")
@pytest.mark.arch("§12")
def test_foundation_enables_pitr_and_one_keys_only_due_index(prod_foundation: Template) -> None:
    prod_foundation.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "BillingMode": "PAY_PER_REQUEST",
            "DeletionProtectionEnabled": True,
            "KeySchema": Match.exact(
                [
                    {"AttributeName": "PK", "KeyType": "HASH"},
                    {"AttributeName": "SK", "KeyType": "RANGE"},
                ]
            ),
            "PointInTimeRecoverySpecification": Match.exact(
                {"PointInTimeRecoveryEnabled": True, "RecoveryPeriodInDays": 35}
            ),
            "AttributeDefinitions": Match.array_with(
                [
                    {"AttributeName": "dueShard", "AttributeType": "S"},
                    {"AttributeName": "dueAt", "AttributeType": "N"},
                ]
            ),
            "GlobalSecondaryIndexes": Match.exact(
                [
                    {
                        "IndexName": "GSI_DUE",
                        "KeySchema": [
                            {"AttributeName": "dueShard", "KeyType": "HASH"},
                            {"AttributeName": "dueAt", "KeyType": "RANGE"},
                        ],
                        "Projection": {"ProjectionType": "KEYS_ONLY"},
                    }
                ]
            ),
        },
    )


@pytest.mark.arch("§7.5")
def test_foundation_governs_fiscal_evidence_disables_cert_bucket_keys_and_protects_claim(
    prod_foundation: Template,
) -> None:
    prod_foundation.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "BucketName": "invoicing-production-fiscal-222222222222-us-east-1",
            "ObjectLockEnabled": True,
            "ObjectLockConfiguration": {
                "ObjectLockEnabled": "Enabled",
                "Rule": {"DefaultRetention": {"Mode": "GOVERNANCE", "Years": 7}},
            },
            "VersioningConfiguration": {"Status": "Enabled"},
            "BucketEncryption": {"ServerSideEncryptionConfiguration": [{"BucketKeyEnabled": True}]},
        },
    )
    prod_foundation.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "BucketName": "invoicing-production-certs-222222222222-us-east-1",
            "BucketEncryption": {
                "ServerSideEncryptionConfiguration": [{"BucketKeyEnabled": False}]
            },
            "ReplicationConfiguration": Match.absent(),
        },
    )
    prod_foundation.has_resource_properties(
        "AWS::S3::BucketPolicy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Effect": "Deny",
                                "Action": [
                                    "s3:DeleteObject",
                                    "s3:DeleteObjectVersion",
                                    "s3:BypassGovernanceRetention",
                                ],
                            }
                        )
                    ]
                )
            }
        },
    )


@pytest.mark.arch("§7.5")
@pytest.mark.arch("§12")
def test_prod_replicates_versioned_encrypted_evidence_to_its_account(
    prod_foundation: Template,
    evidence: Template,
) -> None:
    destination_arn = "arn:aws:s3:::invoicing-production-fiscal-333333333333-us-west-2"
    replication_role = "arn:aws:iam::222222222222:role/invoicing-replicate-production"
    prod_foundation.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "ReplicationConfiguration": {
                "Rules": [
                    Match.object_like(
                        {
                            "DeleteMarkerReplication": {"Status": "Disabled"},
                            "SourceSelectionCriteria": {
                                "SseKmsEncryptedObjects": {"Status": "Enabled"}
                            },
                            "Destination": {
                                "Account": "333333333333",
                                "Bucket": destination_arn,
                            },
                        }
                    )
                ]
            }
        },
    )
    evidence.resource_count_is("AWS::S3::Bucket", 4)
    evidence.has_resource_properties(
        "AWS::S3::BucketPolicy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Action": ["s3:ReplicateObject", "s3:ReplicateTags"],
                                "Condition": {"ArnEquals": {"aws:PrincipalArn": replication_role}},
                            }
                        )
                    ]
                )
            }
        },
    )


@pytest.mark.arch("§10.4")
def test_foundation_creates_email_control_with_providers_disabled(dev_foundation: Template) -> None:
    dev_foundation.has_resource_properties(
        "AWS::SSM::Parameter",
        {
            "Name": "/invoicing/dev/email/control",
            "Value": (
                '{"mode":"OPEN","ses":false,"brevo":false,'
                '"ingressGeneration":1,"ingressMode":"S3_THEN_TABLE"}'
            ),
        },
    )
