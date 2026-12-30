"""Real Phone VR: everything starts here.

    venv/bin/python main.py COMMAND

    setup       guided setup: does what's missing (get.sh runs this)
    check       only say what's missing
    home        copy the phone's home screen again (new apps, moved icons)
    service     wait for the phone app and start tracking with it (the background service runs this)
    track       track the phone and show it in VR, right now
    replay      try changes to the position filter on a recorded track.csv
"""
import sys


def main():
    command, rest = (sys.argv[1:2] or ['help'])[0], sys.argv[2:]
    sys.argv = ['main.py ' + command] + rest
    if command in ('setup', 'check'):
        import installer
        if command == 'check':
            sys.argv.append('--check')
        return installer.main()
    if command == 'home':
        from phonevr.phone import homecap
        homecap.capture()
        return 0
    if command == 'service':
        from phonevr import daemon
        return daemon.main()
    if command == 'track':
        from phonevr import tracker
        return tracker.main()
    if command == 'replay':
        from phonevr.tracking import replay
        return replay.main()
    print(__doc__.strip())
    return 0 if command in ('help', '-h', '--help') else 2


if __name__ == '__main__':
    sys.exit(main())
