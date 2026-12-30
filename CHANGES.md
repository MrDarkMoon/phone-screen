# Version 18: two versions become one

Until 30 December 2026 there were two versions of Real Phone VR:

- **the original** by [MrDarkMoon](https://github.com/MrDarkMoon), up to version 13, made on a Pixel 9 Pro XL;
- **the [Advanced Version](https://sandbox.blankinternational.com/gitblank/?path=Real-Phone-VR)** by **Inazumanotenshi (Blank International)**, based on the original's commit `dcd0033`, made on a Galaxy S25 Ultra.

Version 18 has what both had. Both were written with [Claude Code](https://claude.com/claude-code), and so was joining them.

## From the Advanced Version, by Inazumanotenshi (Blank International)

- **Samsung phones:** their launcher, folders and German labels are understood when the home screen is copied; sleeping apps are woken; apps open full screen instead of in DeX; a warning before Auto Blocker ends the session.
- **A 3D body round the screen**, in the phone's real size. A phone that was put down stays visible where it lies, with a sign showing the distance if it's more than 1.2 m away.
- **Controller pointer:** tap and drag with the trigger, scroll with the stick, go back with the second button.
- **Quick switches**, volume and playback, pulled down from the top right.
- **Gestures** that show an arrow or a bar while you swipe, work at any speed, and forgive a tap that lands just beside an icon. Pages slide.
- **Steadier and smoother:** jitter is smoothed away while the phone is held still, and there are up to 60 pictures a second, each shown without waiting for the next.
- **Sparing the phone's screen:** the lights wander, are only as bright as needed, and go out while the phone lies unused.
- **Wireless debugging only while tracking**, and the headset finds a lost phone again by itself. The Home button comes back when the phone hasn't been seen for 15 seconds.
- **The picture has the phone's own shape** on any phone.
- **German** in the setup and the phone app.
- **The project's layout:** one `main.py`, and the code sorted into `tracking`, `phone` and `screen`.

## From the original's version 13, by MrDarkMoon

- **Sensor readings over Bluetooth** as well as Wi-Fi, so that a Wi-Fi stall doesn't show.
- **One line to install**, with windows that lead through it; no distrobox needed.
- **All apps with their real names and icons**, and letters at the side to jump by.
- **The open apps** as cards, and closing them.
- **What's playing, and the notifications,** drawn like the Pixel's own.
- **All pages of a folder.**
- **The flashlight**, switched by the phone app.

## New in version 18

- **A cleaner hand:** it's found by its sharp outline, so the finger's mirror image in the glass and the headset's own glow are no longer drawn as part of it. Fingertips near the edge show too.
- **No more black flicker:** the 3D body came through the screen when the phone moved. It has a hole there now. The screen also stays when the lights are covered for a moment, and fades instead of blinking.
- **Notifications under the switches and media keys** too, not only on the left pull-down.
- **Known limits:** closer than about 40 cm, reflections in the glass can hide the lights, and tracking drops out. Now and then a bright reflection low on the glass is still drawn as a grey patch.

## Where the two did the same thing differently

- *All apps:* the original's list, with the Advanced Version's sleeping apps added to it.
- *Notifications:* the original's on a Pixel, the Advanced Version's on other phones. The switches are the Advanced Version's, now with flashlight and battery saver.
- *Open apps:* swipe up from the bottom edge and hold. (In the Advanced Version it was a long swipe.)
- *Setup:* the original's, with the Advanced Version's German and its step for wireless debugging.
