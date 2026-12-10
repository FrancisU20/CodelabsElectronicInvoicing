import pytest

from invoicing.domain.hashing.admission_key import AdmissionKey

pytestmark = pytest.mark.arch("Anexo 01 §A2")


def test_admission_key_printable_spaces_are_preserved_in_golden_digest() -> None:
    key = AdmissionKey("1", "issuer-1", "client-1", "invoices", " key ").encode()

    assert key == "6641226043fa07f85f4b76b942aa3bebf3190b19289bf5006c1627542a2a2b84"


@pytest.mark.parametrize("key", ["", "\t", "á", "a" * 256])
def test_admission_key_invalid_header_rejects_input(key: str) -> None:
    with pytest.raises(ValueError, match="printable ASCII"):
        AdmissionKey("1", "issuer", "client", "invoice", key).encode()
