#!/bin/bash
set -euo pipefail
root=$PWD
work=$(mktemp -d)
cd "$work"
trap 'kill "$server" 2>/dev/null || true; gpgconf --kill all; rm -rf "$work"' EXIT
mkdir -p .github dist public app/files/bin app/export
python3 -m http.server 18934 --bind 127.0.0.1 --directory public >/dev/null 2>&1 &
server=$!
export GNUPGHOME="$work/keys"
mkdir -m 700 "$GNUPGHOME"
gpg --batch --passphrase '' --quick-generate-key fixture@example.invalid rsa2048 sign 0
key=$(gpg --export | sha256sum | cut -d' ' -f1)
cat > .github/project.yml <<CONFIG
id: org.example.Fixture
name: Fixture
architectures: [x86_64]
desktop:
  remote: fixture
  config: fixture/config.json
  key: fixture.gpg
  key_sha256: $key
  url: http://127.0.0.1:18934/
CONFIG
cat > app/metadata <<'META'
[Application]
name=org.example.Fixture
runtime=org.freedesktop.Platform/x86_64/26.08
sdk=org.freedesktop.Sdk/x86_64/26.08
command=fixture
META
for version in 1 2 3; do
    if [ "$version" = 3 ]; then
        export GITHUB_REPOSITORY=example/fixture
        curl() { cp previous.flatpakref "${!#}"; }
        export -f curl
        echo 1.0.1 > VERSION
        gpg --batch --passphrase '' --quick-generate-key rotated@example.invalid rsa2048 sign 0
        key=$(gpg --export rotated@example.invalid | sha256sum | cut -d' ' -f1)
        sed -i "s/key_sha256: .*/key_sha256: $key/" .github/project.yml
        printf '  key_transition: {from: v1.0.0, to: v1.0.1, ref_sha256: %s}\n' \
            "$(sha256sum previous.flatpakref | cut -d' ' -f1)" >> .github/project.yml
        identity=rotated@example.invalid
    else
        identity=fixture@example.invalid
    fi
    echo "$version" > app/files/bin/fixture
    chmod +x app/files/bin/fixture
    flatpak build-export repo app stable
    flatpak build-bundle repo dist/Fixture-x86_64.flatpak org.example.Fixture stable
    FIRST_RELEASE=true FLATPAK_GPG_KEY="$(gpg --armor --export-secret-keys "$identity")" bash "$root/desktop/sign.sh"
    (cd flatpak-repo && sha256sum -c "$work/pages.sha256")
    ostree --repo="readback-$version" init --mode=archive
    flatpak build-import-bundle "readback-$version" signed/Fixture-x86_64.flatpak
    ref=app/org.example.Fixture/x86_64/stable
    test "$(ostree --repo=readback-$version rev-parse "$ref")" = "$(ostree --repo=flatpak-repo rev-parse "$ref")"
    if [ "$version" -gt 1 ]; then
        test "$(ostree --repo=flatpak-repo rev-parse "$ref^")" = "$prior"
    fi
    prior=$(ostree --repo=flatpak-repo rev-parse "$ref")
    if [ "$version" = 2 ]; then cp signed/Fixture-x86_64.flatpak fallback.flatpak; fi
    cp signed/Fixture.flatpakref previous.flatpakref
    cp -a flatpak-repo/. public/
    rm -rf flatpak-repo unsigned signed
    rm dist/*.flatpak
done

# Restore the previous payload under the current key without rewinding history.
unset -f curl
echo 1.0.2 > VERSION
cp fallback.flatpak dist/Fixture-x86_64.flatpak
FLATPAK_GPG_KEY="$(gpg --armor --export-secret-keys "$identity")" bash "$root/desktop/sign.sh"
test "$(ostree --repo=flatpak-repo rev-parse "$ref^")" = "$prior"
test "$(ostree --repo=flatpak-repo cat "$ref" /files/bin/fixture)" = 2
cp signed/* dist/
export GITHUB_WORKSPACE="$work"
export HOME="$work/home"
mkdir "$HOME"
FLATPAK_USER_DIR="$work/update" bash "$root/desktop/verify.sh" restore
cp -a flatpak-repo/. public/
FLATPAK_USER_DIR="$work/fresh" bash "$root/desktop/verify.sh" deployed
