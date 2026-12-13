from collections.abc import Iterator

import pytest
from boto3 import Session

from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.integration.acceptance_stores import AcceptanceStores
from tests.integration.aws_acceptance import dev_session, isolated_stores


@pytest.fixture(scope="session")
def dev_aws_session() -> Session:
    return dev_session()


@pytest.fixture(params=("memory", pytest.param("dev", marks=pytest.mark.integration)))
def acceptance_stores(request: pytest.FixtureRequest) -> Iterator[AcceptanceStores]:
    if request.param == "memory":
        yield AcceptanceStores(MemoryStateStore(), MemoryObjectStore())
        return
    with isolated_stores(request.getfixturevalue("dev_aws_session")) as stores:
        yield stores
