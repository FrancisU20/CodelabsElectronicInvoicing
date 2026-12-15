from ast import Import, ImportFrom, parse, walk
from importlib.util import resolve_name
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "src" / "invoicing"
PURE_LAYERS = ("domain", "application", "ports")
INFRASTRUCTURE_PACKAGES = (
    "boto3",
    "botocore",
    "httpx",
    "lxml",
    "reportlab",
    "invoicing.adapters",
    "invoicing.composition",
    "invoicing.handlers",
)


@pytest.mark.arch("§3")
def test_domain_and_application_imports_respect_the_infrastructure_boundary() -> None:
    violations = [
        f"{path.relative_to(SOURCE)}:{line_number} imports {module}"
        for layer in PURE_LAYERS
        for path in (SOURCE / layer).rglob("*.py")
        for line_number, module in _imports(path)
        if _is_infrastructure(module)
    ]

    assert not violations, "\n".join(violations)


def _imports(path: Path) -> tuple[tuple[int, str], ...]:
    package = ".".join(("invoicing", *path.parent.relative_to(SOURCE).parts))
    return tuple(
        (node.lineno, module)
        for node in walk(parse(path.read_text(encoding="utf-8"), filename=str(path)))
        if isinstance(node, (Import, ImportFrom))
        for module in _modules(node, package)
    )


def _modules(node: object, package: str) -> tuple[str, ...]:
    match node:
        case Import(names=names):
            return tuple(alias.name for alias in names)
        case ImportFrom(module=module, level=level, names=names):
            source = resolve_name("." * level + (module or ""), package)
            return (source, *(f"{source}.{alias.name}" for alias in names))
        case _:
            return ()


def _is_infrastructure(module: str) -> bool:
    return any(
        module == prefix or module.startswith(f"{prefix}.") for prefix in INFRASTRUCTURE_PACKAGES
    )


@pytest.mark.arch("§3 §4.1 §7.1")
def test_admission_and_shared_operations_do_not_depend_on_batch_workers() -> None:
    application = SOURCE / "application"
    consumers = (
        *application.joinpath("admission").glob("*.py"),
        *application.glob("batch_*.py"),
        application / "import_row.py",
        application / "document_effects.py",
    )
    assert not [
        (path.name, line, module)
        for path in consumers
        for line, module in _imports(path)
        if module.startswith("invoicing.application.batches")
    ]
