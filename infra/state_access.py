from infra.deployment_names import DEV_FOUNDATION
from invoicing.application.delivery.brevo_credit_ledger import BREVO_CREDITS, RESERVATION_PARTITION
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

GET = "dynamodb:GetItem"
QUERY = "dynamodb:Query"
PUT = "dynamodb:PutItem"
UPDATE = "dynamodb:UpdateItem"
DELETE = "dynamodb:DeleteItem"
CHECK = "dynamodb:ConditionCheckItem"
TRANSACTION_WRITES = frozenset((PUT, UPDATE, DELETE, CHECK))

DOCUMENT = "DOC#*"
ADMISSION = "ADMISSION#*"
ISSUER = "ISSUER#*"
BUSINESS = "ISSUER#*#{fiscal}"
CLIENT = "CLIENT#*"
SERIES = "SERIES#{fiscal}#*"
FEED = "FEED#{fiscal}#*"
IDEMPOTENCY = "IDEM#*"
SUPPRESSION = "SUPPRESSION#*"
SUSPENSION = "EMAIL_SUSPENSION#*"
EMAIL_ATTEMPT = "EMAIL_ATTEMPT#{fiscal}#*"
REPUTATION = "REPUTATION#{fiscal}#*"
REPUTATION_ATTEMPT = "REPUTATION_ATTEMPT#{fiscal}#*"
DEFERRED = "DEFERRED_EMAIL#{fiscal}#*"
TEMPLATE = "TEMPLATE#{fiscal}#*"
SES = "EMAIL_PROVIDER#SES"
BREVO = "EMAIL_PROVIDER#BREVO"
CREDITS = BREVO_CREDITS.partition_key
CREDIT_RESERVATION = "CREDIT_RESERVATION#*"
RECEPTION_LIMIT = "SOAP_LIMIT#{fiscal}#validarComprobante"
AUTHORIZATION_LIMIT = "SOAP_LIMIT#{fiscal}#autorizacionComprobante"
RECEPTION_ISSUER = f"{RECEPTION_LIMIT}#ISSUER#*"
AUTHORIZATION_ISSUER = f"{AUTHORIZATION_LIMIT}#ISSUER#*"

DISPATCH_ACCESS = {
    GET: (DOCUMENT, CLIENT, ISSUER, SERIES, FEED, RECEPTION_LIMIT, RECEPTION_ISSUER),
    PUT: (DOCUMENT, FEED),
    UPDATE: (DOCUMENT, SERIES, FEED, RECEPTION_LIMIT, RECEPTION_ISSUER),
    CHECK: (DOCUMENT, SERIES, RECEPTION_LIMIT),
}

WORKER_ACCESS: dict[str, dict[str, tuple[str, ...]]] = {
    "api": {
        GET: (DOCUMENT, ADMISSION, ISSUER, CLIENT, SERIES, FEED, SUSPENSION, CREDITS),
        QUERY: (FEED,),
        PUT: (DOCUMENT, ADMISSION, BUSINESS, SERIES, FEED, IDEMPOTENCY),
        UPDATE: (DOCUMENT, ADMISSION, BUSINESS, SERIES, FEED),
        CHECK: (SERIES, DOCUMENT),
    },
    "admission-activator": {
        GET: (DOCUMENT, ADMISSION, BUSINESS, SERIES, FEED),
        PUT: (DOCUMENT, SERIES, FEED, IDEMPOTENCY),
        UPDATE: (DOCUMENT, ADMISSION, BUSINESS, FEED),
    },
    "reconciler": {
        GET: (DOCUMENT, ADMISSION, BUSINESS, SERIES, FEED, SUPPRESSION, CREDITS),
        PUT: (DOCUMENT, SERIES, FEED, IDEMPOTENCY, SUPPRESSION),
        UPDATE: (DOCUMENT, ADMISSION, BUSINESS, FEED, SUPPRESSION),
        DELETE: (BUSINESS, DOCUMENT),
        CHECK: (SUPPRESSION,),
    },
    "issue-interactive": DISPATCH_ACCESS,
    "issue-bulk": DISPATCH_ACCESS,
    "authorization-poller": {
        GET: (DOCUMENT, SERIES, FEED, AUTHORIZATION_LIMIT, AUTHORIZATION_ISSUER),
        PUT: (DOCUMENT, FEED),
        UPDATE: (DOCUMENT, SERIES, FEED, AUTHORIZATION_LIMIT, AUTHORIZATION_ISSUER),
        CHECK: (DOCUMENT, AUTHORIZATION_LIMIT),
    },
    "outbox-publisher": {GET: (DOCUMENT,), UPDATE: (DOCUMENT,)},
    "signer": {GET: (DOCUMENT, ISSUER)},
    "initialize-series": {GET: (SERIES,), PUT: (SERIES,)},
    "close-rejected-case": {GET: (DOCUMENT,), PUT: (DOCUMENT,), UPDATE: (DOCUMENT,)},
    "delivery-worker": {
        GET: (
            DOCUMENT,
            FEED,
            SUPPRESSION,
            SUSPENSION,
            EMAIL_ATTEMPT,
            REPUTATION,
            REPUTATION_ATTEMPT,
            SES,
        ),
        QUERY: (DEFERRED,),
        PUT: (DOCUMENT, FEED, DEFERRED, EMAIL_ATTEMPT),
        UPDATE: (DOCUMENT, FEED, REPUTATION, REPUTATION_ATTEMPT, SES),
        DELETE: (DEFERRED,),
        CHECK: (DOCUMENT, REPUTATION),
    },
    "email-events-ingress": {
        GET: (DOCUMENT, SUPPRESSION, EMAIL_ATTEMPT, REPUTATION, REPUTATION_ATTEMPT),
        QUERY: (REPUTATION,),
        PUT: (SUPPRESSION, SUSPENSION),
        UPDATE: (DOCUMENT, SUPPRESSION, REPUTATION, REPUTATION_ATTEMPT),
        CHECK: (SUPPRESSION, REPUTATION),
    },
    "brevo-reconciler": {GET: (CREDITS,), UPDATE: (CREDITS,), QUERY: (RESERVATION_PARTITION,)},
    "reactivate-issuer-mail": {GET: (SUSPENSION,), DELETE: (SUSPENSION,), PUT: (REPUTATION,)},
}

DELIVERY_BREVO_ACCESS: dict[str, tuple[str, ...]] = {
    GET: (CREDITS, CREDIT_RESERVATION, BREVO),
    PUT: (CREDIT_RESERVATION, RESERVATION_PARTITION),
    UPDATE: (CREDITS, BREVO),
}


def worker_access(
    worker: str, foundation_name: str, fiscal: FiscalEnvironment
) -> dict[str, tuple[str, ...]]:
    role = WORKER_ACCESS[worker]
    if worker == "delivery-worker":
        extensions = (
            {GET: (TEMPLATE,)} if foundation_name == DEV_FOUNDATION else DELIVERY_BREVO_ACCESS
        )
        role = {
            action: (*partitions, *extensions.get(action, ()))
            for action, partitions in role.items()
        }
    return {
        action: tuple(partition.format(fiscal=fiscal) for partition in partitions)
        for action, partitions in role.items()
    }
