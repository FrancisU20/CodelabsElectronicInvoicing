set -euo pipefail

invoicing_repo='FrancisU20/CodelabsElectronicInvoicing'
invoicing_repo_id=1490581780
invoicing_run_id="${1:?Specify the build run ID}"
invoicing_workdir="${2:?Specify a new directory for the assembly}"
invoicing_revision="${4:-current}"
[[ "$invoicing_run_id" =~ ^[1-9][0-9]*$ ]]
[[ "$invoicing_revision" == current || "$invoicing_revision" == merged ]]

invoicing_workflow_id=$(gh api "repos/$invoicing_repo/actions/workflows/quality.yml" --jq .id)
invoicing_run=$(gh api "repos/$invoicing_repo/actions/runs/$invoicing_run_id")
invoicing_commit=$(jq -er \
  --argjson repo "$invoicing_repo_id" --argjson workflow "$invoicing_workflow_id" '
    select(.repository.id == $repo and .head_repository.id == $repo
      and .workflow_id == $workflow and .head_branch == "master"
      and .event == "push" and .status == "completed" and .conclusion == "success")
    | .head_sha | select(test("^[a-f0-9]{40}$"))
  ' <<< "$invoicing_run")

if [[ $# -ge 3 && "$invoicing_commit" != "$3" ]]; then
  printf '%s\n' 'The build commit does not match the dispatcher revision.' >&2
  exit 1
fi

invoicing_master=$(gh api "repos/$invoicing_repo/git/ref/heads/master" --jq .object.sha)
if [[ "$invoicing_revision" == current && "$invoicing_commit" != "$invoicing_master" ]]; then
  printf '%s\n' 'The build commit is not the current master HEAD.' >&2
  exit 1
fi

if ! gh api --paginate --slurp "repos/$invoicing_repo/commits/$invoicing_commit/pulls" |
  jq -e --arg commit "$invoicing_commit" --argjson repo "$invoicing_repo_id" '
    type == "array" and all(.[]; type == "array") and any(.[][];
      .base.ref == "master" and .base.repo.id == $repo and .state == "closed"
      and (.merged_at | strings | length > 0) and .merge_commit_sha == $commit)
  ' >/dev/null; then
  printf '%s\n' 'The build commit could not be verified as a pull request merge into master.' >&2
  exit 1
fi

invoicing_artifact=$(gh api "repos/$invoicing_repo/actions/runs/$invoicing_run_id/artifacts?name=cdk.out" |
  jq -ce --arg commit "$invoicing_commit" --argjson run "$invoicing_run_id" \
    --argjson repo "$invoicing_repo_id" '
      select(.total_count == 1) | .artifacts[0]
      | select(.name == "cdk.out" and .expired == false and .workflow_run.id == $run
        and .workflow_run.repository_id == $repo and .workflow_run.head_repository_id == $repo
        and .workflow_run.head_branch == "master" and .workflow_run.head_sha == $commit)
      | select(.digest | test("^sha256:[a-f0-9]{64}$"))
    ')

invoicing_artifact_id=$(jq -er '.id | select(type == "number")' <<< "$invoicing_artifact")
invoicing_digest=$(jq -er '.digest | sub("^sha256:"; "")' <<< "$invoicing_artifact")
invoicing_archive="$invoicing_workdir/cdk.out.zip"
invoicing_assembly="$invoicing_workdir/cdk.out"
mkdir "$invoicing_workdir"

gh api "repos/$invoicing_repo/actions/artifacts/$invoicing_artifact_id/zip" > "$invoicing_archive"
printf '%s  %s\n' "$invoicing_digest" "$invoicing_archive" | shasum -a 256 -c
unzip -q "$invoicing_archive" -d "$invoicing_assembly"
test -f "$invoicing_assembly/manifest.json"
printf 'Verified build %s at %s (SHA-256 %s)\n' "$invoicing_run_id" "$invoicing_commit" "$invoicing_digest"
