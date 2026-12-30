"""Copying the phone's home screen, tried on made-up answers of a Pixel and a Samsung: no phone needed."""
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from phonevr.phone import applist, homecap, video  # noqa: E402

PNG = cv2.imencode('.png', np.zeros((2244, 1008, 3), np.uint8))[1].tobytes()
APPS = [('com.shop', 'Shop', b''), ('com.mail', 'Mail', b''), ('com.a', 'Alpha', b''), ('com.b', 'Beta', b'')]


def node(pkg, text, desc, rid, x, y, kind='android.widget.TextView'):
    return ('<node text="%s" package="%s" content-desc="%s" resource-id="%s" class="%s" clickable="true" bounds="[%d,%d][%d,%d]"/>'
            % (text, pkg, desc, rid, kind, x, y, x + 150, y + 200))


def pixel(app, x):
    return node('com.google.android.apps.nexuslauncher', app, app, '', x, 1300)


def samsung(app, x, folder=False):
    return node('com.sec.android.app.launcher', '', app, 'x:id/' + ('folder_icon_container' if folder else 'icon_container'), x, 1300)


def run(home, inside):
    """home: the home screen's nodes; inside: the folder's pages. Swipes and taps move between them."""
    at = dict(folder=None)
    shown = lambda: home if at['folder'] is None else inside[at['folder']]

    def adb(*a, **k):
        if a[:2] == ('shell', 'input'):
            if a[2] == 'tap':
                at['folder'] = 0
            elif a[2] == 'keyevent':
                at['folder'] = None
            elif at['folder'] is not None:
                at['folder'] = min(at['folder'] + 1, len(inside) - 1)
        return type('R', (), dict(returncode=1 if a[0] == 'pull' else 0, stderr='', stdout='<?xml?><hierarchy>%s</hierarchy>' % ''.join(shown())))()
    video.adb, video.adb_bytes = adb, lambda *a: PNG
    homecap.time.sleep = lambda s: None
    homecap.OUT = Path(tempfile.mkdtemp())
    applist.fetch, applist.load = lambda: None, lambda: APPS
    applist.asleep = lambda: {'com.maker.bed': 'com.maker.bed/.Main'}
    pages = homecap.capture(log=lambda s: None)
    assert len(pages) == 1, len(pages)
    items = pages[0]['items']
    folder = next(i for i in items if i['kind'] == 'folder')
    return {i['label']: i.get('package') for i in items if i['kind'] == 'app'}, [[i['package'] for i in p['items']] for p in folder['pages']]


got = run([pixel('Shop', 50), pixel('Mail', 250), node('com.google.android.apps.nexuslauncher', 'Things', 'Folder: Things, 2 items', '', 450, 1300)],
          [[pixel('Alpha', 300)], [pixel('Beta', 300)]])
assert got == ({'Shop': 'com.shop', 'Mail': 'com.mail'}, [['com.a'], ['com.b']]), got
got = run([samsung('Shop', 50), samsung('Mail, 3 Benachrichtigungen', 250), samsung('Bed', 650), samsung('Dinge Ordner', 450, True)],
          [[samsung('Alpha', 300)], [samsung('Beta', 300)]])
assert got == ({'Shop': 'com.shop', 'Mail': 'com.mail', 'Bed': 'com.maker.bed'}, [['com.a'], ['com.b']]), got
print('ok')
