"""The link to Real Phone VR's own phone app (android/): one connection for the lights on its
screen, its motion sensors and its touches.

The app connects to 127.0.0.1:8778 on the phone; adb reverse brings that here. Sensor
readings carry the phone's own clock (elapsedRealtimeNanos). Every half second we ping;
the reply with the shortest round trip says best where the phone's clock is against
ours, so readings are put onto our clock by their true measuring time.
"""
import collections
import socket
import threading
import time

from phonevr.phone import device
from phonevr.tracking import sensors

PORT = 8778


class PhoneLink(sensors.PhoneSensors):
    def __init__(self, log=print, on_touch=None, on_phone=None):
        super().__init__()
        self.log = log
        self.on_touch = on_touch    # called with (down/move/up, pointer, x, y, pressure), x and y 0-1
        self.on_phone = on_phone    # called with the phone (device.Phone) when a different one says hello
        self.conn = None
        self.lock = threading.Lock()
        self.tracking = False
        self.lent = False           # the phone app switched Wi-Fi debugging on for this session
        self.starts = 0             # times the app has started tracking: its heading may be new each time
        self.pings = collections.deque(maxlen=60)       # (round trip, offset) of the last ~30 s
        self.offset = None          # our time minus the phone's, seconds
        threading.Thread(target=self._serve, daemon=True).start()
        threading.Thread(target=self._ping, daemon=True).start()

    @property
    def connected(self):
        return self.conn is not None

    def send(self, line):
        with self.lock:
            c = self.conn
            if c is None:
                return
            try:
                c.sendall((line + '\n').encode())
            except OSError:
                pass

    # ---- the connection

    def _serve(self):
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(('127.0.0.1', PORT))
        srv.listen(1)
        while True:
            c, _ = srv.accept()
            c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with self.lock:
                if self.conn is not None:
                    self.conn.close()
                self.conn = c
            self.pings.clear()
            self.offset = None
            self.log('phone app connected')
            try:
                self._read(c)
            except OSError:
                pass
            with self.lock:
                if self.conn is c:
                    self.conn = None
            self.tracking = False
            self.log('phone app disconnected')

    def _ping(self):
        while True:
            time.sleep(0.5)
            self.send('ping %d' % time.monotonic_ns())

    def _read(self, c):
        buf = b''
        while True:
            data = c.recv(65536)
            if not data:
                return
            buf += data
            *lines, buf = buf.split(b'\n')
            for line in lines:
                w = line.decode(errors='replace').split()
                if w:
                    self._line(w)

    def _line(self, w):
        kind = w[0]
        if kind == 'pong':
            sent, phone = int(w[1]), int(w[2])
            now = time.monotonic_ns()
            self.pings.append(((now - sent) / 1e9, (sent + now) / 2e9 - phone / 1e9))
            self.offset = min(self.pings)[1]
        elif kind == 'r' and self.offset is not None:     # until the first pong, readings can't be placed
            self.rotation(int(w[1]) / 1e9 + self.offset, *(float(v) for v in w[2:6]))
        elif kind == 't' and self.on_touch:
            self.on_touch(w[1], int(w[2]), float(w[3]), float(w[4]), float(w[5]))
        elif kind == 'hello':
            phone, notes = device.Phone.from_hello(w)
            if phone != device.current:
                device.current = phone
                phone.save()
                if self.on_phone:
                    self.on_phone(phone)
            self.history.clear()
            self.starts += 1
            self.tracking = True
            self.lent = False
            self.log('phone app tracking: %s%s' % (phone.describe(), ''.join('; ' + n for n in notes)))
        elif kind == 'debugging':
            self.lent = True
        elif kind == 'stopped':
            self.tracking = False
            self.log('phone app stopped tracking')
