#!/bin/sh
# Makes ../../adb: adb for the Steam Frame, which has none, out of Fedora's package with the
# libraries it needs. Run it on the Frame; it uses a Fedora 'dev' distrobox with android-tools.
# release.sh puts it in the release.
set -e
OUT=$(cd "$(dirname "$0")/../.." && pwd)/adb
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
rm -rf "$OUT" && mkdir -p "$OUT/lib" "$OUT/licenses"
distrobox enter dev -- sh -c '
    cp -L /usr/bin/adb "$1/adb.bin"
    # glibc comes from SteamOS itself
    libs=$(ldd /usr/bin/adb | grep -o "/[^ ]*" | grep -vE "/(libc|libm|libgcc_s|ld-linux[^/]*)\.so")
    cp -L $libs "$1/lib/"
    {
        echo "adb and its libraries, from Fedora (only stripped of debug symbols). Each package, its licence, and its source"
        echo "(from https://koji.fedoraproject.org, or https://src.fedoraproject.org):"
        echo
        rpm -qf --qf "%{NAME}-%{VERSION}-%{RELEASE}: %{LICENSE}; source %{SOURCERPM}\n" /usr/bin/adb $(realpath $libs) | sort -u
    } > "$1/licenses/README"
    for p in $(rpm -qf --qf "%{NAME}\n" /usr/bin/adb $(realpath $libs) | sort -u); do
        [ -d /usr/share/licenses/$p ] && cp -r /usr/share/licenses/$p "$1/licenses/"
    done; true' sh "$OUT"
strip "$OUT/adb.bin" "$OUT"/lib/* 2>/dev/null || true
cat > "$OUT/adb" <<'W'
#!/bin/sh
d=$(dirname "$(readlink -f "$0")")
LD_LIBRARY_PATH=$d/lib exec "$d/adb.bin" "$@"
W
chmod +x "$OUT/adb"
"$OUT/adb" version | sed -n 2p
du -sh "$OUT" | cut -f1
