from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from json import loads
from pathlib import Path
from unittest.mock import patch

import pytest

from tools.recovery.build_enrollment import build
from tools.recovery.enrollment import WINDOW_SECONDS, Enrollment, public_identity
from tools.recovery.owner_signature import NAMESPACE, OwnerSignature

pytestmark = pytest.mark.arch("§7.4")
PUBLIC = b"ssh-ed25519 c3ludGhldGlj"
FINGERPRINT = "SHA256:" + "a" * 43
SIGNATURE = b"synthetic enrollment proof"
ISSUED = 1000


@pytest.fixture
def pending(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Enrollment:
    root = tmp_path.resolve()
    root.chmod(0o700)
    revoked = root / "revoked"
    revoked.touch(mode=0o600)
    enrollment = Enrollment(root)
    monkeypatch.setattr(
        "tools.recovery.enrollment.public_identity", lambda public, fingerprint: PUBLIC.decode()
    )
    monkeypatch.setattr("tools.recovery.enrollment.time", lambda: ISSUED)
    enrollment.initialize(PUBLIC, FINGERPRINT, revoked)
    enrollment.issue()
    return enrollment


@pytest.mark.parametrize(
    "content", [PUBLIC + b"\n" + PUBLIC, b"private", b"cert-authority " + PUBLIC]
)
def test_reject_multiple_or_unexpected_keys(content: bytes) -> None:
    with pytest.raises(ValueError, match="one owner"):
        public_identity(content, FINGERPRINT)


def test_fingerprint_requires_independent_match() -> None:
    with patch("tools.recovery.enrollment.run") as check:
        check.return_value.returncode = 0
        check.return_value.stdout = b"256 other"
        with pytest.raises(PermissionError, match="Fingerprint mismatch"):
            public_identity(PUBLIC, FINGERPRINT)


@pytest.mark.parametrize("moment", [ISSUED - 1, ISSUED + WINDOW_SECONDS])
def test_time_change_during_check_prevents_publication(pending: Enrollment, moment: int) -> None:
    with (
        patch.object(OwnerSignature, "verify_enrollment"),
        patch("tools.recovery.enrollment.time", return_value=moment),
        pytest.raises(PermissionError, match="Expired or future"),
    ):
        pending.confirm(SIGNATURE)
    assert not (pending.root / "enrolled").exists()


def test_renewal_cannot_replace_an_outstanding_challenge(pending: Enrollment) -> None:
    previous = (pending.root / "pending").read_bytes()
    with pytest.raises(PermissionError, match="outstanding"):
        pending.issue()
    with patch("tools.recovery.enrollment.time", return_value=ISSUED + WINDOW_SECONDS):
        assert pending.issue() != previous.split(b"\n", 1)[1]


def test_unprotected_revocations_prevent_registration(pending: Enrollment) -> None:
    (pending.root / "revoked").chmod(0o666)
    with pytest.raises(PermissionError, match="Unprotected"):
        pending.confirm(SIGNATURE)


def test_concurrent_confirmation_publishes_one_complete_enrollment(pending: Enrollment) -> None:
    def confirm(index: int) -> bool:
        try:
            pending.confirm(SIGNATURE)
        except PermissionError as failure:
            assert "already enrolled" in str(failure)
            return False
        return True

    with patch.object(OwnerSignature, "verify_enrollment") as verify, ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(confirm, range(2))) == 1
    challenge = (pending.root / "pending").read_bytes().split(b"\n", 1)[1]
    verify.assert_called_once_with(challenge, SIGNATURE)
    published = pending.root / "enrolled"
    signers = (published / "signers").read_bytes()
    assert NAMESPACE.encode() in signers
    receipt = loads((published / "receipt.json").read_bytes())
    assert receipt["challengeSha256"] == sha256(challenge).hexdigest()
    assert receipt["signersSha256"] == sha256(signers).hexdigest()


def test_package_is_reproducible_and_never_overwrites(tmp_path: Path) -> None:
    first = tmp_path / "first.pyz"
    second = tmp_path / "second.pyz"
    build(first)
    build(second)
    assert first.read_bytes() == second.read_bytes()
    with pytest.raises(FileExistsError):
        build(first)


def test_revocation_replaced_during_verification_prevents_enrollment(pending: Enrollment) -> None:
    def revoke(challenge: bytes, signature: bytes) -> None:
        replacement = pending.root / "replacement"
        replacement.write_bytes(PUBLIC)
        replacement.replace(pending.root / "revoked")

    with (
        patch.object(OwnerSignature, "verify_enrollment", side_effect=revoke),
        pytest.raises(PermissionError, match="Changed enrollment context"),
    ):
        pending.confirm(SIGNATURE)
    assert not (pending.root / "enrolled").exists()
