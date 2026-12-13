#!/bin/bash
set -euo pipefail
project=.github/project.yml
field() { yq -r ".$1" "$project"; }
app=$(field id)
name=$(field name)
remote=$(field desktop.remote)
key=$(field desktop.key)
url=$(field desktop.url)
expected=$(field desktop.key_sha256)
export GNUPGHOME
GNUPGHOME=$(mktemp -d "$RUNNER_TEMP/gnupg.XXXXXXXX")
trap 'gpgconf --kill all; rm -rf -- "$GNUPGHOME"' EXIT
printf '%s' "${FLATPAK_GPG_KEY:?}" | gpg --batch --import
unset FLATPAK_GPG_KEY
id=$(gpg --batch --with-colons --list-secret-keys | awk -F: '$1=="fpr" && !found {print $10; found=1}')
test -n "$id"
ostree --repo=flatpak-repo init --mode=archive
gpg --export "$id" > "flatpak-repo/$key"
echo "$expected  flatpak-repo/$key" | sha256sum -c -
status=$(curl -sSL --retry 3 -o "$RUNNER_TEMP/prior.gpg" -w '%{http_code}' "$url$key")
if [ "$status" = 200 ]; then
    cmp "flatpak-repo/$key" "$RUNNER_TEMP/prior.gpg"
    ostree --repo=flatpak-repo remote add --gpg-import="flatpak-repo/$key" previous "$url"
    ostree --repo=flatpak-repo pull --mirror previous
    ostree --repo=flatpak-repo remote delete previous
else
    test "$status" = 404 && test "${FIRST_RELEASE:-false}" = true || exit 1
fi
mkdir -p signed
ostree --repo=unsigned init --mode=archive
for arch in $(field 'architectures[]'); do
    bundle="$name-$arch.flatpak"
    ref="app/$app/$arch/stable"
    flatpak build-import-bundle unsigned "dist/$bundle"
    ostree --repo=unsigned rev-parse "$ref"
    flatpak build-commit-from --timestamp=NOW --src-repo=unsigned --src-ref="$ref" --gpg-sign="$id" flatpak-repo "$ref"
    flatpak build-bundle --arch="$arch" --repo-url="$url" --gpg-keys="flatpak-repo/$key" flatpak-repo "signed/$bundle" "$app" stable
done
flatpak build-update-repo --gpg-sign="$id" flatpak-repo
cat > "signed/$name.flatpakref" <<REF
[Flatpak Ref]
Name=$app
Branch=stable
Title=$remote
Url=$url
SuggestRemoteName=$remote
GPGKey=$(base64 -w0 "flatpak-repo/$key")
RuntimeRepo=https://dl.flathub.org/repo/flathub.flatpakrepo
IsRuntime=false
REF
(cd flatpak-repo && sha256sum summary summary.sig "$key") > pages.sha256
