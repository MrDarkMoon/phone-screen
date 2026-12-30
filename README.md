# Real Phone VR

Use your real Android phone inside VR on the **Steam Frame**. The headset tracks the phone you're holding, and its screen is drawn in VR exactly on top of it. Your apps, your touches and your phone's sound all work, with no PC needed: everything runs on the headset.

![Real Phone VR demo: the phone's screen drawn in VR on top of the real phone, seen through the headset's passthrough](docs/demo.gif)

*What you see in the headset. (This was recorded with an older version, which showed a marker pattern on the phone. Now the phone is black with six small lights.)*

Real Phone VR (called Phone Screen until December 2026) is an independent hobby project. It is not made by, or affiliated with, Valve or Google. It is experimental and works, but it isn't finished. Ideas and pull requests are very welcome. That's why it's here.

> **Two projects in one.** Since version 18, this includes the **Advanced Version** by **Inazumanotenshi ([Blank International](https://sandbox.blankinternational.com/gitblank/?path=Real-Phone-VR))**, who took Real Phone VR, made it work on Samsung phones and added a great deal to it. Thank you! [What came from whom](CHANGES.md).

## What it does

- **Your phone, in VR:** its screen sits exactly on the real phone, with a **3D body** round it in the phone's real size. Put it down, and it stays where it lies, with a sign that says how far away it is.
- **Your own home screen:** a copy of yours, with its folders. All apps by name, and the open apps as cards.
- **Pull down from the top:** on the left what's playing and your notifications, on the right quick switches (Bluetooth, mobile data, Do not disturb, dark mode, location, NFC, flashlight, battery saver), the volume and playback, with your notifications under them.
- **Touch it, or point at it:** your fingers work as always, and you can see them. Or aim a **VR controller**: the trigger taps and drags, the stick scrolls, the second button goes back.
- **Kind to the phone's screen:** the lights are only as bright as the cameras need, wander slowly against burn-in, and go out while the phone lies unused.
- **Pixel and Samsung:** made on a Pixel 9 Pro XL and a Galaxy S25 Ultra. The notifications look like the Pixel's own on a Pixel.

| Gesture | |
|---|---|
| Swipe up on the home screen | all apps |
| Swipe down on it, or from the top edge of an app | left half: notifications; right half: switches, media keys and notifications |
| Swipe up from the bottom edge | home |
| ...and hold | the open apps (push a card up to close it) |
| Swipe in from a side edge | back |

## How it works

The phone app makes the real screen black, with six small steady **lights**: one in each corner and one on each side. Your apps run on a hidden **virtual display** (through [scrcpy](https://github.com/Genymobile/scrcpy)'s server), and that hidden screen is what you see in VR. Touches on the real screen go to it.

| Source | What it gives |
|---|---|
| Headset tracking cameras ([Frametop](https://github.com/Frametop/frametop)'s `ft-camd`) | Where the lights are. At least three must be seen at their known distances apart, on a screen that faces the headset. That gives the phone's place and its heading. |
| Phone motion sensors (game rotation vector, about 200 Hz), over Wi-Fi and Bluetooth | How the phone is tilted and turned between camera pictures. |
| The same camera pictures | Your hand over the phone, cut out and drawn on the VR screen (in grey). |

- **A light under your finger goes dark**, so its glow doesn't hide the finger, and comes back when the finger leaves. Two at most: the others carry the tracking.
- **At the start only three lights shine.** Three corners fit only one way round, so the phone's heading is found from nothing. Then the others come on.
- **The side lights are at different heights**, so that no four lights look like another four.
- **The sensor readings come over Wi-Fi and Bluetooth at once**, and the first copy to arrive is used, because Wi-Fi stalls at times. Bluetooth needs no pairing: the phone app says where it listens. If it's off, Wi-Fi does it alone.
- **Wireless debugging can stay off** between uses: Start tracking switches it on, and the headset switches it off about 15 seconds after the end. If it was on already, it's left alone. The setup gives the phone app the right to do this (`WRITE_SECURE_SETTINGS`), and it uses it for nothing else.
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

## Samsung phones

**Auto Blocker** (Settings > Security and privacy) has to be off, because it blocks wireless debugging. It can switch itself on again after about 30 minutes, which ends the session; you get a warning in VR about five minutes before. It protects the phone, so only leave it off if you're fine with that.

## Other phones

You don't need to change any code for a different phone. When you press Start tracking, the app sends the Frame:

- the screen's size in pixels and its true pixel density (so its size in millimetres),
- its name.

The Frame saves these in `~/.config/phone-screen/phone.json` and writes them to the log (`~/.local/state/phone-screen/phone-screen.log`, a line starting `phone app tracking:`). Check that line: the millimetres should match your phone's real screen. If the phone reports a nonsense density, the Pixel's size is used and the log says so.

The lights move closer together on a smaller screen by themselves (`places` in `light.py`). So far a Pixel 9 Pro XL and a Galaxy S25 Ultra have really been tried, so reports from other phones are very welcome.

**Hold the phone at about 40 cm (16 inches) or more.** Closer than that, the glass can mirror so much of the headset's own infrared light, off your clothes and hands, that some of the lights can't be seen and tracking drops out.

## Use

Open **Real Phone VR** on the phone (version 12 and older are still called Phone Screen) and press **Start tracking**. The service starts the camera feed and the tracker, and your phone's screen appears in VR on the phone. To stop, hold three fingers on the screen for 2 seconds. About 15 seconds later everything is switched off and the headset is back to normal.

To run it by hand instead: `venv/bin/python -u main.py track` (add `PHONE_REC=1` to record `~/.local/state/phone-screen/track.csv` for analysis).

## Working on the tracking without a Frame

`main.py replay` replays a recorded `track.csv` through the position filter (`fusion.py`), with no headset or phone needed:

```sh
venv/bin/python main.py replay track.csv                       # how well the recorded run went
venv/bin/python main.py replay track.csv --set ACCEL_NOISE=2   # the same, with one of fusion.py's numbers changed
```

It prints how far the drawn screen was from where the cameras then saw the phone, in the recording and in the replay. Change `fusion.py` and run it again to see if your idea helps. Recordings are made on the Frame with `PHONE_REC=1`; share one in an issue if you'd like others to try. `venv/bin/python -m phonevr.tracking.light` tests the light finding on made-up pictures (it needs Frametop's camera calibration), and `tests/` has tests of the home screen that need neither headset nor phone.

## Building it yourself

For working on the code: clone this repo to `~/.local/share/phone-screen` (the program looks for its files there), then run `./get.sh`. In a clone it leaves your files alone and does the rest. The phone app needs a `dev` distrobox with `adb` (`android-tools`) and Java (JDK 17 or newer):

```sh
android/sdk-setup.sh                       # Android build tools (aapt2/zipalign through FEX on the ARM Frame)
distrobox enter dev -- android/build.sh    # the phone app: android/build/PhoneScreen.apk
distrobox enter dev -- android/tools/build.sh    # phonevr/phone/applist.jar
android/tools/adb-bundle.sh                # adb/: adb for the headset
```

A self-built app is signed with your own key, so it can't install over a release one (uninstall that first).

`scripts/release.sh N` builds version N into `dist/`: the phone app, and `real-phone-vr.tar.gz`, the one file `get.sh` installs. `scripts/release.sh N --publish` puts them on a GitHub Release (it asks first, and the commit must be pushed). Keep `~/.config/phone-screen/app-key.jks` safe: every release must be signed with the same key to install over the last one.

## Files

Everything starts at `main.py`; run it without a command to see what it can do.

```
get.sh, installer.py   installing and updating, in English or German
main.py                start here: setup, check, home, service, track, replay
phonevr/
  daemon.py              background service: waits for the phone app, then starts the tracker
  tracker.py             main loop: brings tracking, phone and screen together
  frametop.py            where Frametop is installed
  tracking/              where the phone is
    cameras.py, light.py, solve.py     finding the lights in the headset's camera pictures
    sensors.py, headhist.py            the phone's motion sensors; where the headset was, moment by moment
    fusion.py, steady.py               position filter (Kalman); smoothing jitter
    hand.py                            your hand over the phone
    dimmer.py                          how bright the lights are
    replay.py                          runs a recorded track through the filter
  phone/                 the phone's side
    phonelink.py                       links to the phone app (adb reverse, port 8778; Bluetooth)
    device.py                          the phone's name and screen size
    video.py                           picture, sound and touch (scrcpy)
    homecap.py                         copies the home screen
    applist.py, applist.jar            app names and icons, and what's playing (android/tools)
    notices.py                         notifications and quick switches
  screen/                what's drawn in VR
    home.py                            home screen and gestures
    panels.py, looks.py, shade.py      all apps; the Pixel's look, open apps; what's pulled down from the top
    body.py                            the phone's 3D body and the distance sign
    pointer.py                         the VR controller's laser
    sharedtex.py                       hands pictures to SteamVR
scripts/               Python setup, background service, releases, demo recording
android/               the phone app, and the small tools for applist.jar
tests/                 the home screen's tests
```

## Known problems and ideas

- The hand is grey: the headset's tracking cameras don't see colour.
- If a hand covers so many lights that fewer than three are left and the phone moves, the screen hides. Once it's lost, it takes four to find it again.
- The VR home screen is a static copy of the real one (`main.py home` makes a new one), because Android only runs the real launcher on the main display.
- The 3D body covers fingers that reach round the phone's edge.
- On a Samsung, sleeping apps that aren't on the home screen show a letter instead of their icon, and some have a guessed name.
- Notifications can only open their app, not the message itself, and can't be answered or dismissed in VR.

## Credits

**Inazumanotenshi ([Blank International](https://sandbox.blankinternational.com/gitblank/?path=Real-Phone-VR))** made the Advanced Version, which is part of this since version 18: Samsung support, the phone's 3D body, the controller pointer, the quick switches, the gestures' signs, the smoother picture and tracking, sparing the phone's screen, automatic wireless debugging, the German texts and the project's tidy layout. [CHANGES.md](CHANGES.md) has it in detail.

[scrcpy](https://github.com/Genymobile/scrcpy) (Apache 2.0) for the phone's screen, input and sound. [Frametop](https://github.com/Frametop/frametop) (MIT) for the camera broker and calibration. [OpenCV](https://opencv.org). [PyAV](https://github.com/PyAV-Org/PyAV) and [pyopenvr](https://github.com/cmbruns/pyopenvr).

## License

MIT
