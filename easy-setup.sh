#!/bin/sh
# Everything from a fresh copy to a phone that's ready for VR, one question at a time (phonevr/setup.py).
# Safe to run again: what's already done is skipped. --check only says what's missing.
set -e
cd "$(dirname "$0")"
if [ "$1" != --check ] || [ ! -x venv/bin/python ]; then
    [ -x venv/bin/python ] && [ -f scrcpy-server-v4.1 ] || scripts/setup.sh
fi
exec venv/bin/python main.py setup "$@"
