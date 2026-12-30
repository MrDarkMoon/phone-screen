#!/usr/bin/env bash
# Installs Real Phone VR on the Steam Frame, or updates it. In Konsole, on the headset:
#
#   curl -fsSL https://raw.githubusercontent.com/MrDarkMoon/real-phone-vr/main/get.sh | bash
#
# It downloads the newest release, checks it, puts it in ~/.local/share/phone-screen and starts
# installer.py there, which asks for the rest. To remove it again, add:  -s -- --remove
# RPV_BUNDLE=FILE installs that file instead of the newest release (for trying one out).
set -euo pipefail
tmp=
main() {
    local url=https://github.com/MrDarkMoon/real-phone-vr/releases/latest/download
    local name=real-phone-vr.tar.gz dir=$HOME/.local/share/phone-screen f
    if [ "$(uname -m)" != aarch64 ] || [ ! -e /usr/lib/libopenvr_api.so ]; then
        echo "This is for the Steam Frame: run it in Konsole on the headset itself."
        exit 1
    fi
    if [ "${1:-}" = --remove ]; then
        [ -f "$dir/installer.py" ] || { echo "Real Phone VR isn't installed."; exit 0; }
    elif [ -e "$dir/.git" ]; then
        echo "$dir is a git checkout, so its files are left as they are."
    else
        tmp=$(mktemp -d)
        trap '[ -z "$tmp" ] || rm -rf "$tmp"' EXIT
        if [ -n "${RPV_BUNDLE:-}" ]; then
            cp "$RPV_BUNDLE" "$tmp/$name"
        else
            echo "Downloading Real Phone VR..."
            curl -fL --progress-bar --retry 5 -o "$tmp/$name" "$url/$name"
            curl -fsSL --retry 5 -o "$tmp/$name.sha256" "$url/$name.sha256"
            (cd "$tmp" && sha256sum -c --quiet "$name.sha256") || { echo "The download is damaged. Please try again."; exit 1; }
        fi
        mkdir "$tmp/new"
        tar -xzf "$tmp/$name" -C "$tmp/new"
        [ -f "$tmp/new/installer.py" ] && [ -f "$tmp/new/manifest" ]
        mkdir -p "$dir"
        # files an older version had and this one hasn't; never the user's own (home/, venv/)
        if [ -f "$dir/manifest" ]; then
            while IFS= read -r f; do
                case "$f" in ''|/*|*..*|home/*|venv/*) continue ;; esac
                [ -e "$tmp/new/$f" ] || rm -f "$dir/$f"
            done < "$dir/manifest"
        fi
        cp -r "$tmp/new/." "$dir/"
    fi
    # piped into bash, the keyboard is still at /dev/tty
    if { : < /dev/tty; } 2>/dev/null; then
        python3 "$dir/installer.py" "$@" < /dev/tty
    else
        python3 "$dir/installer.py" "$@"
    fi
}
main "$@"
