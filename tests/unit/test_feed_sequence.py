import pytest
from hypothesis import example, given
from hypothesis import strategies as strategies

from invoicing.domain.feed_sequence import FEED_SEQUENCE_MAX, encode_feed_sequence

pytestmark = pytest.mark.arch("§6.1")


@given(sequence=strategies.integers(min_value=0, max_value=FEED_SEQUENCE_MAX - 1))
@example(sequence=9)
@example(sequence=99)
def test_encode_feed_sequence_adjacent_values_sort_lexically(sequence: int) -> None:
    current = encode_feed_sequence(sequence)
    following = encode_feed_sequence(sequence + 1)

    assert current == "SEQ#" + str(sequence).zfill(20)
    assert current < following


@pytest.mark.parametrize("sequence", [-1, 10**20, True])
def test_encode_feed_sequence_out_of_range_rejects_input(sequence: int) -> None:
    with pytest.raises(ValueError):
        encode_feed_sequence(sequence)
