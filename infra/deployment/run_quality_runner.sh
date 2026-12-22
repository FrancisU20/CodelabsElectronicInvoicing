set -euo pipefail

invoicing_repo='FrancisU20/CodelabsElectronicInvoicing'
invoicing_context="${DOCKER_CONTEXT:-colima-ci}"
invoicing_image='ghcr.io/actions/actions-runner@sha256:c42d2486c3e48af611257202bf1616cceaa916d5b56d5a1c84a5a138d206e84f'
invoicing_runner="codelabs-quality-$(uuidgen | tr '[:upper:]' '[:lower:]')"

docker --context "$invoicing_context" info >/dev/null

if [[ "$(gh api "repos/$invoicing_repo" --jq .private)" != true ]]; then
  printf '%s\n' 'The local runner requires a private repository.' >&2
  exit 1
fi

invoicing_registration=$(gh api --method POST \
  "repos/$invoicing_repo/actions/runners/generate-jitconfig" \
  -f name="$invoicing_runner" -F runner_group_id=1 \
  -f 'labels[]=codelabs-quality' -f work_folder=_work)
invoicing_runner_id=$(jq -er '.runner.id' <<< "$invoicing_registration")

remove_runner() {
  docker --context "$invoicing_context" rm --force --volumes "$invoicing_runner" >/dev/null 2>&1 || true
  gh api --method DELETE "repos/$invoicing_repo/actions/runners/$invoicing_runner_id" \
    >/dev/null 2>&1 || true
}
trap remove_runner EXIT

RUNNER_JITCONFIG=$(jq -er '.encoded_jit_config' <<< "$invoicing_registration")
export RUNNER_JITCONFIG
unset invoicing_registration

docker --context "$invoicing_context" run --rm --name "$invoicing_runner" \
  --cap-drop ALL --security-opt no-new-privileges --env RUNNER_JITCONFIG \
  "$invoicing_image" \
  bash -c 'chmod go-w "$HOME" && exec ./run.sh --jitconfig "$RUNNER_JITCONFIG"'
