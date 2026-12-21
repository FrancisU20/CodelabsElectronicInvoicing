from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PilotDestination:
    table: str
    stream: str

    @property
    def table_arn(self) -> str:
        return self.stream.partition("/stream/")[0]

    @property
    def source(self) -> str:
        return self.table.rpartition("-restore-")[0]
