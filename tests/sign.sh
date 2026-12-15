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
for version in 1 2 3 4; do
    if [ "$version" = 3 ]; then
        mv public old
        mkdir -p public/flatpak
        mv old public/flatpak/repo
        sed -i 's|18934/$|18934/flatpak/repo/|' .github/project.yml
        echo '  pages_path: flatpak/repo' >> .github/project.yml
        printf 'Name=org.example.Fixture\nUrl=http://127.0.0.1:18934/flatpak/repo/\nGPGKey=%s\n' \
            "$(base64 -w0 public/flatpak/repo/fixture.gpg)" > public/Fixture.flatpakref
        rm public/flatpak/repo/fixture.gpg
    fi
    echo "$version" > app/files/bin/fixture
    chmod +x app/files/bin/fixture
    flatpak build-export repo app stable
    flatpak build-bundle repo dist/Fixture-x86_64.flatpak org.example.Fixture stable
    FIRST_RELEASE="$([ "$version" = 1 ] && echo true || echo false)" FLATPAK_GPG_KEY="$(gpg --armor --export-secret-keys)" bash "$root/desktop/sign.sh"
    (cd flatpak-repo && sha256sum -c "$work/pages.sha256")
    ostree --repo="readback-$version" init --mode=archive
    flatpak build-import-bundle "readback-$version" signed/Fixture-x86_64.flatpak
    ref=app/org.example.Fixture/x86_64/stable
    test "$(ostree --repo=readback-$version rev-parse "$ref")" = "$(ostree --repo=flatpak-repo rev-parse "$ref")"
    if [ "$version" != 1 ]; then
        test "$(ostree --repo=flatpak-repo rev-parse "$ref^")" = "$prior"
    fi
    prior=$(ostree --repo=flatpak-repo rev-parse "$ref")
    bash "$root/desktop/pages.sh" stage
    cp -a public-site/. public/
    mkdir pages flatpak-repo
    tar cf pages/artifact.tar -C public-site .
    bash "$root/desktop/pages.sh" extract
    (cd flatpak-repo && sha256sum -c "$work/pages.sha256")
    rm -rf pages public-site checked-site
    rm -rf flatpak-repo unsigned signed
    rm dist/*.flatpak
done
