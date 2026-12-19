from pathlib import Path
from sys import argv
from zipfile import ZipFile, ZipInfo

MODULES = ("enrollment_trust", "owner_signature", "enrollment", "enrollment_cli")
ENTRY = b"from tools.recovery.enrollment_cli import main\nraise SystemExit(main())\n"


def build(destination: Path) -> None:
    source = Path(__file__).parent
    with ZipFile(destination, "x") as archive:
        archive.writestr(ZipInfo("__main__.py"), ENTRY)
        archive.writestr(ZipInfo("tools/__init__.py"), b"")
        archive.writestr(ZipInfo("tools/recovery/__init__.py"), b"")

        def include(module: str) -> None:
            filename = f"{module}.py"
            archive.writestr(
                ZipInfo(f"tools/recovery/{filename}"), (source / filename).read_bytes()
            )

        tuple(map(include, MODULES))


if __name__ == "__main__":
    if len(argv) != 2:
        raise SystemExit("Expected an unused output path")
    build(Path(argv[1]))
