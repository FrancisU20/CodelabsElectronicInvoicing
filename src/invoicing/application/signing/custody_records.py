from secrets import token_hex

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.admission_writes import create
from invoicing.application.signing.custody_policy import MODE, VERSION, CustodyPolicy
from invoicing.application.signing.issuer_profile import load_issuer_profile
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore

ACTIVE = "ACTIVE"
STATUS = "certificateStatus"
FINGERPRINT = "activeCertificateFingerprint"
SERIAL = "activeCertificateVersion"
PUBLIC = "signingCertificateDer"
PAUSED = "custodyPause"
EXPIRES = "certificateExpiresAt"
TOKEN_BYTES = 24
PENDING = "PENDING"
COMPLETE = "COMPLETE"
REQUEST = "signingRequestId"
WAIT_SECONDS = 900


def custody_key(target: AdmissionTarget, name: str) -> StateKey:
    return StateKey(f"CUSTODY#{target.environment}#{target.issuer_id}", name)


def open_key(target: AdmissionTarget, created: int, identifier: str) -> StateKey:
    return custody_key(target, f"OPEN#{created:012d}-{identifier}")


def profile_for(store: StateStore, target: AdmissionTarget) -> StateItem:
    profile = load_issuer_profile(store, target)
    if profile is None:
        raise ValueError("Missing issuer")
    return profile


def text_field(record: StateItem, name: str) -> str:
    value = record.attributes.get(name)
    if not isinstance(value, str) or not value:
        raise ValueError("Invalid custody field")
    return value


def number(record: StateItem, name: str) -> int:
    value = record.attributes.get(name)
    if type(value) is not int:
        raise ValueError("Invalid custody number")
    return value


def snapshot(profile: StateItem) -> StateCondition:
    names = (
        MODE,
        VERSION,
        SERIAL,
        STATUS,
        FINGERPRINT,
        PAUSED,
        "ruc",
        "activationGeneration",
        EXPIRES,
    )
    fields = profile.attributes
    CustodyPolicy.read(fields)
    return StateCondition(
        item_exists=True,
        equal={name: value for name in names if isinstance(value := fields.get(name), (str, int))},
        absent=frozenset(name for name in names if name not in fields),
    )


def audit(target: AdmissionTarget, actor: str, event: str, version: str) -> StatePut:
    return create(
        custody_key(target, f"AUDIT#{token_hex(TOKEN_BYTES)}"),
        {"actor": actor, "event": event, "certificateVersion": version},
    )
