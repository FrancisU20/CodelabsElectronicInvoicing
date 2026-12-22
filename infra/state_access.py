from infra.deployment_names import DEV_CELCER_FOUNDATION, DEV_FOUNDATION
from infra.stage2_functions import ADMISSION_SWEEPER, BATCH_IMPORTER
from invoicing.adapters.recovery.pilot_permissions import INVOICE_READS, INVOICE_WRITES
from invoicing.application.delivery.brevo_credit_ledger import BREVO_CREDITS, RESERVATION_PARTITION
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

GET = "dynamodb:GetItem"
QUERY = "dynamodb:Query"
PUT = "dynamodb:PutItem"
UPDATE = "dynamodb:UpdateItem"
DELETE = "dynamodb:DeleteItem"
CHECK = "dynamodb:ConditionCheckItem"
TRANSACTION_WRITES = frozenset((PUT, UPDATE, DELETE, CHECK))

BATCH = "BATCH#*"
DOCUMENT = "DOC#*"
ADMISSION = "ADMISSION#*"
ISSUER = "ISSUER#*"
CUSTODY = "CUSTODY#{fiscal}#*"
APPROVAL = "APPROVAL#{fiscal}#*"
BUSINESS = "ISSUER#*#{fiscal}"
CLIENT = "CLIENT#*"
SERIES = "SERIES#{fiscal}#*"
FEED = "FEED#{fiscal}#*"
PENDING_FEED = "PENDING_FEED#{fiscal}#*"
PROJECTORS = frozenset({"outbox-publisher", "reconciler"})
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
RECONCILE = "RECONCILE#{fiscal}"
RECEPTION_LIMIT = "SOAP_LIMIT#{fiscal}#validarComprobante"
AUTHORIZATION_LIMIT = "SOAP_LIMIT#{fiscal}#autorizacionComprobante"
RECEPTION_ISSUER = f"{RECEPTION_LIMIT}#ISSUER#*"
AUTHORIZATION_ISSUER = f"{AUTHORIZATION_LIMIT}#ISSUER#*"

DISPATCH_ACCESS = {
    GET: (DOCUMENT, BATCH, CLIENT, ISSUER, SERIES, FEED, RECEPTION_LIMIT, RECEPTION_ISSUER),
    PUT: (DOCUMENT, FEED),
    UPDATE: (DOCUMENT, BATCH, SERIES, FEED, RECEPTION_LIMIT, RECEPTION_ISSUER),
    CHECK: (DOCUMENT, SERIES, RECEPTION_LIMIT),
}

WORKER_ACCESS: dict[str, dict[str, tuple[str, ...]]] = {
    ADMISSION_SWEEPER: {GET: (DOCUMENT, BATCH, ADMISSION), UPDATE: (ADMISSION,)},
    BATCH_IMPORTER: {
        GET: (BATCH, DOCUMENT, ISSUER, SERIES, FEED),
        PUT: (BATCH, DOCUMENT, BUSINESS, SERIES, FEED),
        UPDATE: (BATCH, DOCUMENT, FEED),
    },
    "custody": {
        GET: (CLIENT, ISSUER, CUSTODY, APPROVAL),
        QUERY: (CUSTODY,),
        PUT: (CUSTODY,),
        UPDATE: (ISSUER, CUSTODY),
        DELETE: (CUSTODY,),
        CHECK: (ISSUER, CUSTODY, APPROVAL),
    },
    "invoice-api": {
        **INVOICE_READS,
        **INVOICE_WRITES,
    },
    "api": {
        GET: (DOCUMENT, BATCH, ADMISSION, ISSUER, CLIENT, SERIES, FEED, SUSPENSION, CREDITS),
        QUERY: (FEED, BATCH),
        PUT: (DOCUMENT, BATCH, ADMISSION, BUSINESS, SERIES, FEED, IDEMPOTENCY),
        UPDATE: (DOCUMENT, BATCH, ADMISSION, BUSINESS, SERIES, FEED),
        CHECK: (SERIES, DOCUMENT, ISSUER),
    },
    "admission-activator": {
        GET: (DOCUMENT, BATCH, ADMISSION, BUSINESS, SERIES, FEED),
        PUT: (DOCUMENT, BATCH, SERIES, FEED, IDEMPOTENCY),
        UPDATE: (DOCUMENT, BATCH, ADMISSION, BUSINESS, FEED),
    },
    "reconciler": {
        GET: (RECONCILE, DOCUMENT, BATCH, ADMISSION, BUSINESS, SERIES, FEED, SUPPRESSION, CREDITS),
        PUT: (DOCUMENT, BATCH, SERIES, FEED, IDEMPOTENCY, SUPPRESSION),
        UPDATE: (RECONCILE, DOCUMENT, BATCH, ADMISSION, BUSINESS, FEED, SUPPRESSION),
        QUERY: (BATCH,),
        DELETE: (BUSINESS, DOCUMENT),
        CHECK: (SUPPRESSION,),
    },
    "issue-interactive": DISPATCH_ACCESS,
    "issue-bulk": DISPATCH_ACCESS,
    "authorization-poller": {
        GET: (DOCUMENT, BATCH, ISSUER, SERIES, FEED, AUTHORIZATION_LIMIT, AUTHORIZATION_ISSUER),
        PUT: (DOCUMENT, FEED),
        UPDATE: (DOCUMENT, BATCH, SERIES, FEED, AUTHORIZATION_LIMIT, AUTHORIZATION_ISSUER),
        CHECK: (DOCUMENT, AUTHORIZATION_LIMIT),
    },
    "outbox-publisher": {
        GET: (DOCUMENT, BATCH),
        UPDATE: (DOCUMENT, BATCH),
    },
    "signer": {GET: (DOCUMENT, ISSUER)},
    "initialize-series": {GET: (SERIES,), PUT: (SERIES,)},
    "close-rejected-case": {
        GET: (DOCUMENT, BATCH),
        PUT: (DOCUMENT,),
        UPDATE: (DOCUMENT, BATCH),
    },
    "delivery-worker": {
        GET: (
            DOCUMENT,
            BATCH,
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
        UPDATE: (DOCUMENT, BATCH, FEED, REPUTATION, REPUTATION_ATTEMPT, SES),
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
    worker: str, foundation_name: str, fiscal: FiscalEnvironment, deferred_feed: bool = False
) -> dict[str, tuple[str, ...]]:
    role = WORKER_ACCESS[worker]
    if (
        worker == "reconciler"
        and foundation_name == DEV_CELCER_FOUNDATION
        and fiscal == FiscalEnvironment.CERTIFICATION
    ):
        role = {**role, QUERY: (*role[QUERY], RECONCILE)}
    if worker == "delivery-worker" and foundation_name != DEV_CELCER_FOUNDATION:
        extensions = (
            {GET: (TEMPLATE,)} if foundation_name == DEV_FOUNDATION else DELIVERY_BREVO_ACCESS
        )
        role = {
            action: (*partitions, *extensions.get(action, ()))
            for action, partitions in role.items()
        }
    if deferred_feed:
        role = _feed_access(worker, role)
    return {
        action: tuple(partition.format(fiscal=fiscal) for partition in partitions)
        for action, partitions in role.items()
    }


def _feed_access(worker: str, role: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    if worker in PROJECTORS:
        required = {
            GET: (PENDING_FEED, FEED),
            PUT: (PENDING_FEED, FEED),
            UPDATE: (FEED,),
            DELETE: (PENDING_FEED,),
            QUERY: (PENDING_FEED,),
        }
        return {
            action: tuple(dict.fromkeys((*role.get(action, ()), *required.get(action, ()))))
            for action in dict.fromkeys((*role, *required))
        }
    if FEED not in role.get(PUT, ()):
        return role
    return {
        action: tuple(
            partition
            for partition in partitions
            if partition != FEED or action not in (PUT, UPDATE)
        )
        + ((PENDING_FEED,) if action in (GET, PUT) else ())
        for action, partitions in role.items()
    }
