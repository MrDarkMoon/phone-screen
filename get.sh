#!/bin/bash
# Downloads Real Phone VR - Advanced Version from GitBlank and sets it up, or updates it if it's already there:
#   curl -fsSL 'https://sandbox.blankinternational.com/gitblank/file.php?path=Real-Phone-VR/get.sh' | bash
# Takes the same options as easy-setup.sh, such as --check or --home (after: bash -s --).
# RPVR_DIR: where to put it, instead of ~/.local/share/real-phone-vr
set -euo pipefail

say() {                                 # English, German
    case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in
        de*) printf '%s\n' "$2" ;;
        *) printf '%s\n' "$1" ;;
    esac
}

main() {
    local source=${RPVR_SOURCE:-https://sandbox.blankinternational.com/gitblank}
    local app=${RPVR_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/real-phone-vr}
    local unit=$HOME/.config/systemd/user/phone-screen.service
    # Only an address set by hand may do without encryption
    local only=(--proto '=https' --proto-redir '=https')
    [ -z "${RPVR_SOURCE:-}" ] || only=()
    export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}

    local need missing=()
    for need in curl python3 git make g++ adb; do
        command -v "$need" >/dev/null && continue
        [ "$need" != adb ] || ! command -v distrobox >/dev/null || continue     # it has its own in there
        missing+=("$need")
    done
    if [ ${#missing[@]} -gt 0 ]; then
        say "Missing on this system: ${missing[*]}" "Auf diesem System fehlt: ${missing[*]}"
        exit 1
    fi
    if pgrep -f 'python.* .*(phone_screen\.py|main\.py track)' >/dev/null; then
        say "The phone is in VR right now. End the tracking first (three fingers for two seconds), then try again." \
            "Das Handy ist gerade in VR. Beende zuerst das Tracking (drei Finger, zwei Sekunden) und versuch es dann noch einmal."
        exit 1
    fi

    # The background service runs one copy only: a copy from somewhere else (the original, say) gives way if you like
    local old=''
    [ ! -f "$unit" ] || old=$(sed -n 's/^WorkingDirectory=//p' "$unit")
    if [ -n "$old" ] && [ "$old" != "$app" ]; then
        say "Another copy is set up already: $old" "Es ist schon eine andere Kopie eingerichtet: $old"
        say "This one can take its place. The other one's files stay where they are." \
            "Diese hier kann sie ablösen. Die Dateien der anderen bleiben, wo sie sind."
        local answer=''
        say "Go on? [y/N]" "Weitermachen? [j/N]"
        { read -r answer </dev/tty; } 2>/dev/null || true
        case "$answer" in
            y* | Y* | j* | J*) ;;
            *) say "Nothing changed." "Nichts geändert."; exit 1 ;;
        esac
    fi

    local dir
    dir=$(mktemp -d)
    # shellcheck disable=SC2064
    trap "rm -rf '$dir'" EXIT
    say "Downloading Real Phone VR - Advanced Version ..." "Lade Real Phone VR - Advanced Version ..."
    curl -fsSL "${only[@]}" --retry 2 --connect-timeout 20 -o "$dir/app.zip" "$source/zip.php?project=Real-Phone-VR"
    if ! python3 -m zipfile -e "$dir/app.zip" "$dir" 2>/dev/null || [ ! -f "$dir/Real-Phone-VR/main.py" ]; then
        say "The download is broken. Nothing changed; please try again." "Der Download ist kaputt. Nichts geändert, bitte noch einmal versuchen."
        exit 1
    fi
    mkdir -p "$app"
    # before the files had folders they all lay in here: those go
    if [ -f "$app/phone_screen.py" ] && [ -f "$app/easy_setup.py" ]; then
        (cd "$app" && rm -rf __pycache__ && rm -f {applist,body,cameras,daemon,device,dimmer,easy_setup,fusion,hand,headhist,home,homecap,light,phone_screen,phonelink,pointer,replay,sensors,sharedtex,solve,steady,video}.py \
            {setup,install,release,record_demo}.sh frametop-camd-exact-buffers.patch)
    fi
    cp -r "$dir/Real-Phone-VR/." "$app/"        # what isn't in the download (venv, scrcpy's server) stays
    cd "$app"
    chmod +x ./*.sh scripts/*.sh android/*.sh
    say "In: $app" "Liegt in: $app"
    say "Setting up Python (a minute or two the first time) ..." "Richte Python ein (beim ersten Mal ein, zwei Minuten) ..."
    PIP_DISABLE_PIP_VERSION_CHECK=1 scripts/setup.sh >/dev/null

    case " $* " in
        *' --check '*) ;;
        *) if [ -n "$old" ]; then       # the service is there: this copy, and the new code
               scripts/install.sh >/dev/null
               systemctl --user restart phone-screen.service
           fi ;;
    esac
    # this script comes through a pipe: the questions need the keyboard
    if { : </dev/tty; } 2>/dev/null; then
        ./easy-setup.sh "$@" </dev/tty
    else
        ./easy-setup.sh "$@"
    fi
}

# Read completely before it starts: a broken download must not run by halves
main "$@"; exit
