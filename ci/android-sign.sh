set -euo pipefail
VERSION_NAME="${VERSION_NAME#v}"
tools="$ANDROID_HOME/build-tools/36.1.0"
mkdir -p dist
suffixes=("")
if [[ "$INCLUDE_FOSS" == true ]] && yq -e '.android.flavors' .github/project.yml >/dev/null; then
  suffixes+=("-foss")
fi
IFS=',' read -ra hashes <<< "$UNSIGNED"
test "${#hashes[@]}" = "${#suffixes[@]}"
for i in "${!suffixes[@]}"; do
  suffix=${suffixes[i]}
  apk="unsigned$suffix.apk"
  test -s "$apk" && test ! -L "$apk" || exit 1
  echo "${hashes[i]}  $apk" | sha256sum -c -
  "$tools/zipalign" -f -P 16 4 "$apk" "aligned$suffix.apk"
  "$tools/aapt" dump badging "aligned$suffix.apk" > package.txt
  id=$APP_ID
  if [[ -n "$suffix" ]]; then
    id="$(yq -r '.id' .github/project.yml).foss"
    if [[ "$MODE" != stable ]]; then id="$id.dev"; fi
  fi
  grep -F "package: name='$id' versionCode='$CODE' versionName='$VERSION_NAME'" package.txt
  if yq -e '.android.flavors' .github/project.yml >/dev/null; then
    label=$NAME
    if [[ "$MODE" != stable ]]; then label="$label dev"; fi
    grep -Fx "application-label:'$label'" package.txt || grep -F "application: label='$label'" package.txt || { echo "CI-ANDROID-014: Wrong channel label" >&2; exit 1; }
  fi
done
if [ "$MODE" = check ]; then
  keyfile=$(mktemp -d "$RUNNER_TEMP/check.XXXXXXXX")/check.p12
  trap 'rm -f "$keyfile"' EXIT
  export PASSWORD=android
  keytool -genkeypair -keystore "$keyfile" -storepass:env PASSWORD -keypass:env PASSWORD -alias "$ALIAS" -keyalg RSA -validity 2 -dname CN=Test
else
  keyfile=$(mktemp "$RUNNER_TEMP/sign.XXXXXXXX")
  trap 'rm -f "$keyfile"' EXIT
  printf '%s' "$STORE" | base64 -d > "$keyfile"
fi
unset STORE
signed=()
for suffix in "${suffixes[@]}"; do
  out="dist/$NAME$suffix-$VERSION_NAME.apk"
  "$tools/apksigner" sign --ks "$keyfile" --ks-key-alias "$ALIAS" --ks-pass env:PASSWORD --key-pass env:PASSWORD --v4-signing-enabled false --out "$out" "aligned$suffix.apk"
  "$tools/apksigner" verify --print-certs "$out" > cert.txt
  if [ "$MODE" != check ]; then
    grep -Fx "Signer #1 certificate SHA-256 digest: $CERTIFICATE" cert.txt
  fi
  signed+=("sha256:$(sha256sum "$out" | cut -d' ' -f1)")
done
(IFS=,; echo "hash=${signed[*]}" >> "$GITHUB_OUTPUT")
