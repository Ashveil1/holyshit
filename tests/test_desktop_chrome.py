#!/usr/bin/env python3
"""Desktop chrome session: minimise, restore, close, reopen, and a clock that moves.

Builds the shell desktop (kguitop kernel, uutop app) into a GRUB ISO, boots it
under QEMU and drives the real pointer over QMP. Every step is proved from the
guest's own pixels, so a click that lands nowhere fails its step instead of
passing it - which is the only way a session check earns its keep next to the
kernel gates.

Needs: qemu-system-x86_64, grub-mkrescue (or HS_TEST_GRUB_DIR pointing at the
grub modules), and the repo's own scripts/mkramdisk.py. Nothing outside the
tree.

PASS means every step printed ok and the process exited 0: the note's body
pixel is wallpaper after the yellow light and after the red light, back after
the dock tile, and the menu bar differs 65 s later with nothing touched.

Usage: test_desktop_chrome.py [--quick]   (--quick skips the 65 s clock step)
"""
import contextlib, io, json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tests'))
import qemu_launch as ql
from x64gen import build_x64, build_xkernel
qemu = ql.binary()
ql.skip_or_fail('desktop chrome')
os.environ.setdefault('HSPATH', f'{ROOT}:{ROOT}/kernel')

WALL = (35, 45, 72)      # wallpaper where the note's body sits, from the frame
SAMPLE = (100, 150)      # inside the NOTES body
RED = (24, 46, 32, 54)
YELLOW = (36, 46, 44, 54)
GREEN = (48, 46, 56, 54)
TILE_N = (382, 550, 418, 586)
# The mark in the bar, and the two rows of the panel it opens. The panel is
# kchrome's own geometry (menu_rect): x 8..176, top = bar + 2, pad 6, two rows
# of 22 - so row 0 is y 28..50 and row 1 is y 50..72. The sample point sits
# inside the panel and clear of the label text.
MARK = (10, 4, 22, 16)
MENU_CLOSE = (40, 30, 90, 46)
MENU_MINIMISE = (40, 52, 90, 68)
MENU_SAMPLE = (168, 30)
PANEL = (242, 244, 248)  # kchrome PANEL 0xf2f4f8
# A point that is wallpaper until the window is zoomed: the green light grows
# the window from its own corner to the zoom target, which reaches x 768.
ZOOM_SAMPLE = (400, 200)
QUICK = '--quick' in sys.argv


def build(d):
    stage = d / 'stage'; (stage / 'bin').mkdir(parents=True)
    tree = d / 'tree'; (tree / 'boot/grub').mkdir(parents=True)
    with contextlib.redirect_stdout(io.StringIO()):
        assert build_x64(str(ROOT / 'kernel/uutop.holy'), str(stage / 'bin/uunote')) == 0
        assert build_xkernel(str(ROOT / 'kernel/kguitop.holy'), str(tree / 'boot/kernel.elf'),
                             fb_any=True) == 0
    subprocess.run([sys.executable, str(ROOT / 'scripts/mkramdisk.py'), str(stage),
                    str(tree / 'boot/ramdisk.krfs')], check=True, capture_output=True)
    (tree / 'boot/grub/grub.cfg').write_text(
        'set timeout=0\nset default=0\ninsmod all_video\nset gfxmode=auto\n'
        'set gfxpayload=keep\nterminal_output gfxterm\n'
        'menuentry hs {\n multiboot2 /boot/kernel.elf\n module2 /boot/ramdisk.krfs\n boot\n}\n')
    cmd = ['grub-mkrescue']
    if os.environ.get('HS_TEST_GRUB_DIR'):
        cmd += ['-d', os.environ['HS_TEST_GRUB_DIR']]
    subprocess.run(cmd + ['-o', str(d / 'gui.iso'), str(tree)], check=True, capture_output=True)
    return d / 'gui.iso'


def ppm(path):
    data = Path(path).read_bytes()
    parts = data.split(b'\n', 3)
    w, h = parts[1].split()
    return int(w), int(h), parts[3]


def main():
    fails = 0
    def check(label, ok, detail=''):
        nonlocal fails
        if ok:
            print('ok', label, detail)
        else:
            fails += 1
            print('FAIL', label, detail)
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        iso = build(d)
        serial = d / 'serial'; qmp = d / 'qmp'
        p = ql.launch(['-cdrom', str(iso), '-boot', 'd', '-m', '256M', '-nic', 'none',
                       '-display', 'none', '-serial', 'file:' + str(serial),
                       '-qmp', 'unix:' + str(qmp) + ',server=on,wait=off'],
                      serial=serial, stderr=d / 'qemu.stderr', label=str(d / 'chrome'))
        s = None
        try:
            end = time.monotonic() + 60
            while time.monotonic() < end:
                if serial.exists() and 'APP windows open' in serial.read_text(errors='replace'):
                    break
                p.alive()
                time.sleep(0.05)
            else:
                raise AssertionError('desktop never reported its windows open')
            time.sleep(1.5)
            s = socket.socket(socket.AF_UNIX); s.settimeout(20); s.connect(str(qmp))
            f = s.makefile('rwb', buffering=0); json.loads(f.readline())
            def cmd(name, args=None):
                req = {'execute': name}
                if args is not None:
                    req['arguments'] = args
                f.write(json.dumps(req).encode() + b'\r\n')
                while True:
                    r = json.loads(f.readline())
                    if 'return' in r:
                        return r['return']
            cmd('qmp_capabilities')
            def hmp(line):
                cmd('human-monitor-command', {'command-line': line})
            cur = [0, 0]
            def click(rect):
                x = (rect[0] + rect[2]) // 2; y = (rect[1] + rect[3]) // 2
                hmp('mouse_move %d %d' % (x - cur[0], y - cur[1])); cur[0], cur[1] = x, y
                time.sleep(0.2); hmp('mouse_button 1'); time.sleep(0.15)
                hmp('mouse_button 0'); time.sleep(0.9)
            def shot(name):
                path = d / (name + '.ppm')
                hmp('screendump ' + str(path)); time.sleep(0.4)
                return ppm(path)
            def pixel(img, xy):
                w, hgt, rgb = img
                off = (xy[1] * w + xy[0]) * 3
                return tuple(rgb[off:off + 3])
            note = pixel(shot('open'), SAMPLE)
            check('note open at the sample point', note != WALL, str(note))
            click(YELLOW)
            check('yellow light minimises', pixel(shot('min'), SAMPLE) == WALL)
            click(TILE_N)
            check('dock tile restores', pixel(shot('restored'), SAMPLE) == note)
            click(RED)
            check('red light closes', pixel(shot('closed'), SAMPLE) == WALL)
            click(TILE_N)
            check('tile reopens', pixel(shot('reopened'), SAMPLE) == note)
            # The system menu: the mark opens a panel, its rows act on the
            # focused window, and the panel leaves nothing behind when it
            # closes. Every step is read off the guest's own pixels.
            _img = shot('premenu'); _z = pixel(_img, ZOOM_SAMPLE)
            print('diag premenu screen', _img[:2], 'WALL', WALL)
            for _pt in [(100,150),(400,200),(400,470),(300,400),(760,560),(400,60),(700,200),(700,400),(20,50)]:
                print('diag grid', _pt, pixel(_img, _pt))
            check('wallpaper where the zoom will reach', _z == WALL, str(_z))
            click(MARK)
            check('the mark opens the panel', pixel(shot('menu-open'), MENU_SAMPLE) == PANEL)
            click(MENU_MINIMISE)
            _img2 = shot('menu-min'); _m = pixel(_img2, SAMPLE)
            print('diag menu-min grid')
            for _pt in [(100,150),(400,200),(400,470),(760,560),(700,200),(700,400)]:
                print('diag grid2', _pt, pixel(_img2, _pt))
            check('the panel minimises the focused window', _m == WALL, str(_m))
            check('and the panel is gone', pixel(shot('menu-min2'), MENU_SAMPLE) != PANEL)
            click(TILE_N)
            check('the tile brings it back after the menu', pixel(shot('menu-restored'), SAMPLE) == note)
            click(MARK)
            click(MENU_CLOSE)
            check('the panel closes the focused window', pixel(shot('menu-close'), SAMPLE) == WALL)
            click(TILE_N)
            check('and the tile reopens it again', pixel(shot('menu-reopen'), SAMPLE) == note)
            # The green light zooms: the frame grows and the body surface grows
            # with it, so the window's own body colour arrives where wallpaper
            # was. A frame that resized without its surface would leave the old
            # wallpaper there, which is exactly the smear this step is for.
            click(GREEN)
            check('the green light zooms the window', pixel(shot('zoomed'), ZOOM_SAMPLE) != WALL)
            click(GREEN)
            _u = pixel(shot('unzoomed'), ZOOM_SAMPLE); print('diag unzoomed ZOOM_SAMPLE', ZOOM_SAMPLE, _u); check('a second press restores the size', _u == WALL, str(_u))
            if QUICK:
                print('skip menu-bar clock (--quick)')
            else:
                w, hgt, b0 = shot('clock0')
                time.sleep(65)
                w2, h2, b1 = shot('clock1')
                check('menu-bar clock moved', b0[:w * 24 * 3] != b1[:w2 * 24 * 3])
        finally:
            if s is not None:
                s.close()
            p.stop()
    print('DESKTOP CHROME', 'PASS' if fails == 0 else 'FAIL %d' % fails)
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
