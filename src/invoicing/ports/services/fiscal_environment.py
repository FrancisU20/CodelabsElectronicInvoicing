from enum import StrEnum


class FiscalEnvironment(StrEnum):
    CERTIFICATION = "CERTIFICATION"
    PRODUCTION = "PRODUCTION"

    @property
    def sri_code(self) -> str:
        return {self.CERTIFICATION: "1", self.PRODUCTION: "2"}[self]
