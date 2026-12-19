from dataclasses import dataclass
from pathlib import Path
from subprocess import DEVNULL, run
from tempfile import TemporaryDirectory

from tools.recovery.approval import NAMESPACE

OWNER = "rehearsal-owner"
KEYGEN = "/usr/bin/ssh-keygen"


@dataclass(frozen=True, slots=True)
class OwnerSignature:
    signers: Path
    revoked: Path

    def verify(self, manifest: bytes, signature: bytes) -> None:
        if not all(path.is_absolute() and path.is_file() for path in (self.signers, self.revoked)):
            raise PermissionError("Missing custodian trust files")
        with TemporaryDirectory() as directory:
            detached = Path(directory, "manifest.sig")
            detached.write_bytes(signature)
            command = [
                KEYGEN,
                "-Y",
                "verify",
                "-f",
                str(self.signers),
                "-I",
                OWNER,
                "-n",
                NAMESPACE,
                "-r",
                str(self.revoked),
                "-s",
                str(detached),
            ]
            checked = run(
                command, input=manifest, stdout=DEVNULL, stderr=DEVNULL, env={}, timeout=10
            )
        if checked.returncode:
            raise PermissionError("Owner signature rejected")
