from pathlib import Path
from shutil import copytree, ignore_patterns
from subprocess import run
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_PLATFORM = "aarch64-manylinux_2_34"


SOURCE_ASSET = ROOT / "src"


def package_runtime(output: Path) -> Path:
    with TemporaryDirectory(prefix="invoicing-runtime-") as directory:
        requirements = Path(directory) / "requirements.txt"
        run(
            [
                "uv",
                "export",
                "--locked",
                "--no-dev",
                "--no-emit-project",
                "--output-file",
                str(requirements),
            ],
            cwd=ROOT,
            check=True,
            capture_output=True,
        )
        run(
            [
                "uv",
                "pip",
                "install",
                "--require-hashes",
                "--only-binary",
                ":all:",
                "--no-deps",
                "--python-version",
                "3.12",
                "--python-platform",
                RUNTIME_PLATFORM,
                "--target",
                str(output),
                "-r",
                str(requirements),
            ],
            cwd=ROOT,
            check=True,
        )
        copytree(
            ROOT / "src" / "invoicing",
            output / "invoicing",
            ignore=ignore_patterns("__pycache__", "*.pyc"),
        )
    return output
