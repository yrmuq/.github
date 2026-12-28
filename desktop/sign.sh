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
mkdir -p signed
ostree --repo=unsigned init --mode=archive
for arch in $(field 'architectures[]'); do
    bundle="$name-$arch.flatpak"
    flatpak build-import-bundle unsigned "dist/$bundle"
done
source "$(dirname "$0")/previous.sh"
if [ "$prior_key" != "flatpak-repo/$key" ]; then
    status=200
else
    status=$(curl -sSL --retry 3 -o "$RUNNER_TEMP/prior.gpg" -w '%{http_code}' "$url$key")
    if [ "$status" = 200 ]; then
        cmp "flatpak-repo/$key" "$RUNNER_TEMP/prior.gpg"
    fi
fi
if [ "$status" = 200 ]; then
    ostree --repo=flatpak-repo remote add --gpg-import="$prior_key" --set=gpg-verify-summary=true previous "$prior_url"
    # Preserve the signed app chain and regenerate AppStream, which may still carry an old key.
    refs=()
    for arch in $(field 'architectures[]'); do refs+=("app/$app/$arch/stable"); done
    test "${#refs[@]}" -gt 0
    pull_ok=false
    for wait_sec in 10 20 40 60; do
        if ostree --repo=flatpak-repo pull --mirror --localcache-repo=unsigned \
                --max-outstanding-fetcher-requests=2 --network-retries=10 previous "${refs[@]}"; then
            pull_ok=true
            break
        fi
        sleep "$wait_sec"
    done
    test "$pull_ok" = true
    ostree --repo=flatpak-repo remote delete previous
else
    test "$status" = 404 && test "${FIRST_RELEASE:-false}" = true || exit 1
fi
for arch in $(field 'architectures[]'); do
    bundle="$name-$arch.flatpak"
    ref="app/$app/$arch/stable"
    ostree --repo=unsigned rev-parse "$ref"
    flatpak build-commit-from --timestamp=NOW --src-repo=unsigned --src-ref="$ref" --gpg-sign="$id" flatpak-repo "$ref"
    flatpak build-bundle --arch="$arch" --repo-url="$url" --gpg-keys="flatpak-repo/$key" flatpak-repo "signed/$bundle" "$app" stable
done
flatpak build-update-repo --generate-static-deltas --static-delta-jobs=2 --gpg-sign="$id" flatpak-repo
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
for arch in $(field 'architectures[]'); do
    commit=$(ostree --repo=flatpak-repo rev-parse "app/$app/$arch/stable")
    echo "# Commit-$arch=$commit" >> "signed/$name.flatpakref"
done
(cd flatpak-repo && sha256sum summary summary.sig "$key") > pages.sha256
