"""A pointer that checks itself, for suites that click on a real desktop.

QEMU's PS/2 model drops packets that arrive faster than the guest drains them,
so a single big `mouse_move` can leave the guest cursor somewhere other than
where the harness believes it is. Three false alarms in one night came from
exactly that. Every press here is therefore preceded by a walk: small steps,
each followed by a screendump, with the guest's own cursor read back out of
the frame. If the cursor cannot be found or cannot be walked into the target
rectangle, that is a HarnessError - the harness failed, not the desktop.

This file is not named test_*.py on purpose: tests/run_all.py discovers suites
by that glob, and this is not a suite.
"""
import time

# kcomp.CURSOR_OUT / CURSOR_FILL: the 7x7 NW-pointing sprite, one bit per
# column, column 0 is bit 6.
CURSOR_OUT = [96, 80, 72, 68, 66, 92, 96]
CURSOR_FILL = [0, 32, 48, 56, 60, 32, 0]


class HarnessError(AssertionError):
    """The harness could not do what it meant to; not a desktop finding."""


def find_cursor(img, scale=1):
    """Top-left of the software cursor in (w, h, rgb) frame data, or None.

    Colour-agnostic on purpose: the sprite is a fixed shape of outline and
    fill pixels and its two colours are read from the candidate itself, so it
    is found on the wallpaper, on a dark title bar and on a white body alike.
    A cursor clipped by a screen edge is reported as None."""
    w, h, data = img

    def at(x, y):
        return data[(y * w + x) * 3:(y * w + x) * 3 + 3]

    for y in range(0, h - 7 * scale, scale):
        for x in range(0, w - 7 * scale, scale):
            edge = at(x, y)
            fill = at(x + scale, y + scale)
            if edge == fill:
                continue
            ok = True
            for row in range(7):
                if not ok:
                    break
                for col in range(7):
                    bit = 64 >> col
                    if CURSOR_OUT[row] & bit:
                        want = edge
                    elif CURSOR_FILL[row] & bit:
                        want = fill
                    else:
                        continue
                    if at(x + col * scale, y + row * scale) != want:
                        ok = False
                        break
            if ok:
                return x, y
    return None


class Pointer:
    """Walks and presses through a session's QMP socket.

    `hmp` is the session's human-monitor-command callable and `snap` returns
    (w, h, rgb). Nothing here asserts anything about the desktop; it asserts
    that the pointer is where it says it is."""

    def __init__(self, hmp, snap, settle=0.05, deadline=1.6):
        self.hmp = hmp
        self.snap = snap
        self.settle = settle
        self.deadline = deadline
        self.cursor = [0, 0]

    def position(self, label='cursor', tries=10, wait=0.06):
        """The cursor position, retrying frames that do not show it.

        A full repaint writes the scene a pixel at a time and draws the
        pointer last, so a screendump taken mid-repaint has no cursor in it.
        That is a torn frame, not a missing pointer."""
        for _ in range(tries):
            pos = find_cursor(self.snap())
            if pos is not None:
                self.cursor = list(pos)
                return pos
            time.sleep(wait)
        raise HarnessError('cursor not visible in %d frames (%s)' % (tries, label))

    def step(self, dx, dy, settle=None):
        # HMP dy is positive up while screen y grows down, so the screen
        # delta this class works in is sent negated.
        if dx == 0 and dy == 0:
            return
        self.hmp('mouse_move %d %d' % (dx, -dy))
        time.sleep(self.settle if settle is None else settle)

    def move_to(self, x, y, tol=2, step=6, tries=120):
        """Walk the pointer until the guest's own cursor sits at (x, y).

        A step is sent once and then watched for: the guest may take a second
        to show it, because a step near the dock can cost a full 800x600
        repaint. Waiting a fixed time either outruns the guest (the step is
        dropped) or wastes seconds, so the step is re-sent only if the cursor
        has not moved by the deadline."""
        pos = self.position('move_to start')
        for _ in range(tries):
            ex, ey = x - pos[0], y - pos[1]
            if abs(ex) <= tol and abs(ey) <= tol:
                self.cursor = list(pos)
                return pos
            dx = max(-step, min(step, ex))
            dy = max(-step, min(step, ey))
            for _attempt in range(3):
                self.step(dx, dy)
                end = time.monotonic() + self.deadline
                moved = pos
                while time.monotonic() < end:
                    # A frame that shows no cursor at all is a torn repaint,
                    # not a lost pointer: keep looking until the deadline
                    # rather than failing the walk on the first one.
                    try:
                        moved = self.position('move_to')
                    except HarnessError:
                        time.sleep(self.settle)
                        continue
                    if moved != pos:
                        break
                    time.sleep(self.settle)
                if moved != pos:
                    pos = moved
                    break
            else:
                raise HarnessError('cursor stuck at %s walking to %s' % (pos, (x, y)))
        raise HarnessError('cursor gave up at %s walking to %s' % (pos, (x, y)))

    def press(self, x, y, rect=None, tol=2):
        """Move, prove the cursor is inside `rect`, then press and hold."""
        pos = self.move_to(x, y, tol=tol)
        if rect is not None:
            x0, y0, x1, y1 = rect
            if not (x0 <= pos[0] < x1 and y0 <= pos[1] < y1):
                raise HarnessError('press at %s is outside %s (cursor at %s)'
                                   % ((x, y), rect, pos))
        self.hmp('mouse_button 1')
        time.sleep(0.08)
        return pos

    def release(self, settle=0.1):
        self.hmp('mouse_button 0')
        time.sleep(settle)

    def click(self, x, y, rect=None, tol=2):
        self.press(x, y, rect=rect, tol=tol)
        self.release()
        return self.cursor

    def drag(self, x0, y0, x1, y1, rect=None, tol=2):
        self.press(x0, y0, rect=rect, tol=tol)
        try:
            pos = self.move_to(x1, y1, tol=tol)
        finally:
            self.release()
        return pos
