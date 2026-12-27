#!/usr/bin/env bash
# dist/LibreWispr.app -> release/LibreWispr-VERSION-ARCH.dmg
set -euo pipefail
cd "$(dirname "$0")/.."
version=$(sed -nE 's/.*"(.+)".*/\1/p' sotto/__init__.py)
arch=$(uname -m); [ "$arch" = arm64 ] && arch=apple-silicon || arch=intel
mkdir -p release build/dmg
# MACOS_IDENTITY: a certificate from Apple, if there is one. MACOS_CERT and MACOS_CERT_PASSWORD: the project's own, see certificate.sh. macOS warns about that one as it does without any, but takes each
# version that is signed with it for the same app, so what people have allowed stays. Without either the signature is "ad hoc": it says that nothing was changed, and each version counts as another app.
# MACOS_CERT_FOLDER: the same as files, as certificate.sh makes them. Everybody can read the log of a build, so nothing in here may ever print any of this.
identity=${MACOS_IDENTITY:--}
if [ -n "${MACOS_CERT_FOLDER:-}" ]; then
  MACOS_CERT=$(cat "$MACOS_CERT_FOLDER/certificate") MACOS_CERT_PASSWORD=$(cat "$MACOS_CERT_FOLDER/password")
fi
if [ -n "${MACOS_CERT:-}" ]; then
  keys=$(mktemp -d)/build.keychain-db pass=$(openssl rand -hex 16)
  trap 'security delete-keychain "$keys"; rm -rf "$(dirname "$keys")"' EXIT
  security create-keychain -p "$pass" "$keys"
  security set-keychain-settings "$keys"  # or it locks itself after a while
  security unlock-keychain -p "$pass" "$keys"
  printf %s "$MACOS_CERT" | tr -d ' \n' | openssl base64 -d -A -out "$keys.p12"
  security import "$keys.p12" -k "$keys" -f pkcs12 -P "$(printf %s "${MACOS_CERT_PASSWORD:-}" | tr -d '\n')" -T /usr/bin/codesign
  security set-key-partition-list -S apple-tool:,apple: -s -k "$pass" "$keys" > /dev/null  # or a window asks for the password
  security list-keychains -d user | tr -d '"' | xargs security list-keychains -d user -s "$keys"  # codesign only looks in these
  identity=$(security find-identity -p codesigning "$keys" | awk '$1 == "1)" && !found++ { print $2 }')  # and it reads to the end: if it stopped earlier, "security" would now and then be ended by that, and this script with it, without a word
  [ -n "$identity" ] || { echo "There is no certificate for signing programs in MACOS_CERT" >&2; exit 1; }
fi
codesign --force --deep --sign "$identity" dist/LibreWispr.app
codesign --verify --deep dist/LibreWispr.app
codesign -d -r- dist/LibreWispr.app  # by this, macOS will know the next version
if [ -n "${MACOS_CERT:-}" ] && codesign -d -r- dist/LibreWispr.app 2>&1 | grep cdhash > /dev/null; then echo "Signed, but the next version would count as another app" >&2; exit 1; fi
cp -R dist/LibreWispr.app build/dmg/
ln -sf /Applications build/dmg/Applications
for try in 1 2 3; do  # hdiutil is sometimes busy on CI machines
  hdiutil create -volname LibreWispr -srcfolder build/dmg -ov -format UDZO "release/LibreWispr-$version-$arch.dmg" && break || sleep 5
done
ls -l release
