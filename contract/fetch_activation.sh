set -euo pipefail

contract_directory="${1:?Specify the output directory}"
contract_sequence="${2:-}"
contract_prefix='contract-'

if [[ -n "$contract_sequence" ]]; then
  [[ "$contract_sequence" =~ ^[1-9][0-9]*$ ]]
  contract_prefix="$(printf 'contract-%04d-v' "$contract_sequence")"
fi

mkdir -p "$contract_directory"
contract_tag=$(gh api --paginate --slurp "repos/$GITHUB_REPOSITORY/releases" |
  jq -r --arg prefix "$contract_prefix" '
    [.[][] | select(.draft == false) | .tag_name
      | select(test("^contract-[0-9]{4,}-v[0-9]+\\.[0-9]+\\.[0-9]+$") and startswith($prefix))]
    | max_by(split("-")[1] | tonumber) // ""')

if [[ -z "$contract_tag" ]]; then
  [[ -z "$contract_sequence" ]] || { printf '%s\n' 'The activation does not exist.' >&2; exit 1; }
  printf '%s\n' 'No contract has been activated.'
  exit 0
fi

gh release download "$contract_tag" --repo "$GITHUB_REPOSITORY" --dir "$contract_directory" \
  --pattern openapi.json --pattern manifest.json
printf '%s\n' "$contract_tag"
