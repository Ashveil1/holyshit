#!/usr/bin/env python3
"""The desktop window behaviours, driven by a pointer that proves itself.

Drag, resize from the grip, the 120x80 floor, and a dock press that reopens a
closed window where a person left it. Every geometry in here is read from the
kernel sources, not from a screenshot: the dock's tile size and pitch, the
grip's square and the title bar's height are constants in kchrome and kcomp,
and a test that eyeballs them costs four pixels of red dot and a gap between
two tiles - both of which have already produced a wrong report in this lane.

Assertions are on regions found by colour, not on remembered coordinates: the
window's body colour locates the window wherever it happens to be.
"""
import contextlib, io, os, subprocess, sys, tempfile, time
from pathlib import Path

import qemu_launch as ql
import pointer
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault('HSPATH', str(ROOT))
from x64gen import build_x64, build_xkernel

ql.skip_or_fail('desktop window', ('qemu', 'grub-mkrescue', 'xorriso'))

NOTES_BODY = bytes.fromhex('f4f6fa')
BG = bytes.fromhex('16324f')


def constants():
    """The numbers the kernel draws with, read from the sources."""
    chrome = (ROOT / 'kernel/kchrome.holy').read_text()
    comp = (ROOT / 'kernel/kcomp.holy').read_text()
    out = {}
    for name in ('TILE', 'TILE_GAP', 'DOCK_H', 'DOCK_MARGIN', 'BAR_H', 'SCALE'):
        for line in chrome.splitlines():
            if line.startswith(name + ' = '):
                out[name] = int(line.split('=')[1].strip())
    for line in comp.splitlines():
        if line.startswith('GRIP = '):
            out['GRIP'] = int(line.split('=')[1].strip())
    for name in ('TITLE_MIN',):
        pass
    out['TITLE_H'] = out['BAR_H']
    out['DOCK_W'] = 5 * out['TILE'] * out['SCALE'] + 4 * out['TILE_GAP'] * out['SCALE'] + 24 * out['SCALE']
    return out


def region(img, rgb):
    """Bounding box of every pixel of that colour, or None."""
    w, h, data = img
    xs, ys = [], []
    for y in range(h):
        row = data[y * w * 3:(y + 1) * w * 3]
        i = row.find(rgb)
        while i >= 0:
            if i % 3 == 0:
                xs.append(i // 3)
                ys.append(y)
            i = row.find(rgb, i + 1)
    if not xs:
        return None
    return (min(xs), min(ys), max(xs) + 1, max(ys) + 1)


def window_of(img, k):
    """The NOTES window as (x, y, w, h) from its body colour.

    The body is inset one pixel from the frame on the left, right and bottom
    and starts one pixel below the title bar."""
    body = region(img, NOTES_BODY)
    assert body, 'NOTES body not on screen'
    x0, y0, x1, y1 = body
    # The body colour starts one pixel below the title bar and one pixel in
    # from the frame, and it stops one row short of the window's bottom edge
    # (the frame's last row covers it). Width and position come out exact;
    # the height is right to within a pixel.
    return (x0 - 1, y0 - k['TITLE_H'] - 1, x1 - x0 + 2, (y1 - y0) + k['TITLE_H'] + 2)


def build(d, k):
    tree = d / 'tree'
    (tree / 'boot/grub').mkdir(parents=True)
    stage = d / 'stage'
    (stage / 'bin').mkdir(parents=True)
    with contextlib.redirect_stdout(io.StringIO()):
        assert build_x64(str(ROOT / 'kernel/uutop.holy'), str(stage / 'bin/uunote')) == 0
        assert build_xkernel(str(ROOT / 'kernel/kguitop.holy'), str(tree / 'boot/kernel.elf')) == 0
    subprocess.run([sys.executable, str(ROOT / 'scripts/mkramdisk.py'), str(stage),
                    str(tree / 'boot/ramdisk.krfs')], check=True, capture_output=True)
    (tree / 'boot/grub/grub.cfg').write_text(
        'set timeout=0\nset default=0\ninsmod all_video\nset gfxmode=640x480x32\n'
        'set gfxpayload=keep\nterminal_output gfxterm\nmenuentry hs {\n'
        ' multiboot2 /boot/kernel.elf\n module2 /boot/ramdisk.krfs\n boot\n}\n')
    cmd = ['grub-mkrescue']
    if os.environ.get('HS_TEST_GRUB_DIR'):
        cmd += ['-d', os.environ['HS_TEST_GRUB_DIR']]
    subprocess.run(cmd + ['-o', str(d / 'gui.iso'), str(tree)], check=True, capture_output=True)
    return d / 'gui.iso'


def run(iso, k):
    import json, socket
    d = Path(tempfile.mkdtemp(prefix='deskwin-'))
    serial = d / 'serial'
    qmp = d / 'qmp'
    p = ql.launch(['-cdrom', str(iso), '-boot', 'd', '-m', '256M', '-nic', 'none',
                   '-display', 'none', '-serial', 'file:' + str(serial),
                   '-qmp', 'unix:' + str(qmp) + ',server=on,wait=off'],
                  serial=serial, stderr=d / 'qemu.stderr', label=str(d))
    s = None
    try:
        p.wait_for(lambda t: 'APP ready' in t, 'desktop ready', 90)
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(20)
        s.connect(str(qmp))
        f = s.makefile('rwb', buffering=0)
        json.loads(f.readline())

        def cmd(name, args=None):
            req = {'execute': name}
            if args is not None:
                req['arguments'] = args
            f.write(json.dumps(req).encode() + b'\r\n')
            while True:
                r = json.loads(f.readline())
                assert 'error' not in r, r
                if 'return' in r:
                    return r['return']

        cmd('qmp_capabilities')

        def hmp(line):
            res = cmd('human-monitor-command', {'command-line': line})
            assert not res, (line, res)

        counter = [0]

        def snap():
            counter[0] += 1
            path = d / ('f%04d.ppm' % counter[0])
            hmp('screendump ' + str(path))
            with path.open('rb') as im:
                assert im.readline().strip() == b'P6'
                dims = im.readline()
                while dims.startswith(b'#'):
                    dims = im.readline()
                w, h = (int(v) for v in dims.split())
                assert im.readline().strip() == b'255'
                data = im.read()
            path.unlink(missing_ok=True)
            return w, h, data

        w, h, _ = snap()
        k['SCALE'] = k['SCALE'] if h >= 480 else 1
        pnt = pointer.Pointer(hmp, snap)

        # The app says "ready" before its first present lands, and a present
        # can be caught half drawn. Wait until two frames agree on the body's
        # region: that is a composed frame, not a torn one.
        end = time.monotonic() + 30
        img = snap()
        last = region(img, NOTES_BODY)
        while time.monotonic() < end:
            time.sleep(0.1)
            img = snap()
            now = region(img, NOTES_BODY)
            if now is not None and now == last:
                break
            last = now
        x, y, ww, hh = window_of(img, k)
        # uutop own constants at UI 1: open_window(20*UI, 44*UI, 300*UI, 260*UI).
        assert (x, y, ww) == (20, 44, 300) and abs(hh - 260) <= 2, ('boot geometry', (x, y, ww, hh))

        # drag by the title bar: the window moves by the drag delta
        grab = (x + ww // 2, y + k['TITLE_H'] // 2)
        pnt.drag(grab[0], grab[1], grab[0] + 200, grab[1] + 120,
                 rect=(x, y, x + ww, y + k['TITLE_H']))
        img = snap()
        moved = window_of(img, k)
        # The pointer walks with a 2 px tolerance, so the window lands
        # within that of the delta rather than exactly on it.
        assert abs(moved[0] - (x + 200)) <= 3 and abs(moved[1] - (y + 120)) <= 3, ('drag', moved)
        assert moved[2] == ww and abs(moved[3] - hh) <= 2, ('drag changed size', moved)

        # resize from the grip
        gx, gy = moved[0] + moved[2] - k['GRIP'] // 2, moved[1] + moved[3] - k['GRIP'] // 2
        # Keep the whole 7x7 cursor sprite on the screen: the harness reads the
        # cursor back out of the frame, and a sprite clipped by the edge is not
        # visible, which would read as a stuck pointer rather than a bad target.
        tx = min(gx + 160, w - 10)
        ty = min(gy + 100, h - 10)
        pnt.drag(gx, gy, tx, ty,
                 rect=(moved[0] + moved[2] - k['GRIP'], moved[1] + moved[3] - k['GRIP'],
                       moved[0] + moved[2], moved[1] + moved[3]))
        img = snap()
        grown = window_of(img, k)
        assert grown[2] > moved[2] and grown[3] > moved[3], ('grow', moved, grown)
        assert abs(grown[0] - moved[0]) <= 2 and abs(grown[1] - moved[1]) <= 2, ('grow moved it', grown)

        # the floor: drag the grip far past the minimum
        gx, gy = grown[0] + grown[2] - k['GRIP'] // 2, grown[1] + grown[3] - k['GRIP'] // 2
        pnt.drag(gx, gy, grown[0] + 10, grown[1] + 10,
                 rect=(grown[0] + grown[2] - k['GRIP'], grown[1] + grown[3] - k['GRIP'],
                       grown[0] + grown[2], grown[1] + grown[3]))
        img = snap()
        floor = window_of(img, k)
        assert abs(floor[2] - 120) <= 2 and abs(floor[3] - 80) <= 2, ('floor', floor)

        # the red light closes it; the dock tile brings it back where it was
        dot = (floor[0] + 8 * k['SCALE'], floor[1] + k['TITLE_H'] // 2 - 4 * k['SCALE'])
        pnt.click(dot[0] + 3, dot[1] + 3,
                  rect=(dot[0], dot[1], dot[0] + 8 * k['SCALE'], dot[1] + 8 * k['SCALE']))
        img = snap()
        assert region(img, NOTES_BODY) is None, 'red light did not close the window'
        dock_left = (w - k['DOCK_W']) // 2
        tile = dock_left + 12 * k['SCALE'] + 2 * (k['TILE'] + k['TILE_GAP']) * k['SCALE']
        tile_y = h - k['DOCK_H'] * k['SCALE'] - k['DOCK_MARGIN'] * k['SCALE'] + 8 * k['SCALE']
        pnt.click(tile + k['TILE'] // 2, tile_y + k['TILE'] // 2,
                  rect=(tile, tile_y, tile + k['TILE'], tile_y + k['TILE']))
        img = snap()
        back = window_of(img, k)
        assert (back[0], back[1], back[2]) == (floor[0], floor[1], floor[2]) \
            and abs(back[3] - floor[3]) <= 2, ('reopen geometry', floor, back)
    finally:
        if s:
            s.close()
        p.stop()


if __name__ == '__main__':
    k = constants()
    with tempfile.TemporaryDirectory(prefix='deskwin-iso-') as temp:
        iso = build(Path(temp), k)
        run(iso, k)
    print('ok desktop window: drag, resize, floor, red light, dock reopen')
