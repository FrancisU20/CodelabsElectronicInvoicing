from argparse import ArgumentParser
from os import umask
from pathlib import Path
from shutil import copyfile
from subprocess import SubprocessError
from sys import argv, stderr, stdout

from tools.recovery.enrollment import Enrollment, read_input, require_private

PACKAGE = "custodian.pyz"


def _install(destination: Path, public: Path, fingerprint: str, revoked: Path) -> None:
    root = destination.absolute()
    require_private(root.parent)
    root.mkdir(mode=0o700)
    Enrollment(root).initialize(read_input(public), fingerprint, revoked)
    copyfile(Path(argv[0]), root / PACKAGE)
    print("Installed enrollment verifier. No operational authorization.")


def _execute() -> None:
    parser = ArgumentParser(prog=PACKAGE)
    commands = parser.add_subparsers(dest="command", required=True)
    install = commands.add_parser("install")
    install.add_argument("destination", type=Path)
    install.add_argument("public", type=Path)
    install.add_argument("fingerprint")
    install.add_argument("revoked", type=Path)
    commands.add_parser("challenge")
    confirm = commands.add_parser("confirm")
    confirm.add_argument("signature", type=Path)
    options = parser.parse_args()
    if options.command == "install":
        _install(options.destination, options.public, options.fingerprint, options.revoked)
        return
    enrollment = Enrollment(Path(argv[0]).absolute().parent)
    if options.command == "challenge":
        stdout.buffer.write(enrollment.issue())
        return
    enrollment.confirm(read_input(options.signature))
    print("Possession verified. Recovery gates remain closed.")


def main() -> int:
    umask(0o077)
    try:
        _execute()
    except (ValueError, OSError, SubprocessError) as failure:
        print(f"Enrollment stopped ({type(failure).__name__})", file=stderr)
        return 1
    return 0
