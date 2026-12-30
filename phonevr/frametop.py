"""Where Frametop is: its camera broker (ft-camd) and its tools for the cameras' pictures. A
clone is in ~/frametop, a release in ~/.local/share/frametop/releases/current; the FRAMETOP
variable says otherwise."""
import os
from pathlib import Path

PLACES = [Path.home() / 'frametop', Path.home() / '.local/share/frametop/releases/current']


def find():
    """Its folder, or None if there's none with the parts we need."""
    chosen = os.environ.get('FRAMETOP')
    for d in [Path(chosen)] if chosen else PLACES:
        if (d / 'hands/tools/ring.py').is_file() and (d / 'hands/build/ft-camd').is_file():
            return d
    return None


HOME = find() or PLACES[0]
CAMD = HOME / 'hands/build/ft-camd'
