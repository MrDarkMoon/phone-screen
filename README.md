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
| Phone motion sensors (game rotation vector, about 200 Hz), over Wi-Fi and Bluetooth | How the phone is tilted and turned between camera pictures. |
| The same camera pictures | Your hand over the phone, cut out and drawn on the VR screen (in grey). |

- **A light under your finger goes dark**, so its glow doesn't hide the finger, and comes back when the finger leaves. Two at most: the others carry the tracking.
- **At the start only three lights shine.** Three corners fit only one way round, so the phone's heading is found from nothing. Then the others come on.
- **The side lights are at different heights**, so that no four lights look like another four.
- **The sensor readings come over Wi-Fi and Bluetooth at once**, and the first copy to arrive is used, because Wi-Fi stalls at times. Bluetooth needs no pairing: the phone app says where it listens. If it's off, Wi-Fi does it alone.
- **When the phone's sensors go quiet**, the lights give its whole turn until the readings are back.
- **The phone's Home and Recents buttons are off while tracking**, so a swipe on the black screen can't throw you out. Android's own bars can't be blocked, so the phone app sends them away again as soon as a swipe brings them up; their clock, icons and pull-down are off too. It all comes back when tracking stops. If it ever doesn't: `adb shell cmd statusbar send-disable-flag none`, or restart the phone.

The phone and the headset match clocks over a ping/pong exchange, so every reading is placed at its true moment. The headset pose is sampled at 200 Hz and interpolated to each camera picture's time.

## Install

You need a Steam Frame and a phone with **Android 13 or newer**, on the same Wi-Fi. No PC.

1. **Install [Frametop](https://github.com/Frametop/frametop#install-on-the-headset)** (0.4.3 or newer) on the headset, with **Hand tracking** ticked. Real Phone VR uses it to read the headset's cameras.
2. In desktop mode on the headset, open **Konsole** and paste this:
   ```sh
   curl -fsSL https://raw.githubusercontent.com/MrDarkMoon/real-phone-vr/main/get.sh | bash
   ```
3. **Follow the windows that open.** They tell you what to tap on the phone, ask for the six numbers it shows, and put the app on it.

That's all. To **update**, run the same line again. To connect the phone again or put something right, open **Real Phone VR setup** from the menu.

| | |
|---|---|
| See what's missing | `python3 ~/.local/share/phone-screen/installer.py --check` |
| Remove it | the same line, with ` -s -- --remove` after `bash` |
| Spoken messages (optional) | `clip-tts` on the PATH |

Wireless debugging gives the headset full access to the phone, so only pair a headset that's yours. To take it back, remove the headset under **Wireless debugging > Paired devices** on the phone.

## Other phones

You don't need to change any code for a different phone. When you press Start tracking, the app sends the Frame:

- the screen's size in pixels and its true pixel density (so its size in millimetres),
- its name.

The Frame saves these in `~/.config/phone-screen/phone.json` and writes them to the log (`~/.local/state/phone-screen/phone-screen.log`, a line starting `phone app tracking:`). Check that line: the millimetres should match your phone's real screen. If the phone reports a nonsense density, the Pixel's size is used and the log says so.

The lights move closer together on a smaller screen by themselves (`places` in `light.py`). So far only a Pixel 9 Pro XL has really been tried, so reports from other phones are very welcome.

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

## Building it yourself

For working on the code: clone this repo to `~/.local/share/phone-screen` (the program looks for its files there), then run `./get.sh`. In a clone it leaves your files alone and does the rest. The phone app needs a `dev` distrobox with `adb` (`android-tools`) and Java (JDK 17 or newer):

```sh
android/sdk-setup.sh                       # Android build tools (aapt2/zipalign through FEX on the ARM Frame)
distrobox enter dev -- android/build.sh    # the phone app: android/build/PhoneScreen.apk
distrobox enter dev -- android/tools/build.sh    # applist.jar
android/tools/adb-bundle.sh                # adb/: adb for the headset
```

A self-built app is signed with your own key, so it can't install over a release one (uninstall that first).

`./release.sh N` builds version N into `dist/`: the phone app, and `real-phone-vr.tar.gz`, the one file `get.sh` installs. `./release.sh N --publish` puts them on a GitHub Release (it asks first, and the commit must be pushed). Keep `~/.config/phone-screen/app-key.jks` safe: every release must be signed with the same key to install over the last one.

## Files

| File | Job |
|---|---|
| `get.sh`, `installer.py`, `setup.sh` | installing and updating |
| `daemon.py`, `run.sh`, `install.sh` | background service |
| `phone_screen.py` | main loop: overlay, fusion, everything together |
| `light.py`, `cameras.py`, `solve.py` | finding the lights in the headset's camera pictures |
| `hand.py` | your hand over the phone |
| `device.py` | the phone's screen size, as its app reports it |
| `fusion.py`, `sensors.py`, `headhist.py` | Kalman filter, phone sensors, head-pose history |
| `replay.py` | replays a recorded track through the filter offline |
| `record_demo.sh` | records what you see in the headset and makes the README's GIF |
| `release.sh` | builds the phone app for a GitHub Release |
| `phonelink.py`, `android/` | the phone app and its links (adb reverse, port 8778; Bluetooth) |
| `frametop.py` | where Frametop is installed |
| `video.py`, `sharedtex.py`, `home.py` | scrcpy virtual display, sound, DMA-BUF overlay texture, VR home screen and its gestures |
| `panels.py`, `looks.py`, `applist.py`, `applist.jar` | the all-apps list; the open apps and the pull-down, drawn like the phone's own; reading app names, icons and what's playing (`android/tools`) |

## Known problems and ideas

- The hand is grey: the headset's tracking cameras don't see colour.
- If a hand covers so many lights that fewer than three are left and the phone moves, the screen hides. Once it's lost, it takes four to find it again.
- The VR home screen is a static copy of the real one (`homecap.py`), because Android only runs the real launcher on the main display.

## Credits

[scrcpy](https://github.com/Genymobile/scrcpy) (Apache 2.0) for the phone's screen, input and sound. [Frametop](https://github.com/DeeJanuz/frametop) (MIT) for the camera broker and calibration. [OpenCV](https://opencv.org). [PyAV](https://github.com/PyAV-Org/PyAV) and [pyopenvr](https://github.com/cmbruns/pyopenvr).

## License

MIT
