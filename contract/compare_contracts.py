import json
from argparse import ArgumentParser
from pathlib import Path
from subprocess import run

from contract.build_manifest import CONTRACT_FILE, MANIFEST_FILE
from contract.is_accepted import is_accepted
from contract.is_later_version import is_later_version
from contract.serialize_document import serialize_document
from invoicing.domain.hashing.canonical_json import JsonValue

SEVERITIES = Path(__file__).parent / "incompatible-changes.txt"
CHANGES_FILE = "changes.json"
DECISION_FILE = Path(__file__).parent / "decision.json"
TIMEOUT_SECONDS = 60


def _compare(executable: str, mode: str, published: Path, candidate: Path) -> list[JsonValue]:
    reply = run(
        [
            executable,
            mode,
            str(published / CONTRACT_FILE),
            str(candidate / CONTRACT_FILE),
            "--format",
            "json",
            "--severity-levels",
            str(SEVERITIES),
            "--allow-external-refs=false",
        ],
        capture_output=True,
        check=True,
        env={"OASDIFF_NO_TELEMETRY": "1"},
        text=True,
        timeout=TIMEOUT_SECONDS,
    )
    changes = json.loads(reply.stdout or "[]")
    return changes if isinstance(changes, list) else [changes]


def _keeps_version(published: Path, candidate: Path, *, breaking: bool) -> bool:
    before, after = (
        json.loads((directory / MANIFEST_FILE).read_text("utf-8"))
        for directory in (published, candidate)
    )
    return (
        "activationSequence" in after
        and before["contract"]["sha256"] != after["contract"]["sha256"]
        and not is_later_version(after["apiVersion"], before["apiVersion"], breaking=breaking)
    )


def main() -> None:
    parser = ArgumentParser(description="Compare a contract with the published one")
    parser.add_argument("--published", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--oasdiff", required=True)
    parser.add_argument("--informative", action="store_true")
    options = parser.parse_args()
    has_published = (options.published / CONTRACT_FILE).is_file()
    files = options.oasdiff, options.published, options.candidate
    changes, breaking = (
        (_compare(files[0], mode, files[1], files[2]) for mode in ("changelog", "breaking"))
        if has_published
        else ([], [])
    )
    (options.candidate / CHANGES_FILE).write_bytes(serialize_document(changes))
    decision = json.loads(DECISION_FILE.read_text("utf-8")) if DECISION_FILE.is_file() else None
    content = (options.candidate / CONTRACT_FILE).read_bytes()
    if options.informative or not has_published:
        return
    if _keeps_version(options.published, options.candidate, breaking=bool(breaking)):
        parser.exit(1, "The API version must increase before publishing these changes\n")
    if not breaking:
        return
    if is_accepted(content, decision):
        (options.candidate / DECISION_FILE.name).write_bytes(serialize_document(decision))
        return
    parser.exit(1, f"Incompatible changes:\n{json.dumps(breaking, indent=2)}\n")


if __name__ == "__main__":
    main()
