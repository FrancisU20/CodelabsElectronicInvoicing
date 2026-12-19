from collections.abc import Callable, Iterator
from functools import partial

from invoicing.application.admission.batch_envelope import MANIFEST_MAX_LINE_BYTES


def manifest_lines(readline: Callable[[int], bytes]) -> Iterator[str]:
    chunks = iter(partial(readline, MANIFEST_MAX_LINE_BYTES + 1), b"")
    return map(_decode, chunks)


def _decode(line: bytes) -> str:
    if len(line) > MANIFEST_MAX_LINE_BYTES:
        raise ValueError("Manifest line exceeds the byte limit")
    return line.decode("utf-8")
