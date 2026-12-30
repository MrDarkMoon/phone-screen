# What this version changes

This is an adapted version of [Real Phone VR](https://github.com/MrDarkMoon/real-phone-vr) by **MrDarkMoon**, based on commit `dcd0033` (30 December 2026). The idea, the light tracking, the sensor fusion, the VR overlay and the phone app are MrDarkMoon's work. The changes below were made and tried on a Steam Frame with a **Samsung Galaxy S25 Ultra** (Android 17). The original was developed on a Pixel 9 Pro XL.

The changes were written with [Claude Code](https://claude.com/claude-code).

## Setup

- **Tidier project:** one `main.py` to start everything, and the code sorted into `phonevr/tracking`, `phonevr/phone` and `phonevr/screen`. The original keeps all files in one folder.
- **One line to copy and paste** (`get.sh`) downloads everything from GitBlank and sets it up, or updates it.
- **`easy-setup.sh`**: one guided command for the camera rights, pairing, the phone app, the background service and the copy of the home screen. It can be run again at any time, and speaks English or German.
- Works without a distrobox: SteamOS's own `adb` is used if there is no `dev` box, and the phone is found through Avahi.
- `scripts/setup.sh` no longer stops when `openvr` can't be imported yet.
- `android/build.sh` also uses a JDK in `~/Android/jdk`.

## Samsung phones

- The home screen copy understands Samsung's launcher, its folders and its German labels.
- Apps in Samsung's deep sleep are woken when they're opened.
- Apps open as on the phone itself, full screen, instead of in Samsung's DeX mode with its task bar. When an app closes, the VR home screen comes back.
- The lights move in by themselves on phones with a smaller screen.

## In VR

- **A 3D body round the screen,** in the phone's real size. Some Galaxy S and Pixel 9 models are known by name; any other phone gets a plain body made from its screen size. Its colour is always grey.
- **Steadier:** small jitter in the tracking is smoothed away while the phone is held still or moved slowly.
- The home screen's picture now has the phone's own shape. It was made for a Pixel's and came out too tall on others.
- **A phone that was put down stays visible** where it lies, with a sign showing the distance if it's more than 1.2 m away. If it's picked up out of the cameras' sight, only the sign stays for two minutes, with a question mark.
- **Controller pointer**: aim a controller at the phone to tap and drag with the trigger, scroll with the stick and go back with the second button.
- **App list**: swipe up on the home screen for all apps.
- **Notifications and controls**: pull down from the top left corner for the notifications (tap one to open its app), or from the top right one for Bluetooth, mobile data, Do not disturb, dark mode, location, NFC, media volume and playback. Swipe sideways to change between them, and up to close. Notifications are read over adb while the panel is open, and are never saved.
- Back and Home gestures show an arrow or a bar while you swipe, work at any speed, and also work in folders. A long swipe up in an app shows the recent apps (on a Samsung, the app list).
- Taps that slip a little or land just beside an icon still count.
- Smoother picture: up to 60 pictures a second instead of 30, and each one is shown without waiting for the next.

## Sparing the phone's screen

- The lights **wander** slowly, so that they don't burn into an OLED panel.
- They're only as **bright** as the cameras need. On the S25 Ultra that went down to 8 % of full brightness. If the phone is lost, they go back to full until it's found.
- They go out while the phone lies unused, except for a short look every few seconds.

## Connection

- The changed phone app comes with the project (`android/PhoneScreen-v17.apk`). If the original's app is on the phone, uninstall that first.
- With it, **wireless debugging is only on while tracking**. The app switches it on, and the Frame switches it off afterwards. For this the app holds the `WRITE_SECURE_SETTINGS` permission, which `easy-setup.sh` grants over adb. It's used for that one switch only.
- The Frame finds the phone again by itself after the connection was lost.
- The phone's Home button comes back when the cameras haven't seen the phone for 15 seconds, and after a lost connection as soon as the phone is back.

## Known limits

- **Samsung's Auto Blocker** has to be off, because it blocks wireless debugging. It can switch itself on again after about 30 minutes, which ends the session. The Frame warns you in VR about five minutes before and frees the phone's Home button in time. Apps can't ask for an exception. It protects the phone, so only leave it off if you're fine with that.
- In the app list, apps that aren't on the home screen show a letter instead of their icon, and some sleeping apps have a guessed name.
- Only the first page of a folder is copied.
- Website shortcuts can't be opened.
- Notifications can only open their app, not the message itself, and can't be answered or dismissed in VR. Wi-Fi and flight mode are left out of the controls because VR runs over Wi-Fi, and the torch because adb can't switch it.
- The 3D body covers fingers that reach round the phone's edge.
- Getting the Home button back after a connection that's lost without warning was only tested in a simulation.
