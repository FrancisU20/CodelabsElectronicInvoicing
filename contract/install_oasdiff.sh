set -euo pipefail

oasdiff_version='1.46.0'
oasdiff_digest='f426537c8798109d096d2b72e63b02bfcc1de03f3b732c215032b872f76b39c9'
oasdiff_directory="${1:?Specify the installation directory}"
oasdiff_archive="$oasdiff_directory/oasdiff.tar.gz"

mkdir -p "$oasdiff_directory"
curl --silent --show-error --fail --location --max-time 60 --output "$oasdiff_archive" \
  "https://github.com/oasdiff/oasdiff/releases/download/v${oasdiff_version}/oasdiff_${oasdiff_version}_linux_amd64.tar.gz"
printf '%s  %s\n' "$oasdiff_digest" "$oasdiff_archive" | shasum -a 256 -c
tar --extract --gzip --file "$oasdiff_archive" --directory "$oasdiff_directory" oasdiff
