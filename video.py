"""The phone's screen as a stream of RGBA frames, and its sound, through adb and scrcpy's server.

The sound is the phone's whole output (raw 48 kHz stereo); while it's sent, the phone's
own speaker is quiet. It plays here through PipeWire, so it comes out of the headset."""
import os
import queue
import random
import shutil
import socket
import struct
import subprocess
import threading
import time

import av

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, 'scrcpy-server-v4.1')
SERVER_VERSION = '4.1'
# The phone's adb serial; unset, adb uses the one device it's connected to
PHONE = os.environ.get('PHONE_SERIAL', '')      # which phone; found by itself if adb lists it twice
CHOSEN = bool(PHONE)
PORT = 27183


def find_adb():
    """SteamOS has no adb of its own: ours comes with a release (adb/), else one on the PATH, else
    the one in a 'dev' distrobox."""
    ours = os.path.join(HERE, 'adb/adb')
    if os.access(ours, os.X_OK):
        return [ours]
    there = shutil.which('adb')
    return [there] if there else ['distrobox', 'enter', 'dev', '--', 'adb']


ADB = find_adb()


def adb_cmd(*args):
    return ADB + (['-s', PHONE] if PHONE else []) + list(args)


def start_server():
    """adb's own background server, apart from our service: systemd would stop it with us, and
    the phone would have to be found again."""
    if len(ADB) == 1:
        subprocess.run(['systemd-run', '--user', '--scope', '--quiet', '--collect'] + ADB + ['start-server'],
                       env=dict(os.environ, XDG_RUNTIME_DIR='/run/user/%d' % os.getuid()),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def adb(*args, **kw):
    global PHONE
    env = dict(os.environ, XDG_RUNTIME_DIR='/run/user/%d' % os.getuid())
    for go in range(2):
        r = subprocess.run(adb_cmd(*args), env=env, capture_output=True, text=True, **kw)
        lost = PHONE and not CHOSEN and r.returncode and ('not found' in r.stderr or 'offline' in r.stderr)
        if go or not (lost or 'more than one device' in r.stderr):
            break
        PHONE = pick_phone()
    return r


def pick_phone():
    """Which of adb's devices to use. After the phone's Wi-Fi debugging reconnects, the same
    phone can be listed twice: then the first that answers. Two different phones: '' (set
    PHONE_SERIAL)."""
    env = dict(os.environ, XDG_RUNTIME_DIR='/run/user/%d' % os.getuid())
    base = ADB
    out = subprocess.run(base + ['devices'], env=env, capture_output=True, text=True).stdout
    names = [line.split('\t')[0] for line in out.splitlines() if line.endswith('\tdevice')]
    answers = {}
    for n in sorted(names, key=lambda n: (' ' in n, n)):
        try:
            r = subprocess.run(base + ['-s', n, 'shell', 'getprop', 'ro.serialno'], env=env, capture_output=True,
                               text=True, timeout=5)
        except subprocess.TimeoutExpired:
            continue
        if r.returncode == 0 and r.stdout.strip():
            answers.setdefault(r.stdout.strip(), n)
    return next(iter(answers.values())) if len(answers) == 1 else ''


def adb_bytes(*args):
    env = dict(os.environ, XDG_RUNTIME_DIR='/run/user/%d' % os.getuid())
    return subprocess.run(adb_cmd(*args),
                          env=env, capture_output=True).stdout


class Shell:
    """One `adb shell` kept open for commands asked often: starting adb
    for each costs far more than the command itself. Started again if it dies."""

    def __init__(self):
        self.proc = None
        self.lines = None
        self.lock = threading.Lock()
        self.n = 0

    def _start(self):
        env = dict(os.environ, XDG_RUNTIME_DIR='/run/user/%d' % os.getuid())
        self.proc = subprocess.Popen(adb_cmd('shell'), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.lines = queue.Queue()
        threading.Thread(target=self._read, args=(self.proc, self.lines), daemon=True).start()

    @staticmethod
    def _read(proc, lines):
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)             # the shell ended

    def close(self):
        if self.proc:
            self.proc.kill()
            self.proc = None

    def run(self, cmd, timeout=5.0):
        """The command's output, or None if the phone didn't answer in time."""
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            self.n += 1
            end = '__phone_screen_%d__' % self.n
            try:
                self.proc.stdin.write('%s; echo %s\n' % (cmd, end))
                self.proc.stdin.flush()
            except OSError:
                self.close()
                return None
            out, t_end = [], time.monotonic() + timeout
            while True:
                try:
                    line = self.lines.get(timeout=max(0.0, t_end - time.monotonic()))
                except queue.Empty:
                    line = None
                if line is None:        # no answer, or the shell ended: start afresh next time
                    self.close()
                    return None
                if line.strip() == end:
                    return ''.join(out)
                out.append(line)


# Touch actions (Android MotionEvent)
DOWN, UP, MOVE = 0, 1, 2


class ButtonsOff:
    """The phone's own Home and Recents buttons off while we track, and its bars blank: a swipe on the black screen
    brings them up, and the next touch would leave the tracking. One adb shell holds them off
    and puts them back when it ends, however it ends (stopped, crashed, Wi-Fi gone)."""
    SCRIPT = ('trap "" HUP TERM; while :; do cmd statusbar send-disable-flag home recents statusbar-expansion notification-peek clock system-icons notification-icons; read -t 10 x; '
              '[ $? -eq 1 ] && break; done; cmd statusbar send-disable-flag none')

    def __init__(self, log=print):
        self.log, self.proc = log, None

    def set(self, off):
        running = self.proc is not None and self.proc.poll() is None
        if off and not running:
            env = dict(os.environ, XDG_RUNTIME_DIR='/run/user/%d' % os.getuid())
            self.proc = subprocess.Popen(adb_cmd('shell', self.SCRIPT),
                                         env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, start_new_session=True)
            self.log("the phone's Home and Recents buttons: off while tracking")
        elif not off and self.proc is not None:
            try:
                self.proc.stdin.close()         # the shell sees the end, and puts them back
            except OSError:
                pass
            self.proc = None
            self.log("the phone's Home and Recents buttons: back on")


class PhoneVideo:
    """With new_display ("WxH/dpi"), apps run on a virtual display that only VR shows, and
    the real screen stays free (for the tracking lights); touches are sent to it."""

    def __init__(self, max_size=1280, fps=30, bitrate=8_000_000, log=print, new_display=None, audio=False):
        self.max_size, self.fps, self.bitrate, self.log = max_size, fps, bitrate, log
        self.audio = audio
        self.new_display = new_display
        self.control = None
        self.control_lock = threading.Lock()
        self.frame = None           # (rgba bytes, width, height)
        self.frame_no = 0
        self.stop = False
        self.proc = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while not self.stop:
            try:
                self._session()
            except Exception as e:      # phone gone, screen off, Wi-Fi dropped...
                self.log('video: %s' % e)
            if self.proc:
                self.proc.kill()
                self.proc = None
            time.sleep(3)

    def _session(self):
        # a server left over from an earlier run (a crash, a restart) keeps capturing the
        # phone's sound, and then the sound stays on the phone: only ever run one
        adb('shell', 'pkill -f com.genymobile.scrcpy.Server')
        r = adb('push', SERVER, '/data/local/tmp/scrcpy-server.jar')
        if r.returncode:
            raise RuntimeError('push failed: ' + (r.stderr or r.stdout).strip())
        scid = '%08x' % random.getrandbits(31)
        adb('forward', '--remove', 'tcp:%d' % PORT)
        r = adb('forward', 'tcp:%d' % PORT, 'localabstract:scrcpy_' + scid)
        if r.returncode:
            raise RuntimeError('forward failed: ' + r.stderr.strip())
        env = dict(os.environ, XDG_RUNTIME_DIR='/run/user/%d' % os.getuid())
        self.proc = subprocess.Popen(
            adb_cmd('shell',
             'CLASSPATH=/data/local/tmp/scrcpy-server.jar', 'app_process', '/',
             'com.genymobile.scrcpy.Server', SERVER_VERSION, 'scid=' + scid, 'log_level=info',
             'tunnel_forward=true', 'raw_stream=true', 'send_dummy_byte=true') + (
                ['audio=true', 'audio_codec=raw', 'audio_source=output'] if self.audio else ['audio=false']) + [
             'video_codec=h264', 'max_size=%d' % self.max_size, 'max_fps=%d' % self.fps,
             'video_bit_rate=%d' % self.bitrate] + (
                ['control=true', 'new_display=' + self.new_display, 'display_ime_policy=local',
                 'vd_system_decorations=true'] if self.new_display else ['control=false']),
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # adb's forward accepts at once even before the server listens; then it closes.
        # Retry until the first byte (the server's dummy byte) arrives.
        sock, first = None, b''
        for _ in range(50):
            time.sleep(0.2)
            if self.proc.poll() is not None:
                raise RuntimeError('server exited')
            try:
                sock = socket.create_connection(('127.0.0.1', PORT), timeout=5)
                first = sock.recv(1)
            except OSError:
                first = b''
            if first:
                break
            if sock:
                sock.close()
                sock = None
        if not first:
            raise RuntimeError('no video socket')
        if self.audio:      # the sockets come in order: video, audio, control
            asock = socket.create_connection(('127.0.0.1', PORT), timeout=5)
            threading.Thread(target=self._play, args=(asock,), daemon=True).start()
        if self.new_display:
            self.control = socket.create_connection(('127.0.0.1', PORT), timeout=5)
            self.control.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.log('video: connected')
        sock.settimeout(None)
        self.sock = sock
        codec = av.CodecContext.create('h264', 'r')
        codec.thread_type = 'NONE'          # lowest latency
        data = None
        while not self.stop:
            if data is None:
                data = sock.recv(1 << 16)
            if not data:
                raise RuntimeError('stream ended')
            for packet in codec.parse(data):
                for f in codec.decode(packet):
                    img = f.to_ndarray(format='rgba')
                    self.frame = (img, f.width, f.height)
                    self.frame_no += 1
            data = None


    def _play(self, sock):
        sock.settimeout(None)
        player = subprocess.Popen(['pw-cat', '--playback', '--raw', '--format', 's16', '--rate', '48000', '--channels', '2',
                                   '--latency', '30ms', '--media-role', 'Game', '-'],
                                  stdin=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  env=dict(os.environ, XDG_RUNTIME_DIR='/run/user/%d' % os.getuid()))
        self.log('audio: playing')
        try:
            while True:
                data = sock.recv(1 << 14)
                if not data:
                    break
                player.stdin.write(data)
                player.stdin.flush()
        except (OSError, BrokenPipeError) as e:
            self.log('audio: %s' % e)
        finally:
            player.kill()
            sock.close()
            self.log('audio: stopped')

    def set_display(self, new_display):
        """A different size for the apps' display ("WxH/dpi"): the session starts again with it."""
        self.log('video: apps display now %s' % new_display)
        self.new_display = new_display
        if self.proc:
            self.proc.kill()            # the session ends; _run starts the next with the new size
        s = getattr(self, 'sock', None)
        if s:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def touch(self, action, pointer, nx, ny, pressure=1.0):
        """A touch at (nx, ny), 0-1 across the shown picture."""
        f, c = self.frame, self.control
        if f is None or c is None:
            return
        w, h = f[1], f[2]
        x = int(min(max(nx, 0.0), 1.0) * (w - 1))
        y = int(min(max(ny, 0.0), 1.0) * (h - 1))
        p = 0 if action == UP else min(0xffff, int(pressure * 0x10000))
        msg = struct.pack('>BBqiiHHHII', 2, action, pointer, x, y, w, h, p, 0, 0)
        with self.control_lock:
            try:
                c.sendall(msg)
            except OSError as e:
                self.log('control: %s' % e)


    def _send(self, msg):
        c = self.control
        if c is None:
            return
        with self.control_lock:
            try:
                c.sendall(msg)
            except OSError as e:
                self.log('control: %s' % e)

    def key(self, keycode):
        """Press and release an Android key (4 = BACK) on the apps' display."""
        for action in (0, 1):
            self._send(struct.pack('>BBiii', 0, action, keycode, 0, 0))

    def start_app(self, package):
        """Open an app on the apps' display."""
        name = package.encode()
        self._send(struct.pack('>BB', 16, len(name)) + name)


if __name__ == '__main__':
    v = PhoneVideo()
    t0 = time.time()
    while time.time() - t0 < 15:
        time.sleep(1)
        print(v.frame_no, v.frame and v.frame[1:])
    if v.frame:
        import cv2
        cv2.imwrite('phone.png',
                    cv2.cvtColor(v.frame[0], cv2.COLOR_RGBA2BGR))
