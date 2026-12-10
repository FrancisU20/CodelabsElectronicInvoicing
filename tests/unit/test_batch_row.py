import pytest

from invoicing.domain.batch_row import row_document_id

pytestmark = pytest.mark.arch("Anexo 01 §A3")


@pytest.mark.parametrize(
    ("batch_id", "position", "expected"),
    [
        ("01ARZ3NDEKTSV4RRFFQ69G5FAV", 1, "d7e60ba2-4244-56a1-be33-853ad195d319"),
        ("01ARZ3NDEKTSV4RRFFQ69G5FAV", 42, "9200b910-a9e4-587b-a6ae-3f73ba7957c0"),
        ("00000000000000000000000000", 1, "1024be45-ec60-58ee-9654-8c0860c189f2"),
    ],
)
def test_row_document_id_fixed_pair_matches_golden_vector(
    batch_id: str, position: int, expected: str
) -> None:
    assert row_document_id(batch_id, position) == expected


@pytest.mark.parametrize(
    ("batch_id", "position"),
    [
        ("01arz3ndektsv4rrffq69g5fav", 1),
        ("8ZZZZZZZZZZZZZZZZZZZZZZZZZ", 1),
        ("01ARZ3NDEKTSV4RRFFQ69G5FAV", 0),
        ("01ARZ3NDEKTSV4RRFFQ69G5FAV", True),
    ],
)
def test_row_document_id_invalid_input_rejects_input(batch_id: str, position: int) -> None:
    with pytest.raises(ValueError):
        row_document_id(batch_id, position)
