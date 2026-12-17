# Sourced by the signing and upgrade jobs with the same validated project.
prior_url=$url
prior_key="flatpak-repo/$key"
transition=$(field 'desktop.key_transition.to // ""')
if [[ -n "$transition" && "$transition" == "v$(cat VERSION)" ]]; then
    prior=$(field desktop.key_transition.from)
    pin=$(field desktop.key_transition.ref_sha256)
    ref_file="$RUNNER_TEMP/previous.flatpakref"
    curl -fsSL --retry 3 "https://github.com/$GITHUB_REPOSITORY/releases/download/$prior/$name.flatpakref" -o "$ref_file"
    echo "$pin  $ref_file" | sha256sum -c -
    grep -Fxq "Name=$app" "$ref_file"
    grep -Fxq 'Branch=stable' "$ref_file"
    grep -Fxq "SuggestRemoteName=$remote" "$ref_file"
    prior_url=$(sed -n 's/^Url=//p' "$ref_file")
    [[ "$prior_url" == "$url"* ]]
    prior_key="$RUNNER_TEMP/previous.gpg"
    sed -n 's/^GPGKey=//p' "$ref_file" | base64 -d > "$prior_key"
    test -s "$prior_key"
fi
