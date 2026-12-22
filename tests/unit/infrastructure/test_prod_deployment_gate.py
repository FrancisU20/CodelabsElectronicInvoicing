import json
from hashlib import sha256
from pathlib import Path
from re import findall
from subprocess import run
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "infra/deployment/fetch_prod_assembly.sh"
WORKFLOWS = ROOT / ".github/workflows"
REPO_ID = 1490581780
BUILD_ID = 42
COMMIT = "a" * 40
OTHER_COMMIT = "b" * 40
MOCK_GITHUB = """
gh() {
  case "$*" in
    */actions/workflows/quality.yml*) printf '11\\n' ;;
    */actions/runs/*/artifacts*) printf '%s\\n' "$ARTIFACT" ;;
    */actions/runs/*) printf '%s\\n' "$QUALITY_RUN" ;;
    */git/ref/heads/master*) printf '%s\\n' "$MASTER_SHA" ;;
    */commits/*/pulls)
      printf '%s\\n' "$PULL_PAGES"
      test "$PULL_API" = available ;;
    */actions/artifacts/*/zip) cat "$ASSEMBLY" ;;
    *) return 1 ;;
  esac
}
source "$@"
"""


def test_production_workflows_verify_claims_and_build_without_deploying() -> None:
    deploy = (WORKFLOWS / "deploy-prod.yml").read_text()
    dispatch = (WORKFLOWS / "deploy-prod-dispatch.yml").read_text()

    assert "rules/branches" not in deploy
    assert "github/actions-oidc-debugger@" in deploy
    assert "refs/heads/master" in deploy
    assert "bash infra/deployment/fetch_prod_assembly.sh" in deploy
    assert '"$assembly_directory" "$GITHUB_SHA"' in deploy
    assert 'test "$current_master" = "$GITHUB_SHA"' in deploy
    assert "pull-requests: read" in deploy and "pull-requests: read" in dispatch
    assert all(
        forbidden not in deploy
        for forbidden in (
            "configure-aws-credentials",
            "role-to-assume",
            "cdk deploy",
            "certification",
        )
    )


def test_only_quality_can_leave_the_hosted_runner() -> None:
    runners = {
        path.name: set(findall(r"runs-on: (.+)", path.read_text()))
        for path in WORKFLOWS.glob("*.yml")
    }
    assert runners == {
        "activate-contract.yml": {"ubuntu-24.04"},
        "deploy-prod-dispatch.yml": set(),
        "deploy-prod.yml": {"ubuntu-24.04"},
        "quality.yml": {"${{ vars.QUALITY_RUNNER || 'ubuntu-24.04' }}"},
    }


@pytest.mark.parametrize(
    ("case", "accepted"),
    [
        ("approved", True),
        ("approved-sso", True),
        ("stale", False),
        ("stale-merged", True),
        ("unmerged-merged", False),
        ("stale-dispatcher", False),
        ("quality-failed", False),
        ("no-pr", False),
        ("other-base", False),
        ("unmerged", False),
        ("other-merge", False),
        ("pull-api-error", False),
    ],
)
def test_fetch_production_assembly_requires_current_merged_quality_build(
    tmp_path: Path, case: str, accepted: bool
) -> None:
    case, marker, _ = case.partition("-merged")
    merged = [marker.removeprefix("-")] if marker else []
    archive = tmp_path / "fixture.zip"
    with ZipFile(archive, "w") as package:
        package.writestr("manifest.json", "{}")
    release = tmp_path / "release"
    dispatcher = OTHER_COMMIT if case == "stale-dispatcher" else COMMIT
    arguments = [str(SCRIPT), str(BUILD_ID), str(release)]
    if case != "approved-sso":
        arguments.append(dispatcher)
    arguments.extend(merged)

    build = run(
        ["bash", "-c", MOCK_GITHUB, "gate", *arguments],
        env={
            "ARTIFACT": _artifact(sha256(archive.read_bytes()).hexdigest()),
            "QUALITY_RUN": _quality_run(case),
            "MASTER_SHA": OTHER_COMMIT if case == "stale" else COMMIT,
            "PULL_PAGES": _pull_pages(case),
            "PULL_API": "unavailable" if case == "pull-api-error" else "available",
            "ASSEMBLY": str(archive),
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert (build.returncode == 0) == accepted, build.stderr
    assert release.exists() == accepted
    assert (release / "cdk.out/manifest.json").exists() == accepted


def _quality_run(case: str) -> str:
    return json.dumps(
        {
            "repository": {"id": REPO_ID},
            "head_repository": {"id": REPO_ID},
            "workflow_id": 11,
            "head_branch": "master",
            "event": "push",
            "status": "completed",
            "conclusion": "failure" if case == "quality-failed" else "success",
            "head_sha": COMMIT,
        }
    )


def _pull_pages(case: str) -> str:
    pull = {
        "base": {"ref": "dev" if case == "other-base" else "master", "repo": {"id": REPO_ID}},
        "state": "closed",
        "merged_at": None if case == "unmerged" else "2026-12-13T00:00:00Z",
        "merge_commit_sha": OTHER_COMMIT if case == "other-merge" else COMMIT,
    }
    return json.dumps([[], [] if case == "no-pr" else [pull]])


def _artifact(digest: str) -> str:
    return json.dumps(
        {
            "total_count": 1,
            "artifacts": [
                {
                    "id": 7,
                    "name": "cdk.out",
                    "expired": False,
                    "digest": f"sha256:{digest}",
                    "workflow_run": {
                        "id": BUILD_ID,
                        "repository_id": REPO_ID,
                        "head_repository_id": REPO_ID,
                        "head_branch": "master",
                        "head_sha": COMMIT,
                    },
                }
            ],
        }
    )
