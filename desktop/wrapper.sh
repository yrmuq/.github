#!/bin/bash
set -euo pipefail
trap 'echo "CI-WRAP-012: $1 failed at line $LINENO" >&2' ERR
REF="app/$APP/x86_64/master"
case "$1" in
  verify)
    echo "$DIGEST  candidate.tar" | sha256sum -c -
    sudo apt-get update
    sudo apt-get install -y flatpak ostree gnupg
    ostree --repo=unsigned init --mode=archive-z2
    python3 -m tarfile --filter data -e candidate.tar
    ostree --repo=unsigned fsck
    ostree --repo=unsigned rev-parse app/$APP/x86_64/master
    if [[ -n "${HISTORY_KEY:-}" ]]; then
      IFS=: read -r source digest checkpoint <<< "$HISTORY_KEY"
      gh api "repos/$GITHUB_REPOSITORY/contents/packaging/update-key.gpg?ref=$source" \
        --jq .content | base64 --decode >"$RUNNER_TEMP/previous.gpg"
      echo "$digest  $RUNNER_TEMP/previous.gpg" | sha256sum -c -
    fi
    ;;
  history)
    rm -rf bundle_repo
    ostree --repo=bundle_repo init --mode=archive-z2
    STATUS=$(curl --silent --show-error --location --max-time 60 --output /dev/null \
      --write-out '%{http_code}' "${URL}summary")
    if [[ "$STATUS" == 200 ]]; then
      cp "$RUNNER_TEMP/repo.gpg" "$RUNNER_TEMP/history.gpg"
      if [[ -n "${HISTORY_KEY:-}" ]]; then
        cat "$RUNNER_TEMP/previous.gpg" >>"$RUNNER_TEMP/history.gpg"
      fi
      ostree --repo=bundle_repo remote add --set=gpg-verify-summary=true \
        --gpg-import="$RUNNER_TEMP/history.gpg" pages "$URL"
      ostree --repo=bundle_repo pull --mirror --depth=5 pages "$REF"
      if [[ -n "${HISTORY_KEY:-}" && "$(ostree --repo=bundle_repo rev-parse "$REF")" != "${HISTORY_KEY##*:}" ]]; then
        ostree --repo=bundle_repo remote add --gpg-import="$RUNNER_TEMP/repo.gpg" current "$URL"
        ostree --repo=bundle_repo show --gpg-verify-remote=current "$REF" | grep -q 'Good signature' ||
          { echo "CI-WRAP-017: untrusted history tip" >&2; exit 1; }
        ostree --repo=bundle_repo remote delete current
      fi
      ostree --repo=bundle_repo remote delete pages
      echo "existing=true" >>"$GITHUB_OUTPUT"
    elif [[ "$STATUS" != 404 || "$HAS_RELEASE" != false ]]; then
      echo "::error::Cannot read the existing Pages repository (HTTP $STATUS)."
      exit 1
    fi

    ;;
  sign)
    export GNUPGHOME
    GNUPGHOME=$(mktemp -d "$RUNNER_TEMP/gnupg.XXXXXXXX")
    trap 'gpgconf --kill all; rm -rf -- "$GNUPGHOME"' EXIT
    printf '%s\n' "$FLATPAK_GPG_KEY" | gpg --batch --import
    unset FLATPAK_GPG_KEY
    KEYID=$(gpg --batch --list-secret-keys --with-colons | awk -F: '$1=="fpr" && !found {print $10; found=1}')
    test -n "$KEYID"
    gpg --batch --export "$KEYID" >"$RUNNER_TEMP/repo.gpg"
    echo "$KEY_SHA  $RUNNER_TEMP/repo.gpg" | sha256sum -c -
    if [[ -n "${FLATPAK_GPG_PASSWORD:-}" ]]; then
      printf '%s\n' "$FLATPAK_GPG_PASSWORD" | gpg --batch --pinentry-mode loopback --passphrase-fd 0 \
        --local-user "$KEYID" --output "$GNUPGHOME/check.sig" --detach-sign "$RUNNER_TEMP/repo.gpg"
      unset FLATPAK_GPG_PASSWORD
      gpg --batch --verify "$GNUPGHOME/check.sig" "$RUNNER_TEMP/repo.gpg"
    fi
    bash "$0" history
    flatpak build-commit-from --timestamp=NOW --src-repo=unsigned --src-ref="$REF" \
      --gpg-homedir="$GNUPGHOME" --gpg-sign="$KEYID" bundle_repo "$REF"
    echo "commit=$(ostree --repo=bundle_repo rev-parse "$REF")" >>"$GITHUB_OUTPUT"
    flatpak build-bundle bundle_repo ${TITLE}.flatpak $APP master \
      --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo
    test -s ${TITLE}.flatpak

    flatpak build-update-repo --generate-static-deltas --prune --prune-depth=5 \
      --gpg-homedir="$GNUPGHOME" --gpg-sign="$KEYID" bundle_repo

    ostree --repo=bundle_repo remote delete verify >/dev/null 2>&1 || true
    ostree --repo=bundle_repo remote add --gpg-import="$RUNNER_TEMP/repo.gpg" verify "$URL"

    RESIGNED=false
    for ref in $(ostree --repo=bundle_repo refs); do
      rev=$(ostree --repo=bundle_repo rev-parse "$ref")
      meta="bundle_repo/objects/${rev:0:2}/${rev:2}.commitmeta"
      if [ ! -s "$meta" ] || ! ostree --repo=bundle_repo show --gpg-verify-remote=verify "$ref" | grep -qi "Good signature"; then
        echo "Signing OSTree ref: $ref ($rev)"
        ostree --repo=bundle_repo gpg-sign --gpg-homedir="$GNUPGHOME" "$ref" "$KEYID"
        RESIGNED=true
      fi
    done

    if [ "$RESIGNED" = true ]; then
      ostree --repo=bundle_repo summary --update --gpg-homedir="$GNUPGHOME" --gpg-sign="$KEYID"
    fi

    test -s bundle_repo/summary
    test -s bundle_repo/summary.sig
    for ref in $(ostree --repo=bundle_repo refs); do
      rev=$(ostree --repo=bundle_repo rev-parse "$ref")
      meta="bundle_repo/objects/${rev:0:2}/${rev:2}.commitmeta"
      echo "Verifying $ref ($rev)"
      test -s "$meta"
      ostree --repo=bundle_repo show --gpg-verify-remote=verify "$ref" | grep -qi "Good signature"
    done
    for ref in "$REF" appstream/x86_64 appstream2/x86_64; do
      ostree --repo=bundle_repo rev-parse "$ref"
    done
    ostree --repo=bundle_repo remote delete verify

    rm -rf public_repo
    mkdir public_repo
    cp -aL bundle_repo/. public_repo/
    if find public_repo -type l | grep -q .; then
      echo "The repository still contains symlinks, which GitHub Pages rejects."
      find public_repo -type l
      exit 1
    fi
    touch public_repo/.nojekyll

    GPGKEY=$(base64 -w 0 <"$RUNNER_TEMP/repo.gpg")
    cat >$APP.flatpakref <<EOF
[Flatpak Ref]
Name=$APP
Branch=master
Title=$TITLE
Url=$URL
SuggestRemoteName=$REMOTE
IsRuntime=false
GPGKey=${GPGKEY}
RuntimeRepo=https://dl.flathub.org/repo/flathub.flatpakrepo
EOF
    echo "signed=true" >>"$GITHUB_OUTPUT"

    ;;
  install)
    flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
    FREEDESKTOP_RUNTIME=$(jq -er .freedesktop desktop/runtime.json)
    flatpak install --user -y flathub "org.freedesktop.Platform//$FREEDESKTOP_RUNTIME"
    CANDIDATE="file://$PWD/public_repo"
    flatpak install --user -y --noninteractive --bundle "$TITLE.flatpak"
    test "$(flatpak info --user --show-commit "$APP")" = "$(ostree --repo=public_repo rev-parse "$REF")"
    flatpak uninstall --user --noninteractive -y --delete-data "$REF"
    EXPECTED=$(ostree --repo=public_repo rev-parse "$REF")
    KEY="$RUNNER_TEMP/repo.gpg"

    if [[ "$EXISTING_REPO" == true ]]; then
      flatpak remote-add --user --gpg-import="$RUNNER_TEMP/history.gpg" "$REMOTE" "$URL"
      flatpak install --user --noninteractive -y "$REMOTE" "$REF"
      mkdir -p "$HOME/.var/app/$APP/data"
      printf 'preserve me\n' >"$HOME/.var/app/$APP/data/update-test"
      flatpak remote-modify --user --url="$CANDIDATE" "$REMOTE"
      flatpak update --user --noninteractive -y "$REF"
      test "$(flatpak info --user --show-commit "$REF")" = "$EXPECTED"
      test "$(cat "$HOME/.var/app/$APP/data/update-test")" = "preserve me"
      flatpak uninstall --user --noninteractive -y --delete-data "$REF"
      flatpak remote-delete --user "$REMOTE"
    fi

    flatpak remote-add --user --gpg-import="$KEY" "$REMOTE" "$CANDIDATE"
    flatpak update --appstream --user "$REMOTE"
    flatpak install --user --noninteractive -y "$REMOTE" "$REF"
    test "$(flatpak info --user --show-commit "$REF")" = "$EXPECTED"

    ;;
  public)
    sed -n 's/^GPGKey=//p' $APP.flatpakref | base64 -d >repo.gpg
    ostree --repo=verify init --mode=archive-z2
    ostree --repo=verify remote add --set=gpg-verify-summary=true --gpg-import=repo.gpg pages $URL
    verified=false
    for delay in 5 10 20 40 60 90; do
      if ostree --repo=verify pull --commit-metadata-only pages "$REF" appstream/x86_64 appstream2/x86_64 &&
        [[ "$(ostree --repo=verify rev-parse "pages:$REF")" == "$EXPECTED" ]]; then
        verified=true
        break
      fi
      sleep "$delay"
    done
    if [[ "$verified" != true ]]; then
      echo "CI-WRAP-016: unable to verify all signed references" >&2
      exit 1
    fi
    flatpak install --user --noninteractive -y --from $APP.flatpakref
    test "$(flatpak info --user --show-commit "$REF")" = "$EXPECTED"
    origin=$(flatpak info --user --show-origin "$REF")
    test "$(flatpak remotes --user --columns=name,url | awk -v n="$origin" '$1 == n {print $2}')" = "$URL"

    ;;
  *) exit 2 ;;
esac
