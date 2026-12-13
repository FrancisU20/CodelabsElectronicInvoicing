from dataclasses import dataclass
from re import fullmatch

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.delivery.ride_selection_missing import RideSelectionMissing
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.signing.signed_revision import SignedRevision
from invoicing.application.templates.template_evidence import TemplateEvidence
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

RIDE_GENERATOR_ARN = "RIDE_GENERATOR_ARN"
WIRE_VERSION = 1
RECOVERY_WIRE_VERSION = 2
RECOVERY_SELECTION_MISSING = "SELECTION_MISSING"
ACCESS_KEY_LENGTH = 49


@dataclass(frozen=True, slots=True)
class RideRequest:
    progress: DocumentProgress
    signed: SignedRevision
    authorized: bool
    authorization_number: str | None
    authorization_timestamp: str | None = None
    template: TemplateEvidence | None = None
    recover_only: bool = False

    def __post_init__(self) -> None:
        if self.recover_only and self.template is not None:
            raise ValueError("A RIDE recovery request cannot contain a template candidate")

    def template_candidate(self) -> TemplateEvidence | None:
        if self.recover_only:
            raise RideSelectionMissing("RIDE has no archived artifact or template selection")
        return self.template

    def encode(self) -> dict[str, JsonValue]:
        return {
            "schemaVersion": RECOVERY_WIRE_VERSION if self.recover_only else WIRE_VERSION,
            "issuer": self.progress.target.issuer_id,
            "environment": self.progress.target.environment,
            "document": self.progress.identifier,
            "revision": self.progress.revision,
            "signedKey": self.signed.key,
            "signedVersion": self.signed.version,
            "signedDigest": self.signed.digest,
            "authorized": self.authorized,
            "authorizationNumber": self.authorization_number,
            "authorizationTimestamp": self.authorization_timestamp,
            **(self.template.attributes() if self.template is not None else {}),
        }

    @classmethod
    def decode(cls, message: JsonValue, environment: FiscalEnvironment) -> "RideRequest":
        if not isinstance(message, dict):
            raise ValueError("Invalid RIDE request")
        timestamp = message.get("authorizationTimestamp")
        if timestamp is not None and not isinstance(timestamp, str):
            raise ValueError("Invalid authorization timestamp")
        match message:
            case {
                "schemaVersion": int(version),
                "issuer": str(issuer),
                "environment": str(fiscal),
                "document": str(document),
                "revision": int(revision),
                "signedKey": str(key),
                "signedVersion": str(signed_version),
                "signedDigest": str(digest),
                "authorized": bool(authorized),
                "authorizationNumber": str() | None as number,
            } if (
                type(version) is int
                and version in {WIRE_VERSION, RECOVERY_WIRE_VERSION}
                and fiscal == environment
            ):
                progress = DocumentProgress(
                    AdmissionTarget(issuer, environment), document, revision
                )
                signed = SignedRevision(key, signed_version, digest)
                _validate_reference(progress, signed)
                if not authorized and (number is not None or timestamp is not None):
                    raise ValueError("Unexpected authorization details")
                return cls(
                    progress,
                    signed,
                    authorized,
                    number,
                    timestamp,
                    TemplateEvidence.read(message),
                    version == RECOVERY_WIRE_VERSION,
                )
            case _:
                raise ValueError("Invalid RIDE request")


def _validate_reference(progress: DocumentProgress, signed: SignedRevision) -> None:
    target = progress.target
    if (
        type(progress.revision) is not int
        or progress.revision < 1
        or not _segment(target.issuer_id)
        or not _segment(progress.identifier)
        or signed.version in {"", "null"}
        or not fullmatch(r"[0-9a-f]{64}", signed.digest)
    ):
        raise ValueError("Invalid RIDE object reference")
    prefix = f"signed/{target.environment}/{target.issuer_id}/"
    if not signed.key.startswith(prefix):
        raise ValueError("Signed object is outside the RIDE issuer scope")
    access_key, separator, name = signed.key.removeprefix(prefix).partition("/")
    if (
        not separator
        or not access_key.isascii()
        or not access_key.isdecimal()
        or len(access_key) != ACCESS_KEY_LENGTH
        or name != f"rev-{progress.revision}.xml.gz"
    ):
        raise ValueError("Invalid signed revision for RIDE")


def _segment(value: str) -> bool:
    return bool(value) and value not in {".", ".."} and "/" not in value
