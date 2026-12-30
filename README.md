# Real Phone VR – Advanced Version

> **Based on [Real Phone VR](https://github.com/MrDarkMoon/real-phone-vr) by [MrDarkMoon](https://github.com/MrDarkMoon).** All credit for the original goes to MrDarkMoon.

## Install

On the Steam Frame, open a terminal, paste this and press Enter:

```bash
curl -fsSL 'https://sandbox.blankinternational.com/gitblank/file.php?path=Real-Phone-VR/get.sh' | bash
```

It downloads everything from GitBlank to `~/.local/share/real-phone-vr` and guides you through the setup, in English or German. It asks for your password (for the headset's cameras), the phone's pairing code and an unlocked phone. On the phone, have **wireless debugging** ready in the Developer options; on a Samsung, **Auto Blocker** has to be off for that.

Paste the same line again to **update**. If the original or another copy is already set up, it asks before taking its place.

To remove it:

```bash
~/.local/share/real-phone-vr/scripts/install.sh remove && rm -r ~/.local/share/real-phone-vr
```

## Improvements over the original

Compared with MrDarkMoon's version of 30 December 2026 (`dcd0033`), which made all of this possible:

| | Original | This version |
|---|---|---|
| **Setup** | step by step, by hand | one line to copy and paste, then guided, in English or German |
| **`adb`** | through a `dev` distrobox | SteamOS's own works too |
| **Home screen copy** | Pixel launcher | also Samsung's launcher, with German labels |
| **Open apps** (Samsung) | in DeX mode, with its task bar | full screen, as on the phone |
| **Sleeping apps** (Samsung) | can't be opened | woken when you tap them |
| **All apps** | only what's on the home screen | swipe up for a list of all apps |
| **Phone body** | the screen floats on its own | a 3D body round it, in the phone's real size |
| **Phone put down** | disappears | its body stays where it lies, with a sign showing how far away it is |
| **VR controller** | not used | points at the phone: tap, drag, scroll, back |
| **Gestures** | only in apps, quick swipes | in folders too, at any speed, with an arrow or bar that shows them |
| **Picture** | up to 30 a second | up to 60 a second |
| **Lights** | full brightness, always in the same place | only as bright as needed (down to 8 % on an S25 Ultra), and they wander against burn-in |
| **Unused phone** | the lights stay on | they go out, except for a short look every few seconds |
| **Wireless debugging** | you leave it on | only on while tracking |
| **Lost connection** | left to `adb` to reconnect | the Frame also looks for the phone and connects again by itself |
| **Samsung's Auto Blocker** | ends the session without a word | a warning in VR about five minutes before |

`CHANGES.md` has the details and the known limits.

Use your real Android phone inside VR on the **Steam Frame**. The headset tracks the phone you're holding, and its screen is drawn in VR exactly on top of it. Your apps, your touches and your phone's sound all work, with no PC needed: everything runs on the headset.

![Real Phone VR demo: the phone's screen drawn in VR on top of the real phone, seen through the headset's passthrough](https://raw.githubusercontent.com/MrDarkMoon/real-phone-vr/main/docs/demo.gif)

*What you see in the headset. (From the original project, recorded with an older version, which showed a marker pattern on the phone. Now the phone is black with six small lights.)*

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
- **Wi-Fi debugging is only on while tracking** with this version's phone app (1.17, `android/PhoneScreen-v17.apk`, which `easy-setup.sh` installs): Start tracking switches it on, and the Frame switches it off about 15 seconds after the end. Developer options have to stay on. If it was already on, it's left alone.
- **The phone's Home and Recents buttons are off while tracking** (they come back when the cameras haven't seen the phone for 15 seconds), so a swipe on the black screen can't throw you out. Android's own bars can't be blocked, so the phone app sends them away again as soon as a swipe brings them up; their clock, icons and pull-down are off too. It all comes back when tracking stops. If it ever doesn't: `adb shell cmd statusbar send-disable-flag none`, or restart the phone.

The phone and the headset match clocks over a ping/pong exchange, so every reading is placed at its true moment. The headset pose is sampled at 200 Hz and interpolated to each camera picture's time.

## What you need

- A Steam Frame running SteamOS with SteamVR.
- [Frametop](https://github.com/DeeJanuz/frametop)'s camera broker `ft-camd` (in `hands/`). Current versions work as they are. Only older ones need `patches/frametop-camd-exact-buffers.patch` (see below).
- `adb`: SteamOS's own, or the one in a `dev` distrobox (`android-tools`).
- To build the phone app: Java (JDK 17 or newer), in the `dev` distrobox or in `~/Android/jdk`, and the Android build tools.
- An Android phone (Android 13 or newer) with wireless debugging paired to the headset. Developed on a Pixel 9 Pro XL (Android 16) and adapted on a Galaxy S25 Ultra (Android 17). Other phones should work: the app measures your phone itself (see [Other phones](#other-phones)).
- Optional: `clip-tts` on the PATH, for spoken status messages.

## Setup

The line under [Install](#install) does this for you. From a copy you downloaded yourself, run this in its folder on the Steam Frame (it also fetches [Frametop](https://github.com/DeeJanuz/frametop), whose camera broker it needs):

```sh
chmod +x *.sh scripts/*.sh android/*.sh     # only after downloading it as a ZIP
./easy-setup.sh
```

It does everything below that isn't done yet, and asks when it needs you: your password (for the camera feed's rights), the phone's six-digit pairing code, and an unlocked phone for the copy of its home screen. Run it again whenever something is missing; `./easy-setup.sh --check` only says what, and `./easy-setup.sh --home` copies the home screen again (after adding or moving apps). It uses the system's own `adb` if there's no distrobox.

### By hand

1. **Python side:** `scripts/setup.sh` (Python venv, scrcpy server).
2. **Phone app:** use `android/PhoneScreen-v17.apk`, or build it yourself:
   ```sh
   android/sdk-setup.sh                       # Android build tools (aapt2/zipalign through FEX on the ARM Frame)
   distrobox enter dev -- android/build.sh    # builds android/build/PhoneScreen.apk
   ```
   Each builder signs with their own key, so this app can't install over the original's release or one you built yourself (uninstall that first).

   SHA-256 of `PhoneScreen-v17.apk`: `689238888c308e805044e90ce63ee9dfab3297cc8e88b9bc9572a226de98d3b5`
3. **Wireless debugging:** on the phone, turn on Developer options, then Wireless debugging. Pair once from the Frame: `distrobox enter dev -- adb pair IP:PORT` (the phone shows both and a code). Check with `distrobox enter dev -- adb devices`. If two different phones are connected, set `PHONE_SERIAL`.
4. **Install the app:** `distrobox enter dev -- adb install android/PhoneScreen-v17.apk`, or copy the APK to the phone and open it there.
5. **Background service:** `scripts/install.sh`. It starts tracking whenever the phone app does.

### Other phones

You don't need to change any code for a different phone. When you press Start tracking, the app sends the Frame:

- the screen's size in pixels and its true pixel density (so its size in millimetres),
- its name.

The Frame saves these in `~/.config/phone-screen/phone.json` and writes them to the log (`~/.local/state/phone-screen/phone-screen.log`, a line starting `phone app tracking:`). Check that line: the millimetres should match your phone's real screen. If the phone reports a nonsense density, the Pixel's size is used and the log says so.

The corner lights are 54 mm apart across and 136 mm apart up and down, which suits a big phone. On a smaller screen they move in by themselves (`layout` in `light.py`).

## Use

Open **Real Phone VR** on the phone (version 12 and older are still called Phone Screen) and press **Start tracking**. The service starts the camera feed and the tracker, and your phone's screen appears in VR on the phone. To stop, hold three fingers on the screen for 2 seconds. About 15 seconds later everything is switched off and the headset is back to normal.

To run it by hand instead: `venv/bin/python -u main.py track` (add `PHONE_REC=1` to record `~/.local/state/phone-screen/track.csv` for analysis).

## Working on the tracking without a Frame

`main.py replay` replays a recorded `track.csv` through the position filter (`fusion.py`), with no headset or phone needed:

```sh
venv/bin/python main.py replay track.csv                       # how well the recorded run went
venv/bin/python main.py replay track.csv --set ACCEL_NOISE=2   # the same, with one of fusion.py's numbers changed
```

It prints how far the drawn screen was from where the cameras then saw the phone, in the recording and in the replay. Change `fusion.py` and run it again to see if your idea helps. Recordings are made on the Frame with `PHONE_REC=1`; share one in an issue if you'd like others to try. `venv/bin/python -m phonevr.tracking.light` tests the light finding on made-up pictures (it needs Frametop's camera calibration).

## Making a release

`scripts/release.sh N` builds app version N into `dist/PhoneScreen-vN.apk` (with a sha256 file). `scripts/release.sh N --publish` puts it on a GitHub Release (it asks first, and the commit must be pushed). Keep `~/.config/phone-screen/app-key.jks` safe: every release must be signed with the same key to install over the last one.

## The camera timing fix for ft-camd

`ft-camd` borrows the headset's camera buffers from XRService. After XRService restarts streaming, the buffer order is shuffled, and `ft-camd` had to guess which buffer held each new frame. For the two side (SLAM) cameras it often picked an older one, so frames were 0 to 250 ms older than their timestamps, at random. Anything tracked then jumped whenever the head moved.

The patch asks V4L2 (`VIDIOC_QUERYBUF`) which buffer each index holds, for every frame, so nothing is guessed. Static-phone tests went from 20 to 40 mm of wander during head movement to 4 to 5 mm. After rebuilding, `ft-camd` needs its capabilities again (`hands/run.sh caps`, or `sudo setcap cap_dac_read_search,cap_sys_ptrace,cap_perfmon=ep hands/build/ft-camd`).

## Project layout

Everything starts at `main.py`; run it without a command to see what it can do.

```
main.py              start here: setup, check, home, service, track, replay
get.sh               the one-line installer
easy-setup.sh        guided setup from a copy you already have
phonevr/
  daemon.py          background service: waits for the phone app, then starts the tracker
  tracker.py         main loop: brings tracking, phone and screen together
  setup.py           the guided setup's steps
  tracking/          where the phone is
    cameras.py         the headset's camera pictures
    light.py           finds the phone's lights in them
    solve.py           the geometry for that
    sensors.py         the phone's motion sensors
    headhist.py        where the headset was, moment by moment
    fusion.py          position filter (Kalman)
    steady.py          smooths jitter
    hand.py            your hand over the phone
    dimmer.py          how bright the lights are
    replay.py          runs a recorded track through the filter
  phone/             the phone's side
    phonelink.py       link to the phone app (adb reverse, port 8778)
    device.py          the phone's name and screen size
    video.py           picture, sound and touch (scrcpy)
    homecap.py         copies the home screen
    applist.py         the list of all apps
    notices.py         notifications and quick switches
  screen/            what's drawn in VR
    home.py            home screen, app list and gestures
    shade.py           notifications and controls, pulled down from the top
    body.py            the phone's 3D body and the distance sign
    pointer.py         the VR controller's laser
    sharedtex.py       hands pictures to SteamVR
scripts/             Python setup, background service, releases, demo recording
android/             the phone app: ready to install, and its source
patches/             for older versions of Frametop only
docs/                the demo picture
```

## Known problems and ideas

- The hand is grey: the headset's tracking cameras don't see colour.
- If a hand covers so many lights that fewer than three are left and the phone moves, the screen hides. Once it's lost, it takes four to find it again.
- The VR home screen is a static copy of the real one (`homecap.py`, made by `./easy-setup.sh --home`), because Android only runs the real launcher on the main display.

## Credits

[Real Phone VR](https://github.com/MrDarkMoon/real-phone-vr) (MIT) by MrDarkMoon, which this is based on. [scrcpy](https://github.com/Genymobile/scrcpy) (Apache 2.0) for the phone's screen, input and sound. [Frametop](https://github.com/DeeJanuz/frametop) (MIT) for the camera broker and calibration. [OpenCV](https://opencv.org). [PyAV](https://github.com/PyAV-Org/PyAV) and [pyopenvr](https://github.com/cmbruns/pyopenvr).

## License

MIT
