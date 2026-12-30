#!/usr/bin/env bash
set -euo pipefail

scripts=$(dirname "$(realpath "$0")")
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT

name=$(node "$scripts/check.mjs" stage "$stage/source")
mkdir -p "$stage"/{npm,output,portable,check,node_modules}
ln -s "$PWD/node_modules/n8n-workflow" "$stage/node_modules/n8n-workflow"
(cd "$stage/source" && npm pack --ignore-scripts --pack-destination "$stage/output" --silent)
tar -xzf "$stage"/output/*.tgz -C "$stage/npm"
package="$stage/npm/package"
diff -qr "$stage/source" "$package"

if jq -e '(.dependencies | length) > 0' package.json >/dev/null; then
  mkdir "$stage/install"
  cp package.json package-lock.json "$stage/install"
  npm ci --prefix "$stage/install" --omit=dev --omit=optional --ignore-scripts --no-audit --no-fund
  mv "$stage/install/node_modules" "$package/node_modules"
fi
node "$scripts/check.mjs" verify "$package"

# Use the tested npm payload as the only source of portable package files.
mkdir -p "$stage/portable/${name%/*}"
mv "$package" "$stage/portable/$name"
archive="$(jq -r .name package.json | cut -d/ -f2).tar.gz"
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -czf "$stage/$archive" -C "$stage/portable" "${name%/*}"
tar -xzf "$stage/$archive" -C "$stage/check"
node "$scripts/check.mjs" verify "$stage/check/$name"

rm -rf dist npm-dist
mkdir dist
mv "$stage/$archive" dist/
mv "$stage/output" npm-dist
