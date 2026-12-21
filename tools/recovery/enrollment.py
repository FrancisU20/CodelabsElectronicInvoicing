from dataclasses import dataclass
from fcntl import LOCK_EX, flock
from hashlib import sha256
from json import dumps
from os import getuid
from pathlib import Path
from re import fullmatch
from secrets import token_hex
from stat import S_ISDIR, S_ISREG
from subprocess import DEVNULL, PIPE, run
from tempfile import TemporaryDirectory
from time import time

from tools.recovery.enrollment_trust import EnrollmentTrust
from tools.recovery.owner_signature import ENROLLMENT, KEYGEN, NAMESPACE, OWNER, OwnerSignature

LOCK = "lock"
PENDING = "pending"
ENROLLED = "enrolled"
TRUST = "trust"
WINDOW_SECONDS = 600
MAX_INPUT = 16384
CHALLENGE = rb"ENROLLMENT ONLY [a-f0-9]{64}\n"


def require_private(directory: Path) -> None:
    metadata = directory.lstat()
    if (
        directory.resolve(strict=True) != directory
        or not S_ISDIR(metadata.st_mode)
        or metadata.st_uid != getuid()
        or metadata.st_mode & 0o077
    ):
        raise PermissionError("Expected a private custodian directory")


def require_revocations(path: Path) -> None:
    require_private(path.parent)
    metadata = path.lstat()
    if not S_ISREG(metadata.st_mode) or metadata.st_uid != getuid() or metadata.st_mode & 0o022:
        raise PermissionError("Unprotected revocation list")


def read_input(path: Path) -> bytes:
    metadata = path.lstat()
    if not S_ISREG(metadata.st_mode) or not 0 < metadata.st_size <= MAX_INPUT:
        raise ValueError("Invalid enrollment input")
    return path.read_bytes()


def public_identity(public: bytes, fingerprint: str) -> str:
    line = public.removesuffix(b"\n")
    match = fullmatch(
        rb"(ssh-ed25519|sk-ssh-ed25519@openssh.com) ([A-Za-z0-9+/]+=*)(?: [^\r\n]*)?", line
    )
    if not match or not fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", fingerprint):
        raise ValueError("Expected one owner public key and its SHA256 fingerprint")
    key = b" ".join(match.groups())
    checked = run(
        [KEYGEN, "-l", "-E", "sha256", "-f", "-"],
        input=key + b"\n",
        stdout=PIPE,
        stderr=DEVNULL,
        env={},
        timeout=10,
    )
    if checked.returncode or checked.stdout.split()[1:2] != [fingerprint.encode()]:
        raise PermissionError("Fingerprint mismatch")
    return key.decode("ascii")


def _signer(key: str, namespace: str) -> str:
    return f'{OWNER} namespaces="{namespace}" {key}\n'


@dataclass(frozen=True, slots=True)
class Enrollment:
    root: Path

    def initialize(self, public: bytes, fingerprint: str, revoked: Path) -> None:
        require_private(self.root)
        require_revocations(revoked)
        key = public_identity(public, fingerprint)
        with TemporaryDirectory(dir=self.root) as temporary:
            trust = Path(temporary)
            (trust / "public").write_text(key)
            (trust / "fingerprint").write_text(fingerprint)
            (trust / "revocations").write_text(str(revoked))
            trust.rename(self.root / TRUST)

    def issue(self) -> bytes:
        require_private(self.root)
        with (self.root / LOCK).open("ab") as lock:
            flock(lock, LOCK_EX)
            return self._issue()

    def _issue(self) -> bytes:
        self._require_pending()
        self._trust()
        challenge = self.root / PENDING
        if challenge.exists() and self._pending()[0] + WINDOW_SECONDS > time():
            raise PermissionError("An enrollment challenge is still outstanding")
        with TemporaryDirectory(dir=self.root) as temporary:
            pending = Path(temporary) / "challenge"
            content = f"ENROLLMENT ONLY {token_hex(32)}\n".encode()
            pending.write_bytes(str(int(time())).encode() + b"\n" + content)
            pending.replace(challenge)
        return content

    def confirm(self, signature: bytes) -> None:
        require_private(self.root)
        with (self.root / LOCK).open("ab") as lock:
            flock(lock, LOCK_EX)
            self._confirm(signature)

    def _confirm(self, signature: bytes) -> None:
        self._require_pending()
        trust = self._trust()
        issued, challenge = self._pending()
        if not fullmatch(CHALLENGE, challenge):
            raise ValueError("Unexpected challenge")
        with TemporaryDirectory(dir=self.root) as temporary:
            signers = Path(temporary) / "enrollment_signers"
            signers.write_text(_signer(trust.key, ENROLLMENT))
            revoked = Path(temporary) / "revocations"
            revoked.write_bytes(trust.revocations)
            OwnerSignature(signers, revoked).verify_enrollment(challenge, signature)
            self._publish(trust, challenge, issued)

    def _trust(self) -> EnrollmentTrust:
        trust = self.root / TRUST
        require_private(trust)
        key = public_identity(read_input(trust / "public"), (trust / "fingerprint").read_text())
        revoked = Path((trust / "revocations").read_text())
        require_revocations(revoked)
        return EnrollmentTrust(key, revoked.read_bytes())

    def _require_pending(self) -> None:
        if (self.root / ENROLLED).exists():
            raise PermissionError("Owner already enrolled")

    def _pending(self) -> tuple[int, bytes]:
        stamp, challenge = read_input(self.root / PENDING).split(b"\n", 1)
        return int(stamp), challenge

    def _publish(self, trust: EnrollmentTrust, challenge: bytes, issued: int) -> None:
        with TemporaryDirectory(dir=self.root) as temporary:
            directory = Path(temporary)
            signers = _signer(trust.key, NAMESPACE)
            (directory / "signers").write_text(signers)
            completed = int(time())
            receipt = dumps(
                {
                    "purpose": ENROLLMENT,
                    "revocationsSha256": sha256(trust.revocations).hexdigest(),
                    "issued": issued,
                    "completed": completed,
                    "challengeSha256": sha256(challenge).hexdigest(),
                    "signersSha256": sha256(signers.encode()).hexdigest(),
                },
                sort_keys=True,
            )
            (directory / "receipt.json").write_text(receipt)
            if self._trust() != trust or self._pending() != (issued, challenge):
                raise PermissionError("Changed enrollment context")
            if not issued <= time() < issued + WINDOW_SECONDS:
                raise PermissionError("Expired or future enrollment challenge")
            directory.rename(self.root / ENROLLED)
