from collections.abc import Mapping
from typing import Literal, NotRequired, TypedDict

type Conditions = Mapping[str, Mapping[str, str]]


class CertificationStatement(TypedDict):
    Effect: Literal["Allow"]
    Action: list[str]
    Resource: list[str]
    Condition: NotRequired[Conditions]
