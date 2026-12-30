#!/bin/sh
# The Python packages and scrcpy's server. The installer runs this; it's safe to run again.
set -e
cd "$(dirname "$0")/.."
venv/bin/python -c '' 2>/dev/null || rm -rf venv         # made by an older Python that's gone
[ -d venv ] || python3 -m venv venv
venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
# pyopenvr looks for its library by this name; SteamOS ships it as libopenvr_api.so
lib=$(venv/bin/python -c 'import importlib.util as u, os; print(os.path.dirname(u.find_spec("openvr").origin))')
ln -sf /usr/lib/libopenvr_api.so "$lib/libopenvr_api_64.so"
[ -f scrcpy-server-v4.1 ] || {
    curl -fsSL -o scrcpy-server.part https://github.com/Genymobile/scrcpy/releases/download/v4.1/scrcpy-server-v4.1
    mv scrcpy-server.part scrcpy-server-v4.1
}
echo "the Python packages are ready"
