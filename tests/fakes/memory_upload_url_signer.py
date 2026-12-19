from dataclasses import dataclass, field


@dataclass
class MemoryUploadUrlSigner:
    calls: list[tuple[str, int]] = field(default_factory=list)

    def sign(self, key: str, expires_in: int) -> str:
        self.calls.append((key, expires_in))
        return f"https://fixture.invalid/{key}?expires={expires_in}"
