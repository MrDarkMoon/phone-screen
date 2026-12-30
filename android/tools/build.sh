#!/bin/sh
# Builds applist.jar: the small tools that read the phone's app names and icons (applist.py) and what's playing (panels.py).
# Runs in the dev distrobox, like ../build.sh.
set -e
cd "$(dirname "$0")"
SDK=$HOME/Android/sdk
J=$SDK/platforms/android-36/android.jar
rm -rf build && mkdir -p build
javac -Xlint:-options --release 17 -cp $J -d build src/AppList.java src/Status.java
$SDK/build-tools/36.0.0/d8 --release --min-api 33 --lib $J --output ../../phonevr/phone/applist.jar build/*.class
rm -rf build
