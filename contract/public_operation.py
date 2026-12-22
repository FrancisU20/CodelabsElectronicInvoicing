from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PublicOperation:
    route: str
    errors: tuple[str, ...]

    @property
    def method(self) -> str:
        return self.route.partition(" ")[0].lower()

    @property
    def path(self) -> str:
        return self.route.partition(" ")[2]
