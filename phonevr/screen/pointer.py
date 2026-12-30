"""A VR controller's laser on the phone's screen: the trigger touches (hold it to drag), the stick
scrolls, the second button goes back.

SteamVR shows its laser on an overlay outside the dashboard only when the overlay asks for it, and
then the controllers' buttons go to the overlay, not to a game. So it's asked for only while a
controller points towards the phone.
"""
import numpy as np
import openvr

POINTER = 1000                  # its touches' id: the fingers on the real screen count from 0
AIM_ON, AIM_OFF = np.cos(np.radians(25)), np.cos(np.radians(40))    # from the laser to the phone's middle
LINGER = 0.6                    # s: the laser stays this long after it left the phone
REACH = 4.0                     # m


def aims(pose, centre, on):
    """Does a controller's laser (its 3x4 pose) point towards the phone? on: it did a moment ago."""
    v = centre - pose[:3, 3]
    far = np.linalg.norm(v)
    return bool(0.05 < far < REACH and -pose[:3, 2] @ v / far > (AIM_OFF if on else AIM_ON))


class Pointer:
    def __init__(self, ov, system, handle, on_touch, on_scroll, on_back, log=print):
        self.ov, self.sys, self.handle, self.log = ov, system, handle, log
        self.on_touch, self.on_scroll, self.on_back = on_touch, on_scroll, on_back
        self.active, self.down = False, False
        self.at = (0.5, 0.5)            # x right, y down, 0-1 across the shown picture
        self.checked = self.aimed = 0.0
        self.tips = {}                  # controller -> its laser's pose, seen from the controller
        self.poses = (openvr.TrackedDevicePose_t * openvr.k_unMaxTrackedDeviceCount)()
        self.event = openvr.VREvent_t()
        ov.setOverlayInputMethod(handle, openvr.VROverlayInputMethod_Mouse)
        self.size = None
        self.picture(404, 900)
        ov.setOverlayFlag(handle, openvr.VROverlayFlags_SendVRSmoothScrollEvents, True)

    def picture(self, w, h):
        """The shown picture's size. SteamVR takes the overlay's shape for the laser from the mouse
        scale: with a square one, only a square in the middle of the phone can be hit."""
        if (w, h) != self.size:
            self.size = w, h
            scale = openvr.HmdVector2_t()
            scale.v[0], scale.v[1] = w, h
            self.ov.setOverlayMouseScale(self.handle, scale)

    def step(self, now, centre):
        """centre: the shown screen's middle, or None while it's hidden."""
        if now - self.checked > 0.1:
            self.checked = now
            if centre is not None and (self.down or self._aimed(centre)):
                self.aimed = now
            self._ask(centre is not None and now - self.aimed < LINGER)
        moved, sx, sy = False, 0.0, 0.0
        for _ in range(64):
            got, e = self.ov.pollNextOverlayEvent(self.handle, self.event)
            if not got:
                break
            kind = e.eventType
            if kind in (openvr.VREvent_MouseMove, openvr.VREvent_MouseButtonDown, openvr.VREvent_MouseButtonUp):
                m = e.data.mouse
                self.at = min(max(m.x / self.size[0], 0.0), 1.0), min(max(1 - m.y / self.size[1], 0.0), 1.0)
                if kind == openvr.VREvent_MouseMove:
                    moved = True
                elif m.button == openvr.VRMouseButton_Left:
                    self._press(kind == openvr.VREvent_MouseButtonDown)
                    moved = False
                elif m.button == openvr.VRMouseButton_Right and kind == openvr.VREvent_MouseButtonDown:
                    self.on_back()
            elif kind == openvr.VREvent_ScrollSmooth:
                sx, sy = sx + e.data.scroll.xdelta, sy + e.data.scroll.ydelta
            elif kind == openvr.VREvent_FocusLeave:
                self._press(False)
        if moved and self.down:         # only where it is now: the ones between are old already
            self.on_touch('move', POINTER, *self.at, 1.0)
        if sx or sy:
            self.on_scroll(*self.at, sx, sy)
        if centre is None:
            self._press(False)

    def _press(self, down):
        if down != self.down:
            self.down = down
            self.on_touch('down' if down else 'up', POINTER, *self.at, 1.0)

    def _tip(self, i):
        """Where controller i's laser starts and points: on the Frame's, 40 degrees below its own axis."""
        if i not in self.tips:
            tip = np.eye(4)
            try:
                name = self.sys.getStringTrackedDeviceProperty(i, openvr.Prop_RenderModelName_String)
                got = openvr.VRRenderModels().getComponentState(
                    name, 'tip', openvr.VRControllerState_t(), openvr.RenderModel_ControllerMode_State_t())
                if got[0]:
                    tip[:3] = [list(r) for r in got[1].mTrackingToComponentLocal.m]
            except Exception as e:          # no such model: its own axis will do
                self.log('controller %d: laser unknown (%s)' % (i, e))
            self.tips[i] = tip
        return self.tips[i]

    def _aimed(self, centre):
        poses = self.sys.getDeviceToAbsoluteTrackingPose(openvr.TrackingUniverseStanding, 0, self.poses)
        for i, p in enumerate(poses):
            if p.bPoseIsValid and p.bDeviceIsConnected \
                    and self.sys.getTrackedDeviceClass(i) == openvr.TrackedDeviceClass_Controller \
                    and aims(np.array([list(r) for r in p.mDeviceToAbsoluteTracking.m]) @ self._tip(i), centre, self.active):
                return True
        return False

    def _ask(self, on):
        if on != self.active:
            self.active = on
            self.ov.setOverlayFlag(self.handle, openvr.VROverlayFlags_MakeOverlaysInteractiveIfVisible, on)
            self.log('controller pointer: %s' % ('on' if on else 'off'))
