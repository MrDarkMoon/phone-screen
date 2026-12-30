"""The link to Real Phone VR's own phone app (android/): one connection for the lights on its
screen, its motion sensors and its touches.

The app connects to 127.0.0.1:8778 on the phone; adb reverse brings that here. Sensor
readings carry the phone's own clock (elapsedRealtimeNanos). Every half second we ping;
the reply with the shortest round trip says best where the phone's clock is against
ours, so readings are put onto our clock by their true measuring time.

The Wi-Fi stalls at times, so the readings come over Bluetooth too, on a link of their own
(the app says where it listens), and whichever copy arrives first is used. It needs no
pairing, and without it everything works as before.
"""
import collections
import re
import socket
import struct
import threading
import time
import uuid

from phonevr.phone import device, video
from phonevr.tracking import sensors

PORT = 8778
SERVICE = uuid.UUID('5c3a7c1e-3c0b-4c55-9d53-8f1a7b0e2d13')     # the phone app's Bluetooth service


def rfcomm_channel(address, service=SERVICE, timeout=8):
    """The Bluetooth channel where a phone's service listens, asked from the phone (SDP: Bluetooth
    Core, Vol 3, Part B), or None if the service isn't there."""
    s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP)
    s.settimeout(timeout)
    try:
        s.connect((address, 1))
        found, more = b'', b'\0'
        while more != b'\0' or not found:
            # the services with this UUID; of each, attribute 4: the protocols it's reached by
            body = b'\x35\x11\x1c' + service.bytes + struct.pack('>H', 1000) + b'\x35\x03\x09\x00\x04' + more
            s.send(struct.pack('>BHH', 6, 1, len(body)) + body)
            r = s.recv(2048)
            if len(r) < 8 or r[0] != 7:
                return None
            n = struct.unpack('>H', r[5:7])[0]
            found += r[7:7 + n]
            more = r[7 + n:] or b'\0'
            if not n:
                break
    finally:
        s.close()
    # RFCOMM (UUID 0003), then its channel, a one-byte number
    m = re.search(b'\x19\x00\x03\x08(.)', found, re.S)
    return m.group(1)[0] if m else None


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
        self.newest = 0             # the phone's time of the newest reading: later copies are dropped
        self.first = collections.Counter()      # how many readings each link brought first, for the log
        self.gap = 0.0              # the longest wait between two new readings, s, for the log
        self.torch = None           # the phone's flashlight: on, off, or None if we don't know
        self.bt_token = None        # the app listens on Bluetooth, and wants to hear this first
        self.bt = None
        threading.Thread(target=self._serve, daemon=True).start()
        threading.Thread(target=self._ping, daemon=True).start()
        threading.Thread(target=self._bluetooth, daemon=True).start()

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
            self.tracking, self.bt_token = False, None
            self.log('phone app disconnected')

    def _ping(self):
        while True:
            time.sleep(0.5)
            self.send('ping %d' % time.monotonic_ns())
            b = self.bt
            if b:
                try:
                    b.send(b'ping %d\n' % time.monotonic_ns())
                except OSError:
                    pass

    def _bluetooth(self):
        wait, told = 2, None
        while True:
            time.sleep(wait)
            token = self.bt_token
            if token is None or not self.tracking:
                wait, told = 1, None
                continue
            s = None
            try:
                address = self._address()
                channel = rfcomm_channel(address)
                if channel is None:
                    raise ValueError("the phone app isn't listening")
                s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
                s.settimeout(8)
                s.connect((address, channel))
                s.sendall(b'hi %s\n' % token.encode())
                s.settimeout(3)             # pings are answered twice a second
                self.bt = s
                self.log('Bluetooth: connected')
                wait = 1
                self._read(s, 'Bluetooth')
                self.log('Bluetooth: closed')
            except (OSError, ValueError) as e:
                if str(e) != told:          # said once, not at every try
                    told = str(e)
                    self.log('Bluetooth: %s; Wi-Fi alone for now' % e)
                wait = min(wait * 2, 30)
            finally:
                self.bt = None
                if s:
                    s.close()

    @staticmethod
    def _address():
        out = video.adb('shell', 'settings get secure bluetooth_address', timeout=10).stdout.strip()
        if not re.fullmatch('([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', out):
            raise ValueError("the phone doesn't say its address")
        return out

    def _read(self, c, link='Wi-Fi'):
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
                    self._line(w, link)

    def _line(self, w, link='Wi-Fi'):
        kind = w[0]
        if kind == 'pong':
            sent, phone = int(w[1]), int(w[2])
            now = time.monotonic_ns()
            self.pings.append(((now - sent) / 1e9, (sent + now) / 2e9 - phone / 1e9))
            self.offset = min(self.pings)[1]
        elif kind == 'r' and self.offset is not None:     # until the first pong, readings can't be placed
            if int(w[1]) <= self.newest:
                return
            self.newest = int(w[1])
            self.first[link] += 1
            if self.when:
                self.gap = max(self.gap, time.monotonic() - self.when)
            self.rotation(self.newest / 1e9 + self.offset, *(float(v) for v in w[2:6]))
        elif link != 'Wi-Fi':
            return                          # only readings and pongs come over Bluetooth
        elif kind == 'bt':
            self.bt_token = w[-1]
        elif kind == 'torch':
            self.torch = w[1] == '1'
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
            self.newest, self.when = 0, 0.0
            self.starts += 1
            self.tracking = True
            self.lent = False
            self.log('phone app tracking: %s%s' % (phone.describe(), ''.join('; ' + n for n in notes)))
        elif kind == 'debugging':
            self.lent = True
        elif kind == 'stopped':
            self.tracking = False
            self.log('phone app stopped tracking')
