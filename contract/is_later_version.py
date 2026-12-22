def is_later_version(candidate: str, published: str, *, breaking: bool) -> bool:
    current, previous = _numbers(candidate), _numbers(published)
    return current[0] > previous[0] if breaking else current > previous


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))
