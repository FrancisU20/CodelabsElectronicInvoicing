import ast
from pathlib import Path

import pytest

SIMULATORS = Path(__file__).resolve().parents[3] / "simulators"


@pytest.mark.arch("§1.1")
def test_simulators_do_not_import_application_package() -> None:
    sources = tuple(SIMULATORS.rglob("*.py"))
    assert sources
    imports = {
        (source.relative_to(SIMULATORS), name)
        for source in sources
        for node in ast.walk(ast.parse(source.read_text()))
        for name in _import_names(node)
        if name.partition(".")[0] == "invoicing"
    }
    assert not imports


def _import_names(node: ast.AST) -> tuple[str, ...]:
    if isinstance(node, ast.Import):
        return tuple(alias.name for alias in node.names)
    if isinstance(node, ast.ImportFrom) and node.module:
        return (node.module,)
    return ()
