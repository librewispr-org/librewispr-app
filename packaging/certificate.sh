#!/usr/bin/env bash
# Makes the certificate that all Mac versions of LibreWispr are signed with. Once, on the owner's own computer: packaging/certificate.sh FOLDER. Why, and what to do with it: CONTRIBUTING.md
set -euo pipefail
umask 077
[ $# = 1 ] || { sed -n 2p "$0" >&2; exit 2; }
mkdir -p "$1"; cd "$1"
if git rev-parse --is-inside-work-tree > /dev/null 2>&1; then echo "$PWD is part of a repository. The certificate must never be in one" >&2; exit 1; fi
[ ! -e certificate ] || { echo "There is one in $PWD already. With another one, everybody has to allow LibreWispr anew" >&2; exit 1; }
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
# For 20 years: macOS goes by this very certificate, so one that is renewed counts as another one.
printf '[req]\ndistinguished_name = who\nx509_extensions = for\nprompt = no\n[who]\nCN = LibreWispr\n[for]\nbasicConstraints = critical, CA:false\nkeyUsage = critical, digitalSignature\nextendedKeyUsage = critical, codeSigning\n' > "$work/conf"
openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 7300 -config "$work/conf" -keyout "$work/key" -out "$work/cert" 2> /dev/null
openssl rand -hex 24 > password
# The older ways of locking it are the ones that macOS can open.
openssl pkcs12 -export -name LibreWispr -inkey "$work/key" -in "$work/cert" -keypbe PBE-SHA1-3DES -certpbe PBE-SHA1-3DES -macalg sha1 -passout file:password -out "$work/p12"
{ openssl base64 -A -in "$work/p12"; echo; } > certificate  # in one line, because GitHub takes a secret out of its logs line by line
cat <<E2
The certificate is in $PWD, and so is its password. Keep a copy of both in a safe place. Now give them to the build:

gh secret set MACOS_CERT -R librewispr-org/librewispr-app < "$PWD/certificate"
gh secret set MACOS_CERT_PASSWORD -R librewispr-org/librewispr-app < "$PWD/password"
E2
