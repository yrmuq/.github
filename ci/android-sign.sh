set -euo pipefail
VERSION_NAME="${VERSION_NAME#v}"
tools="$ANDROID_HOME/build-tools/36.1.0"
echo "$UNSIGNED  unsigned.apk" | sha256sum -c -
mkdir -p dist
out="dist/$NAME-$VERSION_NAME.apk"
"$tools/zipalign" -f -P 16 4 unsigned.apk aligned.apk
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
"$tools/apksigner" sign --ks "$keyfile" --ks-key-alias "$ALIAS" --ks-pass env:PASSWORD --key-pass env:PASSWORD --v4-signing-enabled false --out "$out" aligned.apk
"$tools/apksigner" verify --print-certs "$out" > cert.txt
if [ "$MODE" != check ]; then
  grep -Fx "Signer #1 certificate SHA-256 digest: $CERTIFICATE" cert.txt
fi
"$tools/aapt" dump badging "$out" > package.txt
grep -F "package: name='$APP_ID' versionCode='$CODE' versionName='$VERSION_NAME'" package.txt
echo "hash=sha256:$(sha256sum "$out" | cut -d' ' -f1)" >> "$GITHUB_OUTPUT"
