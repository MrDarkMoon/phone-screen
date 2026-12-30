#!/bin/sh
# What the background service runs: daemon.py, after a look at its Python packages. A SteamOS
# update can bring a new Python, and the packages have to be fetched again for that.
cd "$(dirname "$0")"
until venv/bin/python -c 'import av, cv2, numpy, openvr, PIL' 2>/dev/null; do
    echo "the Python packages need setting up again (a SteamOS update?)"
    ./setup.sh && continue
    sleep 60            # no network yet, perhaps
done
exec venv/bin/python -u daemon.py
