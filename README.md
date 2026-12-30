# Real Phone VR

Use your real Android phone inside VR on the **Steam Frame**. The headset tracks the phone you're holding, and its screen is drawn in VR exactly on top of it. Your apps, your touches and your phone's sound all work, with no PC needed: everything runs on the headset.

![Real Phone VR demo: the phone's screen drawn in VR on top of the real phone, seen through the headset's passthrough](docs/demo.gif)

*What you see in the headset. (This was recorded with an older version, which showed a marker pattern on the phone. Now the phone is black with six small lights.)*

Real Phone VR (called Phone Screen until December 2026) is an independent hobby project. It is not made by, or affiliated with, Valve or Google. It is experimental and works, but it isn't finished. Ideas and pull requests are very welcome. That's why it's here.

## How it works

The phone app makes the real screen black, with six small steady **lights**: one in each corner and one on each side. Your apps run on a hidden **virtual display** (through [scrcpy](https://github.com/Genymobile/scrcpy)'s server), and that hidden screen is what you see in VR. Touches on the real screen go to it.

| Source | What it gives |
|---|---|
| Headset tracking cameras ([Frametop](https://github.com/DeeJanuz/frametop)'s `ft-camd`) | Where the lights are. At least three must be seen at their known distances apart, on a screen that faces the headset. That gives the phone's place and its heading. |
| Phone motion sensors (game rotation vector, about 200 Hz) | How the phone is tilted and turned between camera pictures. |
| The same camera pictures | Your hand over the phone, cut out and drawn on the VR screen (in grey). |

- **A light under your finger goes dark**, so its glow doesn't hide the finger, and comes back when the finger leaves. Two at most: the others carry the tracking.
- **At the start only three lights shine.** Three corners fit only one way round, so the phone's heading is found from nothing. Then the others come on.
- **The side lights are at different heights**, so that no four lights look like another four.
- **When the phone's sensors go quiet** (Wi-Fi stutters), the lights give its whole turn until the readings are back.
- **The phone's Home and Recents buttons are off while tracking**, so a swipe on the black screen can't throw you out. Android's own bars can't be blocked, so the phone app sends them away again as soon as a swipe brings them up; their clock, icons and pull-down are off too. It all comes back when tracking stops. If it ever doesn't: `adb shell cmd statusbar send-disable-flag none`, or restart the phone.

The phone and the headset match clocks over a ping/pong exchange, so every reading is placed at its true moment. The headset pose is sampled at 200 Hz and interpolated to each camera picture's time.

## What you need

- A Steam Frame running SteamOS with SteamVR.
- [Frametop](https://github.com/DeeJanuz/frametop)'s camera broker `ft-camd` (in `hands/`). **Also apply `frametop-camd-exact-buffers.patch`** (see below).
- A `dev` distrobox with `adb` (`android-tools`) and Java (JDK 17 or newer), to build the phone app.
- An Android phone (Android 13 or newer) with wireless debugging paired to the headset. Developed on a Pixel 9 Pro XL (Android 16), but other phones should work: the app measures your phone itself (see [Other phones](#other-phones)).
- Optional: `clip-tts` on the PATH, for spoken status messages.

## Setup

On the Steam Frame, in this folder:

1. **Python side:** `./setup.sh` (Python venv, scrcpy server).
2. **Phone app:** either download `PhoneScreen-vN.apk` from the [Releases](https://github.com/MrDarkMoon/real-phone-vr/releases) page, or build it yourself:
   ```sh
   android/sdk-setup.sh                       # Android build tools (aapt2/zipalign through FEX on the ARM Frame)
   distrobox enter dev -- android/build.sh    # builds android/build/PhoneScreen.apk
   ```
   A self-built app is signed with your own key, so it can't install over a release one (uninstall that first).
3. **Wireless debugging:** on the phone, turn on Developer options, then Wireless debugging. Pair once from the Frame: `distrobox enter dev -- adb pair IP:PORT` (the phone shows both and a code). Check with `distrobox enter dev -- adb devices`. If two different phones are connected, set `PHONE_SERIAL`.
4. **Install the app:** `distrobox enter dev -- adb install PhoneScreen.apk`, or copy the APK to the phone and open it there.
5. **Background service:** `./install.sh`. It starts tracking whenever the phone app does.

### Other phones

You don't need to change any code for a different phone. When you press Start tracking, the app sends the Frame:

- the screen's size in pixels and its true pixel density (so its size in millimetres),
- its name.

The Frame saves these in `~/.config/phone-screen/phone.json` and writes them to the log (`~/.local/state/phone-screen/phone-screen.log`, a line starting `phone app tracking:`). Check that line: the millimetres should match your phone's real screen. If the phone reports a nonsense density, the Pixel's size is used and the log says so.

The corner lights are 54 mm apart across and 136 mm apart up and down, which suits a big phone. On a smaller screen some would fall off the edge: change `DOTS_MM` in `light.py` and `START` in `MainActivity.java` together.

## Use

Open **Real Phone VR** on the phone (version 12 and older are still called Phone Screen) and press **Start tracking**. The service starts the camera feed and the tracker, and your phone's screen appears in VR on the phone. To stop, hold three fingers on the screen for 2 seconds. About 15 seconds later everything is switched off and the headset is back to normal.

To run it by hand instead: `venv/bin/python -u phone_screen.py` (add `PHONE_REC=1` to record `~/.local/state/phone-screen/track.csv` for analysis).

## Working on the tracking without a Frame

`replay.py` replays a recorded `track.csv` through the position filter (`fusion.py`), with no headset or phone needed:

```sh
venv/bin/python replay.py track.csv                       # how well the recorded run went
venv/bin/python replay.py track.csv --set ACCEL_NOISE=2   # the same, with one of fusion.py's numbers changed
```

It prints how far the drawn screen was from where the cameras then saw the phone, in the recording and in the replay. Change `fusion.py` and run it again to see if your idea helps. Recordings are made on the Frame with `PHONE_REC=1`; share one in an issue if you'd like others to try. `light.py` run by itself tests the light finding on made-up pictures (it needs Frametop's camera calibration).

## Making a release

`./release.sh N` builds app version N into `dist/PhoneScreen-vN.apk` (with a sha256 file). `./release.sh N --publish` puts it on a GitHub Release (it asks first, and the commit must be pushed). Keep `~/.config/phone-screen/app-key.jks` safe: every release must be signed with the same key to install over the last one.

## The camera timing fix for ft-camd

`ft-camd` borrows the headset's camera buffers from XRService. After XRService restarts streaming, the buffer order is shuffled, and `ft-camd` had to guess which buffer held each new frame. For the two side (SLAM) cameras it often picked an older one, so frames were 0 to 250 ms older than their timestamps, at random. Anything tracked then jumped whenever the head moved.

The patch asks V4L2 (`VIDIOC_QUERYBUF`) which buffer each index holds, for every frame, so nothing is guessed. Static-phone tests went from 20 to 40 mm of wander during head movement to 4 to 5 mm. After rebuilding, `ft-camd` needs its capabilities again (`hands/run.sh caps`, or `sudo setcap cap_dac_read_search,cap_sys_ptrace,cap_perfmon=ep hands/build/ft-camd`).

## Files

| File | Job |
|---|---|
| `daemon.py`, `install.sh` | background service |
| `phone_screen.py` | main loop: overlay, fusion, everything together |
| `light.py`, `cameras.py`, `solve.py` | finding the lights in the headset's camera pictures |
| `hand.py` | your hand over the phone |
| `device.py` | the phone's screen size, as its app reports it |
| `fusion.py`, `sensors.py`, `headhist.py` | Kalman filter, phone sensors, head-pose history |
| `replay.py` | replays a recorded track through the filter offline |
| `record_demo.sh` | records what you see in the headset and makes the README's GIF |
| `release.sh` | builds the phone app for a GitHub Release |
| `phonelink.py`, `android/` | the phone app and its link (adb reverse, port 8778) |
| `video.py`, `sharedtex.py`, `home.py` | scrcpy virtual display, sound, DMA-BUF overlay texture, VR home screen |

## Known problems and ideas

- The hand is grey: the headset's tracking cameras don't see colour.
- If a hand covers so many lights that fewer than three are left and the phone moves, the screen hides. Once it's lost, it takes four to find it again.
- The VR home screen is a static copy of the real one (`homecap.py`), because Android only runs the real launcher on the main display.

## Credits

[scrcpy](https://github.com/Genymobile/scrcpy) (Apache 2.0) for the phone's screen, input and sound. [Frametop](https://github.com/DeeJanuz/frametop) (MIT) for the camera broker and calibration. [OpenCV](https://opencv.org). [PyAV](https://github.com/PyAV-Org/PyAV) and [pyopenvr](https://github.com/cmbruns/pyopenvr).

## License

MIT
