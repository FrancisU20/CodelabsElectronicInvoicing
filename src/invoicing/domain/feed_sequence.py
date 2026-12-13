FEED_SEQUENCE_WIDTH = 20
FEED_SEQUENCE_MAX = 10**FEED_SEQUENCE_WIDTH - 1


def encode_feed_sequence(sequence: int) -> str:
    if type(sequence) is not int or not 0 <= sequence <= FEED_SEQUENCE_MAX:
        raise ValueError("Feed sequence must be a nonnegative integer of at most 20 digits")
    return f"SEQ#{sequence:0{FEED_SEQUENCE_WIDTH}d}"
