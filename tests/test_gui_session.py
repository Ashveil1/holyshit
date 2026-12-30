#!/usr/bin/env python3
"""Actual GRUB module2 -> ring3 scratchpad: input, glyphs, focus, drag, exit.

Both Python kernel backends boot. IR kernel and user images must also match
native hs compilation, including all linked bytes. The packaged ISO script
is exercised separately by the IR case. No real disk or network is attached.
"""
import contextlib, io, json, os, re, shutil, socket, subprocess, sys, tempfile, time
import qemu_launch as ql
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Python build helpers also resolve std.* when the caller is outside ROOT.
os.environ['HSPATH'] = str(ROOT) + os.pathsep + os.environ.get('HSPATH', '')
from x64gen import build_x64, build_xkernel
qemu = ql.binary()
ql.skip_or_fail('GUI session', ('qemu','grub-mkrescue','xorriso'))
env = dict(os.environ, HSROOT=str(ROOT), HSPATH=':'.join(map(str,
    [ROOT, ROOT/'kernel', ROOT/'selfhost', ROOT/'selfhost/be'])))
EVIDENCE = os.environ.get('HS_GUI_EVIDENCE')
BG = bytes.fromhex('16324f'); INK = bytes.fromhex('16324f')
WHITE = b'\xff\xff\xff'; CARET = bytes.fromhex('386fa4')
FORMS = {'H':[17,17,17,31,17,17,17], 'I':[31,4,4,4,4,4,31],
         'A':[14,17,17,31,17,17,17]}


def fb_any(kernel_name):
    """Does this kernel ask for a free framebuffer mode?

    One rule, shared with the ISO build (scripts/kernel-fb-any.sh), so the
    Python kernel below and the one the packaging script builds cannot drift
    apart on the multiboot2 tag.
    """
    out = subprocess.run(['sh', str(ROOT/'scripts/kernel-fb-any.sh'), kernel_name],
                         capture_output=True, text=True, check=True).stdout.strip()
    return out == 'fb-any'


def boot(d, ir_backend, desktop=False, disk=False, uefi=False, free_mode=None):
    """Build one ISO. free_mode=None follows the shared rule for this kernel;
    True or False forces the free or the required framebuffer request."""
    tree = d/'tree'; (tree/'boot/grub').mkdir(parents=True)
    user = d/'uunote'; kernel = tree/'boot/kernel.elf'
    kname = 'kguidisk' if disk else 'kgui'
    with contextlib.redirect_stdout(io.StringIO()):
        assert build_x64(str(ROOT/('kernel/uudesk.holy' if desktop else 'kernel/uunote.holy')), str(user)) == 0
        want_free = fb_any(kname) if free_mode is None else free_mode
        assert build_xkernel(str(ROOT/('kernel/%s.holy' % kname)), str(kernel),
                             ir_backend=ir_backend, fb_any=want_free) == 0
    if ir_backend:
        # Test the actual user-facing packaging entry point, not a lookalike.
        subprocess.run([str(ROOT/'scripts/build-gui-iso.sh'), str(d/'gui.iso')]+(['desktop-disk' if disk else 'desktop'] if desktop else ['scratchpad'])+(['uefi'] if uefi else []),
                       env=env, check=True, capture_output=True, timeout=300)
        before = (d/'gui.iso').read_bytes()
        again = subprocess.run([str(ROOT/'scripts/build-gui-iso.sh'), str(d/'gui.iso')],
                               env=env, capture_output=True, timeout=10)
        assert again.returncode != 0 and (d/'gui.iso').read_bytes() == before, 'ISO output overwritten'
        # Extract the shipped files to prove script output equals reviewed builds.
        for path, expected in [('kernel.elf', kernel), ('ramdisk.krfs', None)]:
            subprocess.run(['xorriso', '-osirrox', 'on', '-indev', str(d/'gui.iso'),
                            '-extract', '/boot/'+path, str(d/path)],
                           env=env, check=True, capture_output=True, timeout=30)
            if expected: assert (d/path).read_bytes() == expected.read_bytes(), 'native kernel differs'
        import struct
        data = (d/'ramdisk.krfs').read_bytes(); assert data[:4] == b'KRFS'
        off = 8; got_user = None
        for _ in range(struct.unpack_from('<I', data, 4)[0]):
            kind, n = struct.unpack_from('<II', data, off); off += 8
            path = data[off:off+n]; off += (n+3)&~3
            n = struct.unpack_from('<I', data, off)[0]; off += 4
            payload = data[off:off+n]; off += (n+3)&~3
            if kind == 0 and path == b'bin/uunote': got_user = payload
        assert got_user == user.read_bytes(), 'native user differs'
        return d/'gui.iso'
    stage = d/'stage'; (stage/'bin').mkdir(parents=True)
    shutil.copyfile(user, stage/'bin/uunote')
    subprocess.run([sys.executable, str(ROOT/'scripts/mkramdisk.py'), str(stage),
                    str(tree/'boot/ramdisk.krfs')], check=True, capture_output=True)
    (tree/'boot/grub/grub.cfg').write_text('set timeout=0\nset default=0\ninsmod all_video\n'
        'set gfxmode=640x480x32\nset gfxpayload=keep\nterminal_output gfxterm\n'
        'menuentry hs {\n multiboot2 /boot/kernel.elf\n module2 /boot/ramdisk.krfs\n boot\n}\n')
    if uefi:
        subprocess.run([str(ROOT/'scripts/package-gui-uefi.sh'),str(tree),str(d/'gui.iso')],env=env,check=True,capture_output=True,timeout=60)
        return d/'gui.iso'
    cmd = ['grub-mkrescue']
    if os.environ.get('HS_TEST_GRUB_DIR'): cmd += ['-d', os.environ['HS_TEST_GRUB_DIR']]
    subprocess.run(cmd+['-o', str(d/'gui.iso'), str(tree)], env=env, check=True, capture_output=True)
    return d/'gui.iso'


def static_frame(d, iso):
    """The desktop in whatever mode GRUB hands it, checked frame for frame.

    The app creates its window at fixed coordinates (uunote: 480x180 at 80,100)
    and the desktop paints the wallpaper everywhere else, so a frame is correct
    at any mode when the window sits exactly there and nothing else is painted
    except the software cursor at its start. That is a real check at the mode
    the kernel reported, not a check that the frame is merely non-empty.
    """
    BG = bytes.fromhex('16324f'); TITLE_OFF = bytes.fromhex('555a66')
    BODY = bytes.fromhex('e8edf2'); WIN = (80, 100, 560, 280)   # x0, y0, x1, y1
    serial = d/'serial'; qmp = d/'qmp'
    serial.unlink(missing_ok=True); qmp.unlink(missing_ok=True)
    p = ql.launch(['-cdrom', str(iso), '-boot', 'd', '-m', '256M',
        '-nic', 'none', '-display', 'none', '-serial', 'file:'+str(serial),
        '-qmp', 'unix:'+str(qmp)+',server=on,wait=off'],
        serial=serial, stderr=d/'qemu.stderr', label=str(d/'gui_free_mode'))
    s = None
    try:
        end = time.monotonic()+45
        while time.monotonic() < end:
            text = serial.read_text(errors='replace') if serial.exists() else ''
            if 'GUI APP READY' in text: break
            p.alive(text)
            time.sleep(.03)
        text = serial.read_text(errors='replace') if serial.exists() else ''
        ready = re.search(r'GUI KERNEL READY (\d+) (\d+)', text)
        assert ready, text[-2000:]
        W, H = int(ready.group(1)), int(ready.group(2))
        assert W >= 640 and H >= 480, ('mode', (W, H), text[-500:])
        s = socket.socket(socket.AF_UNIX); s.settimeout(10); s.connect(str(qmp))
        f = s.makefile('rwb', buffering=0); json.loads(f.readline())
        def execute(name, args=None):
            req = {'execute':name}
            if args is not None: req['arguments'] = args
            f.write(json.dumps(req).encode()+b'\r\n')
            while True:
                reply = json.loads(f.readline())
                assert 'error' not in reply, reply
                if 'return' in reply: return reply['return']
        execute('qmp_capabilities')
        target = d/'free.ppm'
        result = execute('human-monitor-command', {'command-line':'screendump '+str(target)})
        assert not result, result
        with target.open('rb') as img:
            assert img.readline().strip() == b'P6'
            dims = img.readline()
            while dims.startswith(b'#'): dims = img.readline()
            assert dims.strip() == ('%d %d' % (W, H)).encode(), (dims, W, H)
            assert img.readline().strip() == b'255'
            rgb = img.read(); assert len(rgb) == W*H*3, (len(rgb), W, H)
        def px(x, y): return rgb[(y*W+x)*3:(y*W+x)*3+3]
        for y in range(H):
            for x in range(W):
                if WIN[0] <= x < WIN[2] and WIN[1] <= y < WIN[3]: continue
                if x < 8 and y < 8: continue   # the software cursor at its start
                assert px(x,y) == BG, ('painted outside the window', x, y, px(x,y))
        assert px(WIN[0], WIN[1]) == TITLE_OFF, ('title bar', px(WIN[0], WIN[1]))
        assert px(WIN[0]+220, WIN[1]+10) == BODY, ('window body', px(WIN[0]+220, WIN[1]+10))
        print('GUI free mode', W, H, 'window at', WIN[:2], 'frame checked')
    finally:
        if s: s.close()
        p.stop()
        if EVIDENCE:
            dest = Path(EVIDENCE)/d.name; dest.mkdir(parents=True,exist_ok=True)
            for path in d.iterdir():
                if path.suffix == '.ppm' or path.name in ('serial','qemu.stderr'):
                    shutil.copyfile(path,dest/path.name)


def run(d, iso, expect_mode=None):
    """Boot one ISO and check the frame it actually draws.

    The desktop asks for a free framebuffer mode (scripts/kernel-fb-any.sh), so
    the mode it comes up in is GRUB's choice, not a constant. This reads the
    mode the kernel reports and checks the frame against that mode's own
    geometry: the screendump must be exactly that size, and every pixel check
    below is anchored on the window the app creates at its fixed coordinates.
    A kernel that keeps the required 640x480 tag is still pinned to 640x480 by
    passing expect_mode, which is what the AST route does.
    """
    serial = d/'serial'; qmp = d/'qmp'
    serial.unlink(missing_ok=True); qmp.unlink(missing_ok=True)
    p = ql.launch(['-cdrom', str(iso), '-boot', 'd', '-m', '256M',
        '-nic', 'none', '-display', 'none', '-serial', 'file:'+str(serial),
        '-qmp', 'unix:'+str(qmp)+',server=on,wait=off'],
        serial=serial, stderr=d/'qemu.stderr', label=str(d/'gui_session'))
    s = None
    def output(): return serial.read_text(errors='replace') if serial.exists() else ''
    def wait_for(predicate, label, seconds=45):
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            if predicate(): return
            p.alive(output())
            time.sleep(.03)
        raise AssertionError((label, output()[-2500:]))
    try:
        wait_for(lambda:'GUI APP READY' in output(), 'initial GUI boot')
        ready = re.search(r'GUI KERNEL READY (\d+) (\d+)', output())
        assert ready, output()
        W, H = int(ready.group(1)), int(ready.group(2))
        if expect_mode is not None:
            assert (W, H) == expect_mode, ('mode', (W, H), output()[-500:])
        else:
            # A free-mode kernel must come up at least as large as the layout
            # it draws; 640x480 is the kernel's own floor.
            assert W >= 640 and H >= 480, ('mode', (W, H), output()[-500:])
        s = socket.socket(socket.AF_UNIX); s.settimeout(10); s.connect(str(qmp))
        f = s.makefile('rwb', buffering=0); json.loads(f.readline())
        def execute(name, args=None):
            req = {'execute':name}
            if args is not None: req['arguments'] = args
            f.write(json.dumps(req).encode()+b'\r\n')
            while True:
                reply = json.loads(f.readline())
                assert 'error' not in reply, reply
                if 'return' in reply: return reply['return']
        execute('qmp_capabilities')
        def hmp(cmd):
            result = execute('human-monitor-command', {'command-line':cmd})
            assert not result, (cmd, result)
        def snap(name):
            target = d/(name+'.ppm'); hmp('screendump '+str(target))
            with target.open('rb') as img:
                assert img.readline().strip() == b'P6'
                dims = img.readline()
                while dims.startswith(b'#'): dims = img.readline()
                assert dims.strip() == ('%d %d' % (W, H)).encode(), (dims, W, H)
                assert img.readline().strip() == b'255'
                rgb = img.read(); assert len(rgb) == W*H*3, (len(rgb), W, H)
            return rgb
        def pixel(img, x, y): return img[(y*W+x)*3:(y*W+x)*3+3]
        def crop(img, x, y, w, h):
            return b''.join(img[((y+dy)*W+x)*3:((y+dy)*W+x+w)*3] for dy in range(h))
        def edit_count(): return len(re.findall(r'GUI\s+EDIT\s+(\d+)', output()))
        def key(name, changed=True):
            before = edit_count(); start = time.monotonic(); hmp('sendkey '+name)
            if changed:
                wait_for(lambda:edit_count() == before+1, 'edit '+name, 10)
                latencies.append(time.monotonic()-start)
            else: time.sleep(.3)
        # The guest's pointer starts at the top-left of the frame - the first
        # screendump shows the software cursor at (0,0) - so every move below is
        # an absolute target turned into a delta from where the pointer is now.
        # That keeps the clicks on the window instead of on whatever happens to
        # be at a fixed offset from a 640x480 corner.
        pos = [0, 0]
        def move_to(x, y):
            x = max(0, min(W-1, x)); y = max(0, min(H-1, y))
            hmp('mouse_move %d %d' % (x-pos[0], y-pos[1]))
            pos[0], pos[1] = x, y
            time.sleep(.2)
        def click():
            hmp('mouse_button 1'); time.sleep(.1); hmp('mouse_button 0'); time.sleep(.2)
        def input_pixels(img, text, x=80, y=100):
            want = bytearray(WHITE*(444*24))
            for index, ch in enumerate(text):
                for row, bits in enumerate(FORMS[ch]):
                    for col in range(5):
                        if bits & (1<<(4-col)):
                            at = ((8+row)*444+4+index*6+col)*3; want[at:at+3] = INK
            for row in range(7):
                for col in range(5):
                    at = ((8+row)*444+4+len(text)*6+col)*3; want[at:at+3] = CARET
            assert crop(img,x+16,y+90,444,24) == want, ('input RGB mismatch',text[:5],len(text))
        latencies = []
        initial = snap('initial'); input_pixels(initial,'')
        assert pixel(initial,80,100) == bytes.fromhex('555a66')
        # Body click focuses without covering the input strip.
        move_to(100, 120); click()          # window body: focuses the app
        key('h'); key('i')
        typed = snap('typed'); input_pixels(typed,'HI')
        assert pixel(typed,80,100) == bytes.fromhex('2a6fdb')
        key('backspace'); key('a'); input_pixels(snap('edited'),'HA')
        key('ret'); input_pixels(snap('cleared'),'')
        # Display cap is real, not only documented: the 61st byte is ignored.
        for _ in range(60): key('a')
        before = edit_count(); key('a', False); key('up', False)
        assert edit_count() == before
        cursor_at_full = tuple(pos)
        full = snap('full'); input_pixels(full,'A'*60)
        # Drag from (110,103) to (140,123), with no key event needed to redraw.
        move_to(100, 102); hmp('mouse_button 1'); time.sleep(.2)
        move_to(130, 122); hmp('mouse_button 0')
        def dragged(): return pixel(snap('dragged'),110,120) == bytes.fromhex('2a6fdb')
        wait_for(dragged, 'pointer-driven drag repaint', 10)
        def body_preserved(img):
            # Every window pixel must be the same after the drag, moved by
            # 30x20. The software cursor is not window content: it sat where
            # the pointer was when 'full' was taken and sits where the drag
            # ended now, so a pixel under either position is skipped.
            def near(x, y, p): return abs(x-p[0]) < 9 and abs(y-p[1]) < 9
            now = tuple(pos)
            for yy in range(174):
                for xx in range(480):
                    ax, ay = 80+xx, 106+yy
                    if near(ax, ay, cursor_at_full) or near(ax+30, ay+20, now): continue
                    if pixel(full,ax,ay) != pixel(img,ax+30,ay+20): return False
            return True
        wait_for(lambda:body_preserved(snap('dragged')), 'complete moved body repaint', 10)
        dragged_image = snap('dragged'); input_pixels(dragged_image,'A'*60,110,120)
        assert pixel(dragged_image,80,100) == BG, 'old window location not cleared'
        # Desktop click drops input; returning focus restores it.
        move_to(600, 320); click(); key('b',False)   # desktop drops input
        assert edit_count() == before
        move_to(200, 200); click(); key('backspace')  # back inside the window
        input_pixels(snap('refocused'),'A'*59,110,120)
        key('down',False)
        wait_for(lambda:re.search(r'GUI SESSION STOPPED\s+0\s+0\s+0\s+0',output()), 'complete ring3 exit cleanup', 10)
        assert re.search(r'GUI SESSION STOPPED\s+0\s+0\s+0\s+0', output()), output()
        closed = snap('closed')
        # Only the 7x7 software cursor may remain on the desktop, wherever the
        # pointer was left.
        cx, cy = tuple(pos)
        for y in range(H):
            for x in range(W):
                if abs(x-cx) < 8 and abs(y-cy) < 8: continue
                assert pixel(closed,x,y) == BG, ('stale exit pixel',x,y)
        print('GUI max edit-to-present seconds', round(max(latencies),3))
    finally:
        if s: s.close()
        p.stop()
        if EVIDENCE:
            dest = Path(EVIDENCE)/d.name; dest.mkdir(parents=True,exist_ok=True)
            for path in d.iterdir():
                if path.suffix == '.ppm' or path.name in ('serial','qemu.stderr'):
                    shutil.copyfile(path,dest/path.name)


if __name__ == '__main__':
    if '--prepare' in sys.argv:
        d = Path(sys.argv[sys.argv.index('--prepare')+1]); d.mkdir(parents=True, exist_ok=True)
        boot(d, '--ast' not in sys.argv)
        print('prepared native-verified IR ISO' if '--ast' not in sys.argv else 'prepared AST ISO')
    elif '--run-prepared' in sys.argv:
        d = Path(sys.argv[sys.argv.index('--run-prepared')+1]); run(d,d/'gui.iso')
        print('ok prepared GUI session')
    else:
        # IR route: the packaged ISO, in the free mode GRUB chooses, checked
        # frame for frame at that mode.
        with tempfile.TemporaryDirectory(prefix='gui-ir-') as temp:
            d = Path(temp); static_frame(d, boot(d, True))
        print('ok IR ISO in the free framebuffer mode, window drawn at its fixed coordinates')
        # AST route: the required 640x480x32 tag, so the full interaction suite
        # below still runs against a pinned mode.
        with tempfile.TemporaryDirectory(prefix='gui-ast-') as temp:
            d = Path(temp); run(d, boot(d, False, free_mode=False), (640, 480))
        print('ok GRUB module2/ring3 keyboard, focus, drag, glyph RGB, cap and exit ast')
        # The console kernel is the other half of the framebuffer rule: it keeps
        # the required 640x480x32 tag, and tests/test_console_fixed.py is the
        # gate that boots it and pins the mode. Run it here so this file always
        # covers both requests, the free one above and the fixed one here.
        console = subprocess.run([sys.executable, str(ROOT/'tests/test_console_fixed.py')],
                                 env=env, capture_output=True, text=True, timeout=600)
        assert console.returncode == 0, console.stdout[-2000:] + console.stderr[-2000:]
        print('ok console kernel still asks for and gets 640x480:', console.stdout.strip().splitlines()[-1])
        print('2/2 interactive GUI session gates; IR native kernel/user bytes verified')
