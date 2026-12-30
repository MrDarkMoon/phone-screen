package app.phonescreen;

import android.app.Activity;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Rect;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.window.OnBackInvokedCallback;
import android.window.OnBackInvokedDispatcher;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

/**
 * Real Phone VR's phone side. One button: Start tracking. Then the screen goes black but for a
 * steady light in each corner, which the headset's cameras find, and the app sends the Frame
 * how the phone is turned and every touch, over adb (adb reverse tcp:8778 brings
 * 127.0.0.1:8778 to the Frame).
 *
 * Lines it sends:  hello W H XDPI YDPI px=WxH dpi=D name=MODEL  (the real screen, in pixels, and its density)
 *                  | r T x y z w (game rotation vector) | t ACTION ID X Y P | pong N T | stopped
 *                  | debugging mine  (this app switched Wi-Fi debugging on: the Frame switches it off at the end)
 *                  | bt TOKEN (its Bluetooth link listens) | torch 0/1 (the flashlight, when it changes)
 * Lines it reads:  blocker MIN (Samsung's Auto Blocker switches itself on in so many minutes; -1: it doesn't)
 *                  | ping N | start | stop | torch 0/1 | bright B (the screen's brightness while tracking, 0-1)
 *                  | dots X Y D [X Y D ...]  the lights to show: X right and Y above the screen's centre, D wide, mm
 * T is the sensor's own time (elapsedRealtimeNanos); ping/pong lets the Frame match clocks.
 *
 * While tracking, the sensor readings also go over Bluetooth, as the Wi-Fi stalls at times: the
 * Frame uses whichever comes first. No pairing: the Frame asks the phone for our service's channel (SDP),
 * connects and says "hi TOKEN".
 */
public class MainActivity extends Activity implements SensorEventListener {
    static final int PORT = 8778;
    final Handler ui = new Handler(Looper.getMainLooper());
    final LinkedBlockingQueue<String> out = new LinkedBlockingQueue<>(2000);
    volatile boolean connected = false;
    volatile boolean tracking = false;
    volatile boolean mine = false;          // we switched Wi-Fi debugging on
    volatile float bright = 1f;
    final LinkedBlockingQueue<String> btOut = new LinkedBlockingQueue<>(100);
    volatile boolean btConnected = false;
    volatile android.bluetooth.BluetoothServerSocket btServer;
    volatile String btWhere = null;                 // "bt TOKEN", once it listens
    android.hardware.camera2.CameraManager cam;
    volatile String torchId = null;                 // the camera with the flashlight
    volatile boolean torchOn = false;
    SensorManager sm;
    android.net.wifi.WifiManager.WifiLock wifi;     // while tracking: no dozing between packets
    LightView lights;
    LinearLayout startScreen;
    TextView status;
    Button settings;                        // to where Samsung's Auto Blocker is
    volatile long blockerAt = -1;           // when it comes back on (elapsedRealtime), as the Frame saw it
    volatile boolean refused = false;       // Wi-Fi debugging didn't stay on: that's what it does
    volatile String debugging = "";         // what became of switching Wi-Fi debugging on
    final OnBackInvokedCallback ignoreBack = () -> { };     // back gestures are for the VR screen

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        sm = (SensorManager) getSystemService(Context.SENSOR_SERVICE);
        wifi = ((android.net.wifi.WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE))
            .createWifiLock(android.net.wifi.WifiManager.WIFI_MODE_FULL_LOW_LATENCY, "phonescreen:tracking");
        wifi.setReferenceCounted(false);
        cam = (android.hardware.camera2.CameraManager) getSystemService(Context.CAMERA_SERVICE);
        cam.registerTorchCallback(torch, ui);
        if (checkSelfPermission(android.Manifest.permission.BLUETOOTH_CONNECT) != android.content.pm.PackageManager.PERMISSION_GRANTED)
            requestPermissions(new String[] {android.Manifest.permission.BLUETOOTH_CONNECT}, 1);
        FrameLayout root = new FrameLayout(this);
        lights = new LightView(this);
        lights.setVisibility(View.GONE);
        root.addView(lights);

        startScreen = new LinearLayout(this);
        startScreen.setOrientation(LinearLayout.VERTICAL);
        startScreen.setGravity(Gravity.CENTER);
        startScreen.setBackgroundColor(Color.rgb(24, 28, 36));
        TextView title = new TextView(this);
        String version = "";
        try {
            version = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (android.content.pm.PackageManager.NameNotFoundException e) { }
        title.setText("Real Phone VR " + version);
        title.setTextSize(30);
        title.setTextColor(Color.WHITE);
        title.setGravity(Gravity.CENTER);
        Button go = new Button(this);
        go.setText(tr("Start tracking", "Tracking starten"));
        go.setTextSize(28);
        go.setAllCaps(false);
        go.setPadding(60, 40, 60, 40);
        go.setOnClickListener(v -> startOrWarn());
        status = new TextView(this);
        status.setTextSize(20);
        status.setTextColor(Color.LTGRAY);
        status.setGravity(Gravity.CENTER);
        status.setPadding(40, 50, 40, 0);
        TextView help = new TextView(this);
        help.setText(tr("To stop: hold three fingers on the screen for two seconds.",
                        "Beenden: drei Finger zwei Sekunden auf das Display halten."));
        help.setTextSize(18);
        help.setTextColor(Color.GRAY);
        help.setGravity(Gravity.CENTER);
        help.setPadding(60, 60, 60, 0);
        startScreen.addView(title);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-2, -2);
        lp.topMargin = 80;
        startScreen.addView(go, lp);
        startScreen.addView(status);
        settings = new Button(this);
        settings.setText(tr("Open security settings", "Sicherheitseinstellungen öffnen"));
        settings.setAllCaps(false);
        settings.setVisibility(View.GONE);
        settings.setOnClickListener(v -> openSecurity());
        startScreen.addView(settings, new LinearLayout.LayoutParams(-2, -2));
        startScreen.addView(help);
        root.addView(startScreen);
        setContentView(root);
        showStatus();

        new Thread(this::linkLoop, "link").start();
        new Thread(this::btLoop, "bluetooth").start();
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        cam.unregisterTorchCallback(torch);
        System.exit(0);         // its threads would go on, beside those of the next start
    }

    // ---- the flashlight, for the pull-down in VR

    final android.hardware.camera2.CameraManager.TorchCallback torch = new android.hardware.camera2.CameraManager.TorchCallback() {
        @Override
        public void onTorchModeChanged(String id, boolean on) {
            if (torchId != null && !torchId.equals(id)) return;
            torchId = id;
            torchOn = on;
            sendTorch();
        }
    };

    void sendTorch() {
        if (torchId != null) send("torch " + (torchOn ? 1 : 0));
    }

    void setTorch(boolean on) {
        try {
            if (torchId != null) cam.setTorchMode(torchId, on);
        } catch (Exception e) {
            sendTorch();        // the camera is in use: say it's still as it was
        }
    }

    void showStatus() {
        if (!debugOn()) mine = false;       // off since: if it's on again later, that wasn't us
        String now = tr("Wi-Fi debugging: ", "Debugging über WLAN: ") + (debugOn() ? tr("on", "an") : tr("off", "aus"))
            + (mayDebug() ? "" : tr("\nNot allowed to switch it on: run the setup on the Frame",
                                    "\nDarf es nicht einschalten: Setup auf der Frame starten"));
        ui.post(() -> status.setText((connected ? tr("Connected to the Frame", "Mit der Frame verbunden")
            : tr("Waiting for the Frame…", "Warte auf die Frame…")) + "\n" + now + debugging + blocker()));
        ui.post(() -> settings.setVisibility(blocked() || blockedIn() >= 0 ? View.VISIBLE : View.GONE));
    }

    static String tr(String en, String de) {
        return java.util.Locale.getDefault().getLanguage().equals("de") ? de : en;
    }

    // ---- Samsung's Auto Blocker: while it's on, there's no Wi-Fi debugging. There's no exception an app
    // could ask for, and switching the protection off is for the phone's owner alone: so we only look, and say it.

    // Samsung doesn't let apps read its state. What it does shows, though; and the Frame can read it.

    boolean blocked() {
        return refused && !debugOn();
    }

    /** Minutes until it switches itself on again, or -1 if it won't, or nobody knows. */
    long blockedIn() {
        long left = blockerAt - SystemClock.elapsedRealtime();
        return blockerAt < 0 || left < 0 ? -1 : left / 60000;
    }

    String blocker() {
        if (blocked()) return tr("\n\nThe phone blocks Wi-Fi debugging. On a Samsung, Auto Blocker is probably on.",
                                 "\n\nDas Handy blockiert das Debugging. Wahrscheinlich ist die Automatische Sperre an.");
        long left = blockedIn();
        return left < 0 ? "" : tr("\n\nAuto Blocker comes back on in " + left + " min and will end the tracking.",
                                  "\n\nDie Automatische Sperre geht in " + left + " min wieder an und beendet dann das Tracking.");
    }

    void openSecurity() {
        try {
            startActivity(new android.content.Intent(Settings.ACTION_SECURITY_SETTINGS));
        } catch (android.content.ActivityNotFoundException e) {
            startActivity(new android.content.Intent(Settings.ACTION_SETTINGS));
        }
    }

    void startOrWarn() {
        if (blocked()) warn();
        else start();
    }

    void warn() {
        new android.app.AlertDialog.Builder(this)
            .setTitle(tr("Wi-Fi debugging is blocked", "Debugging ist blockiert"))
            .setMessage(tr("Probably by Samsung's Auto Blocker. It also needs Wi-Fi. You can switch it off under Security and privacy > "
                           + "Auto Blocker. It protects your phone, so switch it back on afterwards.",
                           "Wahrscheinlich durch die Automatische Sperre. Auch ohne WLAN geht es nicht. Ausschalten kannst du die Sperre unter "
                           + "Sicherheit und Datenschutz > Automatische Sperre. Sie schützt dein Handy, also danach wieder einschalten."))
            .setPositiveButton(tr("Open settings", "Einstellungen öffnen"), (d, w) -> openSecurity())
            .setNeutralButton(tr("Try again", "Nochmal versuchen"), (d, w) -> start())
            .setNegativeButton(tr("Cancel", "Abbrechen"), null)
            .show();
    }

    boolean mayDebug() {
        return checkSelfPermission(android.Manifest.permission.WRITE_SECURE_SETTINGS)
            == android.content.pm.PackageManager.PERMISSION_GRANTED;
    }

    boolean debugOn() {
        return Settings.Global.getInt(getContentResolver(), "adb_wifi_enabled", 0) == 1;
    }

    @Override
    protected void onResume() {
        super.onResume();
        showStatus();
    }

    void start() {
        if (tracking) return;
        tracking = true;
        lights.dots = LightView.START;
        startScreen.setVisibility(View.GONE);
        lights.setVisibility(View.VISIBLE);
        lights.invalidate();
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        brightness(bright);
        wifi.acquire();
        WindowInsetsController c = getWindow().getInsetsController();
        if (c != null) {
            c.hide(WindowInsets.Type.systemBars());
            c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
        }
        getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
            OnBackInvokedDispatcher.PRIORITY_DEFAULT, ignoreBack);
        Sensor rot = sm.getDefaultSensor(Sensor.TYPE_GAME_ROTATION_VECTOR);
        if (rot != null) sm.registerListener(this, rot, 5000);
        sendHello();
        closeBt();              // listen afresh, now that we track
        new Thread(this::debuggingOn, "debugging").start();
    }

    /** Wi-Fi debugging on, if it's off and we may (the Frame's setup grants it). The Frame
     *  switches it off again: only it knows when it has put the phone's Home button back. */
    void debuggingOn() {
        if (!mayDebug()) return;
        try {
            if (debugOn()) {
                refused = false;
                return;
            }
            Settings.Global.putInt(getContentResolver(), "adb_wifi_enabled", 1);
            mine = true;
            SystemClock.sleep(1500);
            refused = !debugOn();
            debugging = debugOn() ? tr("\nSwitched on by the app", "\nVon der App eingeschaltet")
                                  : tr("\nThe phone switched it off again", "\nDas Handy hat es wieder ausgeschaltet");
        } catch (RuntimeException e) {      // the phone's maker doesn't allow it: it stays a switch in the settings
            refused = true;
            debugging = tr("\nThe phone refused: ", "\nDas Handy lehnt ab: ") + e.getMessage();
        }
        showStatus();
        if (refused) ui.post(() -> {        // no use going on with a black screen
            if (!tracking || connected) return;
            stop();
            if (!isFinishing()) warn();
        });
    }

    void stop() {
        if (!tracking) return;
        tracking = false;
        sm.unregisterListener(this);
        wifi.release();
        closeBt();
        ui.removeCallbacks(barsAway);
        getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(ignoreBack);
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        brightness(WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE);
        WindowInsetsController c = getWindow().getInsetsController();
        if (c != null) c.show(WindowInsets.Type.systemBars());
        lights.setVisibility(View.GONE);
        startScreen.setVisibility(View.VISIBLE);
        send("stopped");
    }

    @Override
    protected void onPause() {
        super.onPause();
        stop();         // screen off or another app came up: nothing to track
    }

    // Android shows its bars for some seconds after any swipe from the top or bottom edge, whatever an
    // app asks for. But it drops them at once when the app itself asks for them; then they can be hidden.
    final Runnable barsAway = () -> {
        WindowInsetsController c = getWindow().getInsetsController();
        if (c == null || !tracking) return;
        c.show(WindowInsets.Type.systemBars());
        ui.postDelayed(() -> { if (tracking) c.hide(WindowInsets.Type.systemBars()); }, 30);
    };

    void brightness(float b) {
        WindowManager.LayoutParams lp = getWindow().getAttributes();
        lp.screenBrightness = b;
        getWindow().setAttributes(lp);
    }

    void sendHello() {
        android.util.DisplayMetrics dm = getResources().getDisplayMetrics();
        Rect scr = getWindowManager().getMaximumWindowMetrics().getBounds();
        int w = scr.width(), h = scr.height();
        send("hello " + w + " " + h + " " + dm.xdpi + " " + dm.ydpi + " px=" + w + "x" + h
             + " dpi=" + dm.densityDpi + " app=" + version() + " name=" + android.os.Build.MODEL.replaceAll("\\s+", "_"));
        if (mine) send("debugging mine");
    }

    int version() {
        try {
            return (int) getPackageManager().getPackageInfo(getPackageName(), 0).getLongVersionCode();
        } catch (Exception e) {
            return 0;
        }
    }

    void send(String line) {
        if (connected) out.offer(line);
    }

    // ---- sensors

    @Override
    public void onSensorChanged(SensorEvent e) {
        float[] v = e.values;
        String line = "r " + e.timestamp + " " + v[0] + " " + v[1] + " " + v[2] + " " + (v.length > 3 ? v[3] : -1);
        send(line);
        if (btConnected) {
            while (!btOut.offer(line)) btOut.poll();        // behind: the newest matter most
        }
    }

    @Override
    public void onAccuracyChanged(Sensor s, int a) { }

    // ---- the link to the Frame

    void linkLoop() {
        while (true) {
            try (Socket s = new Socket()) {
                s.connect(new InetSocketAddress("127.0.0.1", PORT), 2000);
                s.setTcpNoDelay(true);
                out.clear();
                connected = true;
                showStatus();
                if (tracking) sendHello();
                sendTorch();
                String where = btWhere;
                if (where != null) send(where);
                Thread reader = new Thread(() -> readLoop(s), "link-read");
                reader.start();
                OutputStream os = s.getOutputStream();
                List<String> batch = new ArrayList<>();
                while (!s.isClosed()) {
                    String first = out.poll(500, TimeUnit.MILLISECONDS);
                    if (first == null) continue;
                    batch.clear();
                    batch.add(first);
                    out.drainTo(batch);
                    StringBuilder sb = new StringBuilder();
                    for (String l : batch) sb.append(l).append('\n');
                    os.write(sb.toString().getBytes(StandardCharsets.UTF_8));
                    os.flush();
                }
            } catch (Exception e) {
                // the Frame's side isn't running, or adb reverse isn't set up yet
            }
            if (connected) {
                connected = false;
                showStatus();
            }
            SystemClock.sleep(1000);
            if (tracking && !connected) debuggingOn();
        }
    }

    void readLoop(Socket s) {
        try {
            BufferedReader in = new BufferedReader(new InputStreamReader(s.getInputStream(), StandardCharsets.UTF_8));
            String line;
            while ((line = in.readLine()) != null) {
                String[] w = line.trim().split(" ");
                if (w[0].equals("ping") && w.length > 1) {
                    send("pong " + w[1] + " " + SystemClock.elapsedRealtimeNanos());
                } else if (w[0].equals("dots") && w.length > 3) {
                    float[] d = new float[(w.length - 1) / 3 * 3];
                    for (int i = 0; i < d.length; i++) d[i] = Float.parseFloat(w[i + 1]);
                    ui.post(() -> lights.setDots(d));
                } else if (w[0].equals("blocker") && w.length > 1) {
                    long min = Long.parseLong(w[1]);
                    blockerAt = min < 0 ? -1 : SystemClock.elapsedRealtime() + min * 60000;
                    showStatus();
                } else if (w[0].equals("bright") && w.length > 1) {
                    bright = Math.max(0.05f, Math.min(1f, Float.parseFloat(w[1])));
                    ui.post(() -> { if (tracking) brightness(bright); });
                } else if (w[0].equals("start")) {
                    ui.post(this::start);
                } else if (w[0].equals("torch") && w.length > 1) {
                    ui.post(() -> setTorch(w[1].equals("1")));
                } else if (w[0].equals("stop")) {
                    ui.post(this::stop);
                }
            }
        } catch (Exception e) {
            // closed
        }
        try { s.close(); } catch (Exception e) { }
    }

    // ---- the same readings over Bluetooth

    void closeBt() {
        android.bluetooth.BluetoothServerSocket b = btServer;
        try { if (b != null) b.close(); } catch (Exception e) { }
    }

    void btLoop() {
        while (true) {
            if (!tracking) {
                SystemClock.sleep(200);
                continue;
            }
            try {
                android.bluetooth.BluetoothAdapter a = ((android.bluetooth.BluetoothManager) getSystemService(Context.BLUETOOTH_SERVICE)).getAdapter();
                if (a == null || !a.isEnabled()) throw new java.io.IOException("Bluetooth is off");
                try (android.bluetooth.BluetoothServerSocket server = a.listenUsingInsecureRfcommWithServiceRecord(
                        "Real Phone VR", java.util.UUID.fromString("5c3a7c1e-3c0b-4c55-9d53-8f1a7b0e2d13"))) {
                    btServer = server;
                    String token = Long.toHexString(new java.security.SecureRandom().nextLong());
                    btWhere = "bt " + token;
                    send(btWhere);
                    while (tracking) {
                        try (android.bluetooth.BluetoothSocket s = server.accept()) {
                            btServe(s, token);
                        }
                    }
                }
            } catch (Exception e) {
                // off, not allowed, or tracking has stopped: Wi-Fi alone does it too
            }
            btServer = null;
            btWhere = null;
            SystemClock.sleep(tracking ? 2000 : 200);
        }
    }

    void btServe(android.bluetooth.BluetoothSocket s, String token) throws Exception {
        BufferedReader in = new BufferedReader(new InputStreamReader(s.getInputStream(), StandardCharsets.UTF_8));
        // somebody who connects and says nothing mustn't keep the Frame out
        Runnable late = () -> { try { s.close(); } catch (Exception e) { } };
        ui.postDelayed(late, 3000);
        String hi = in.readLine();
        ui.removeCallbacks(late);
        if (!("hi " + token).equals(hi)) return;
        btOut.clear();
        btConnected = true;
        Thread reader = new Thread(() -> {
            try {
                String line;
                while ((line = in.readLine()) != null) {
                    if (line.startsWith("ping ")) btOut.offer("pong " + line.substring(5).trim() + " " + SystemClock.elapsedRealtimeNanos());
                }
            } catch (Exception e) { }
            btConnected = false;
        }, "bluetooth-read");
        reader.start();
        try {
            OutputStream os = s.getOutputStream();
            List<String> batch = new ArrayList<>();
            while (tracking && btConnected) {
                String first = btOut.poll(500, TimeUnit.MILLISECONDS);
                if (first == null) continue;
                batch.clear();
                batch.add(first);
                btOut.drainTo(batch);
                os.write((String.join("\n", batch) + "\n").getBytes(StandardCharsets.UTF_8));
                os.flush();
            }
        } finally {
            btConnected = false;
        }
    }

    // ---- the lights, and the touches on the black screen

    class LightView extends View {
        // until the Frame says which: three corners, so it can tell which way round the phone is
        static final float[] START = {-27, 68, 8, 27, 68, 8, -27, -68, 6};
        final Paint white = new Paint(Paint.ANTI_ALIAS_FLAG);
        float[] dots = START;           // x, y, width of each, mm
        long threeSince = 0;
        final float[] downY = new float[32];        // by pointer id: where it touched down, and when
        final long[] downAt = new long[32];
        final boolean[] edge = new boolean[32];     // it started where Android looks for swipes

        LightView(Context c) {
            super(c);
            white.setColor(Color.WHITE);
        }

        void setDots(float[] d) {
            dots = d;
            invalidate();
        }

        @Override
        protected void onLayout(boolean changed, int l, int t, int r, int b) {
            super.onLayout(changed, l, t, r, b);
            // keep the side edges for the VR screen's back swipe, not Android's
            int h = getHeight(), w = getWidth(), band = (int) (200 * getResources().getDisplayMetrics().density);
            List<Rect> ex = new ArrayList<>();
            ex.add(new Rect(0, h / 2 - band / 2, 60, h / 2 + band / 2));
            ex.add(new Rect(w - 60, h / 2 - band / 2, w, h / 2 + band / 2));
            setSystemGestureExclusionRects(ex);
        }

        @Override
        protected void onDraw(Canvas g) {
            g.drawColor(Color.BLACK);
            // true millimetres (the panel's own pixel density) from the real screen's centre, even
            // if this view doesn't cover all of it
            android.util.DisplayMetrics dm = getResources().getDisplayMetrics();
            float px = dm.xdpi / 25.4f, py = dm.ydpi / 25.4f;
            Rect scr = getWindowManager().getMaximumWindowMetrics().getBounds();
            int[] at = new int[2];
            getLocationOnScreen(at);
            for (int i = 0; i + 2 < dots.length; i += 3) {
                float cx = scr.width() / 2f - at[0] + dots[i] * px, cy = scr.height() / 2f - at[1] - dots[i + 1] * py;
                float rx = dots[i + 2] * px / 2, ry = dots[i + 2] * py / 2;
                g.drawOval(cx - rx, cy - ry, cx + rx, cy + ry, white);
            }
        }

        @Override
        public boolean onTouchEvent(MotionEvent e) {
            int a = e.getActionMasked();
            watchEdges(e, a);
            String act;
            switch (a) {
                case MotionEvent.ACTION_DOWN: case MotionEvent.ACTION_POINTER_DOWN: act = "down"; break;
                case MotionEvent.ACTION_UP: case MotionEvent.ACTION_POINTER_UP:
                case MotionEvent.ACTION_CANCEL: act = "up"; break;
                case MotionEvent.ACTION_MOVE: act = "move"; break;
                default: return true;
            }
            float w = getWidth(), h = getHeight();
            if (act.equals("move") || a == MotionEvent.ACTION_CANCEL) {
                for (int i = 0; i < e.getPointerCount(); i++) sendTouch(act, e, i, w, h);
            } else {
                sendTouch(act, e, e.getActionIndex(), w, h);
            }
            // three fingers held still for two seconds: stop
            if (e.getPointerCount() >= 3 && a != MotionEvent.ACTION_UP && a != MotionEvent.ACTION_CANCEL) {
                if (threeSince == 0) threeSince = SystemClock.uptimeMillis();
                else if (SystemClock.uptimeMillis() - threeSince > 2000) { threeSince = 0; stop(); }
            } else {
                threeSince = 0;
            }
            return true;
        }

        /** A swipe that makes Android show its bars (as its SystemGesturesPointerEventListener sees it). */
        void watchEdges(MotionEvent e, int a) {
            float mm = getResources().getDisplayMetrics().ydpi / 25.4f;
            if (a == MotionEvent.ACTION_DOWN || a == MotionEvent.ACTION_POINTER_DOWN) {
                int i = e.getActionIndex(), id = e.getPointerId(i);
                if (id >= 32) return;
                downY[id] = e.getY(i);
                downAt[id] = e.getEventTime();
                edge[id] = e.getY(i) < 14 * mm || e.getY(i) > getHeight() - 6 * mm;
            } else if (a == MotionEvent.ACTION_MOVE) {
                for (int i = 0; i < e.getPointerCount(); i++) {
                    int id = e.getPointerId(i);
                    if (id >= 32 || !edge[id] || Math.abs(e.getY(i) - downY[id]) < 3 * mm) continue;
                    edge[id] = false;
                    if (e.getEventTime() - downAt[id] > 600) continue;
                    ui.removeCallbacks(barsAway);
                    ui.postDelayed(barsAway, 40);       // once Android has brought them up...
                    ui.postDelayed(barsAway, 400);      // ...and again, in case it was slower than that
                }
            }
        }

        void sendTouch(String act, MotionEvent e, int i, float w, float h) {
            send("t " + act + " " + e.getPointerId(i) + " " + (e.getX(i) / w) + " " + (e.getY(i) / h)
                 + " " + Math.max(0.05f, Math.min(1f, e.getPressure(i))));
        }
    }
}
