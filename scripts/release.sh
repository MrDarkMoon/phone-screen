#!/bin/sh
# Makes a GitHub Release: the phone app, and one file with everything for the headset, which
# get.sh installs.
#
#   scripts/release.sh 6            builds app version 6 into dist/, and real-phone-vr.tar.gz
#   scripts/release.sh 6 --publish  ...and publishes it as GitHub release v6 (asks first)
#
# Needs the 'dev' distrobox (Java, adb and the gh CLI logged in) and the Android build tools
# (android/sdk-setup.sh). The APK is signed with ~/.config/phone-screen/app-key.jks: keep that
# file safe, because every later release must use the same key to install over the old one.
set -e
cd "$(dirname "$0")/.."
V=$1
case "$V" in ''|*[!0-9]*) echo "usage: $0 VERSION_NUMBER [--publish]"; exit 1 ;; esac
export XDG_RUNTIME_DIR=/run/user/$(id -u)     # distrobox needs the real one (a desktop session may set its own)
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "note: there are uncommitted changes; the release would not match any commit"
fi
distrobox enter dev -- env VERSION="$V" VERSION_NAME="1.$V" "$PWD/android/build.sh"
mkdir -p dist
APK=dist/PhoneScreen-v$V.apk
cp android/build/PhoneScreen.apk "$APK"
# everything the headset needs in one file, for get.sh: our files, adb, scrcpy's server, the app
[ -x adb/adb ] || android/tools/adb-bundle.sh
[ -f scrcpy-server-v4.1 ] || scripts/setup.sh
B=$(mktemp -d)
trap 'rm -rf "$B"' EXIT
git ls-files | grep -vE '^(android/|docs/|scripts/(release|record_demo)\.sh|\.gitignore|get\.sh|tests/)' | tar -cf - -T - | tar -xf - -C "$B"
cp -r adb scrcpy-server-v4.1 "$B/"
cp "$APK" "$B/PhoneScreen.apk"
echo "$V" > "$B/PhoneScreen.version"
(cd "$B" && find . -type f | sed 's#^\./##' | sort > /tmp/rpv-manifest.$$ && mv /tmp/rpv-manifest.$$ manifest)
tar -czf dist/real-phone-vr.tar.gz -C "$B" --owner=0 --group=0 .
(cd dist && sha256sum "PhoneScreen-v$V.apk" > "PhoneScreen-v$V.apk.sha256" && sha256sum real-phone-vr.tar.gz > real-phone-vr.tar.gz.sha256)
ls -l "$APK" dist/real-phone-vr.tar.gz
cat dist/PhoneScreen-v$V.apk.sha256
NOTES="To install or update, open Konsole on the Steam Frame and run:

    curl -fsSL https://raw.githubusercontent.com/MrDarkMoon/real-phone-vr/main/get.sh | bash

It brings everything, puts the app on your phone, and tells you what to do at each step. You don't need to download anything from here yourself."
if [ "$2" = --publish ]; then
    if [ -z "$(git branch -r --contains HEAD)" ]; then
        echo "push this commit to GitHub first (the release points at it)"; exit 1
    fi
    printf 'Publish GitHub release v%s with %s? [y/N] ' "$V" "$APK"
    read ok < /dev/tty
    [ "$ok" = y ] || { echo "not published"; exit 0; }
    distrobox enter dev -- gh release create "v$V" "$PWD/$APK" "$PWD/$APK.sha256" \
        "$PWD/dist/real-phone-vr.tar.gz" "$PWD/dist/real-phone-vr.tar.gz.sha256" \
        --title "Real Phone VR v$V" --notes "$NOTES" --target "$(git rev-parse HEAD)"
else
    echo "to publish it:  scripts/release.sh $V --publish"
fi
