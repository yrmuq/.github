#!/usr/bin/env bash
set -euo pipefail

files=("$RUNNER_TEMP"/npm-package/*.tgz)
[[ ${#files[@]} == 1 && -f ${files[0]} ]]
archive=${files[0]}
expected_name=$(jq -er .name package.json)
name=$(tar -xOf "$archive" package/package.json | jq -er .name)
[[ $name == "$expected_name" ]]
[[ $(tar -xOf "$archive" package/package.json | jq -er .version) == "$VERSION" ]]
integrity="sha512-$(openssl dgst -sha512 -binary "$archive" | openssl base64 -A)"
registry=$(mktemp)
trap 'rm -f -- "$registry"' EXIT
status=$(curl --silent --show-error --retry 3 --output "$registry" --write-out '%{http_code}' \
  "https://registry.npmjs.org/${name//\//%2f}/$VERSION")
case "$status" in
  200) [[ $(jq -r .dist.integrity "$registry") == "$integrity" ]] ;;
  404) npm publish "$archive" --access public --provenance --tag latest ;;
  *) echo "CI-NPM-007: Unexpected npm registry response: $status" >&2; exit 1 ;;
esac
for attempt in $(seq 1 24); do
  if [[ $(npm view "$name@latest" version 2>/dev/null || true) == "$VERSION" &&
        $(npm view "$name@$VERSION" dist.integrity 2>/dev/null || true) == "$integrity" ]]; then
    exit 0
  fi
  sleep 10
done
echo "CI-NPM-008: Package verification timed out" >&2
exit 1
