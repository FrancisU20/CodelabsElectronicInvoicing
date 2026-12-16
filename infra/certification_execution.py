from infra.bootstrap_policy import KEY_MANAGEMENT_ACTIONS, RESTORE_POLICY_ACTIONS
from infra.certification_grants import Grant, allow, document
from infra.certification_scope import (
    FOUNDATION_OWNER,
    FUNCTIONS,
    PREFIX,
    READER,
    READER_LIMIT,
    REPLICA_LIMIT,
    REPLICATION,
    STAGE,
    STAGE_OWNER,
    WORKER_LIMIT,
    CertificationScope,
)
from infra.deployment_names import (
    CERTIFICATION_FOUNDATION,
    bootstrap_bucket_name,
    bootstrap_version_arn,
)
from infra.storage_kind import StorageKind

ROLE_WRITES = (
    "iam:CreateRole iam:UpdateAssumeRolePolicy iam:PutRolePolicy iam:DeleteRolePolicy "
    "iam:DeleteRole"
)
ROLE_METADATA = (
    "iam:GetRole iam:GetRolePolicy iam:ListRolePolicies iam:ListAttachedRolePolicies "
    "iam:ListRoleTags iam:TagRole iam:UntagRole"
)
FUNCTION_ACTIONS = (
    "lambda:CreateFunction lambda:DeleteFunction lambda:GetFunction "
    "lambda:GetFunctionConfiguration "
    "lambda:GetFunctionCodeSigningConfig lambda:GetFunctionRecursionConfig "
    "lambda:GetRuntimeManagementConfig "
    "lambda:GetFunctionScalingConfig lambda:UpdateFunctionCode lambda:UpdateFunctionConfiguration "
    "lambda:TagResource lambda:UntagResource lambda:ListTags lambda:PutFunctionRecursionConfig "
    "lambda:GetFunctionConcurrency lambda:PutFunctionConcurrency lambda:DeleteFunctionConcurrency "
    "lambda:PutFunctionEventInvokeConfig lambda:UpdateFunctionEventInvokeConfig "
    "lambda:GetFunctionEventInvokeConfig lambda:DeleteFunctionEventInvokeConfig "
    "lambda:AddPermission lambda:RemovePermission lambda:GetPolicy"
)
BUCKET_ACTIONS = (
    "s3:CreateBucket s3:GetBucketLocation s3:ListBucket s3:GetBucketAcl s3:GetBucketPolicy "
    "s3:PutBucketPolicy s3:DeleteBucketPolicy s3:GetBucketVersioning s3:PutBucketVersioning "
    "s3:GetBucketOwnershipControls s3:PutBucketOwnershipControls s3:GetBucketPublicAccessBlock "
    "s3:PutBucketPublicAccessBlock s3:GetBucketObjectLockConfiguration "
    "s3:PutBucketObjectLockConfiguration "
    "s3:GetBucketTagging s3:PutBucketTagging s3:GetEncryptionConfiguration "
    "s3:PutEncryptionConfiguration "
    "s3:GetLifecycleConfiguration s3:PutLifecycleConfiguration "
    "s3:GetReplicationConfiguration s3:PutReplicationConfiguration"
)


def identities(scope: CertificationScope) -> Grant:
    workers = [scope.identity(f"role/{name}") for name in FUNCTIONS]
    reader, replication = scope.identity(f"role/{READER}"), scope.identity(f"role/{REPLICATION}")
    return document(
        allow(ROLE_METADATA, [*workers, reader, replication]),
        *(
            allow(
                ROLE_WRITES,
                roles,
                {"ArnEquals": {"iam:PermissionsBoundary": scope.identity(f"policy/{limit}")}},
            )
            for roles, limit in (
                (workers, WORKER_LIMIT),
                ([reader], READER_LIMIT),
                ([replication], REPLICA_LIMIT),
            )
        ),
        allow(
            "iam:PassRole",
            workers,
            {"StringEquals": {"iam:PassedToService": "lambda.amazonaws.com"}},
        ),
        allow(
            "iam:PassRole",
            replication,
            {"StringEquals": {"iam:PassedToService": "s3.amazonaws.com"}},
        ),
        allow(
            " ".join(RESTORE_POLICY_ACTIONS),
            scope.identity(f"policy/{CERTIFICATION_FOUNDATION}-RestoreInventoryAccess*"),
        ),
    )


def foundation(scope: CertificationScope) -> Grant:
    return document(
        allow(BUCKET_ACTIONS, [scope.bucket(kind) for kind in StorageKind]),
        allow(
            "s3:GetObject s3:GetObjectVersion",
            f"arn:aws:s3:::{bootstrap_bucket_name(scope.account, scope.region)}/*",
        ),
        allow(
            "ssm:GetParameter ssm:GetParameters", bootstrap_version_arn(scope.account, scope.region)
        ),
        allow(
            "dynamodb:CreateTable dynamodb:DescribeTable dynamodb:UpdateTable "
            "dynamodb:UpdateTimeToLive "
            "dynamodb:DescribeTimeToLive dynamodb:DescribeContinuousBackups "
            "dynamodb:UpdateContinuousBackups "
            "dynamodb:TagResource dynamodb:UntagResource dynamodb:ListTagsOfResource "
            "dynamodb:DescribeContributorInsights "
            "dynamodb:DescribeKinesisStreamingDestination dynamodb:DescribeTableReplicaAutoScaling "
            "dynamodb:GetResourcePolicy",
            scope.regional("dynamodb", f"table/{PREFIX}"),
        ),
        allow(
            "kms:CreateKey",
            "*",
            {
                "StringEquals": {
                    "aws:RequestedRegion": scope.region,
                    "aws:RequestTag/InvoicingScope": PREFIX,
                }
            },
        ),
        allow(
            "kms:TagResource",
            "*",
            {
                "StringEquals": {
                    "aws:RequestTag/aws:cloudformation:stack-name": CERTIFICATION_FOUNDATION,
                    "aws:RequestTag/InvoicingScope": PREFIX,
                    "aws:RequestedRegion": scope.region,
                }
            },
        ),
        allow(" ".join(KEY_MANAGEMENT_ACTIONS), scope.regional("kms", "key/*"), FOUNDATION_OWNER),
    )


def processing(scope: CertificationScope) -> Grant:
    function = scope.regional("lambda", f"function:{PREFIX}-*")
    mapping = scope.regional("lambda", "event-source-mapping:*")
    owner = {"ArnLike": {"lambda:FunctionArn": function}}
    return document(
        allow(FUNCTION_ACTIONS, function),
        allow("lambda:CreateEventSourceMapping", "*", owner),
        allow(
            "lambda:GetEventSourceMapping lambda:UpdateEventSourceMapping "
            "lambda:DeleteEventSourceMapping",
            mapping,
            owner,
        ),
        allow(
            "lambda:TagResource",
            mapping,
            {"StringEquals": {"aws:RequestTag/aws:cloudformation:stack-name": STAGE}},
        ),
        allow("lambda:ListTags lambda:TagResource lambda:UntagResource", mapping, STAGE_OWNER),
        allow(
            "sqs:CreateQueue sqs:GetQueueUrl sqs:GetQueueAttributes sqs:SetQueueAttributes "
            "sqs:TagQueue sqs:UntagQueue sqs:ListQueueTags sqs:DeleteQueue",
            scope.regional("sqs", f"{PREFIX}-*"),
        ),
        allow(
            "events:PutRule events:DescribeRule events:DeleteRule events:PutTargets "
            "events:RemoveTargets "
            "events:ListTargetsByRule events:ListTagsForResource events:TagResource "
            "events:UntagResource",
            scope.regional("events", f"rule/{STAGE}-*"),
        ),
        allow(
            "cloudwatch:PutMetricAlarm cloudwatch:DescribeAlarms cloudwatch:DeleteAlarms "
            "cloudwatch:ListTagsForResource cloudwatch:TagResource cloudwatch:UntagResource",
            scope.regional("cloudwatch", f"alarm:{STAGE}-*"),
        ),
        allow(
            "sns:CreateTopic sns:DeleteTopic sns:GetTopicAttributes sns:SetTopicAttributes "
            "sns:Subscribe sns:Unsubscribe sns:GetSubscriptionAttributes "
            "sns:SetSubscriptionAttributes "
            "sns:ListSubscriptionsByTopic sns:TagResource sns:UntagResource "
            "sns:ListTagsForResource",
            [scope.regional("sns", f"{PREFIX}-{purpose}") for purpose in ("alarms", "ses")],
        ),
    )
