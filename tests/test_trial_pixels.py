#!/usr/bin/env python3
"""The trial image draws its report lines on the screen, not only on serial (B60).

The trial's evidence is a photograph of the screen. Every assertion about the
report lines until now read the serial log, so a machine could print them to
serial and draw nothing, and the photo would show a prompt with no report
above it - the outcome B55 exists to prevent.

This boots the artefact, screendumps at the prompt, and matches the glyphs in
framebuffer memory against the font's own bitmaps, the way test_shell_boot's
prompt oracle does. Two assertions per line, not one: the uppercase form must
match, and the lowercase form must not. The shared font has no lowercase
glyphs - kfont.std_index folds a-z to A-Z - so the screen shows DISPLAY: SCAN
where the serial log says "display: scan". Pinning that here means a font
change that starts drawing lowercase reds this suite, and whoever makes it has
to update the note in the trial instructions that tells Ash the screen will be
in capitals.
"""
import ast, os, re, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_trial_image as tt

ROOT = sb.ROOT
BG = bytes.fromhex('101418')
FG = bytes.fromhex('dde3ea')


def font():
    src = (ROOT/'std/font.holy').read_text()
    chars = ast.literal_eval(re.search(r'^characters = (.+)$', src, re.M)[1])
    rows = ast.literal_eval(re.search(r'^rows = (.+)$', src, re.M)[1])
    return chars, rows


def want(chars, rows, text):
    """The pixels a line must occupy: 5x7 glyphs drawn at 2x, 12px per column."""
    w = len(text)*12
    buf = bytearray(BG*(w*16))
    for col, ch in enumerate(text):
        for yy, bits in enumerate(rows[chars.index(ch)]):
            for xx in range(5):
                if bits & (1 << (4-xx)):
                    for dy in range(2):
                        for dx in range(2):
                            off = ((yy*2+dy)*w + col*12+xx*2+dx)*3
                            buf[off:off+3] = FG
    return bytes(buf)


def crop(rgb, y, n, x0=8):
    w = n*12
    return b''.join(rgb[((y+dy)*640+x0)*3:((y+dy)*640+x0+w)*3] for dy in range(16))


def first_text_row(rgb):
    for y in range(0, 480):
        for x in range(0, 640):
            if rgb[(y*640+x)*3:(y*640+x)*3+3] != BG:
                return y
    return -1


def screenshot(d, iso, label):
    """Boot, wait for the prompt, and return the framebuffer as raw RGB."""
    serial = d/(label+'.serial'); shot = d/(label+'.ppm')
    serial.unlink(missing_ok=True); shot.unlink(missing_ok=True)
    err = (d/(label+'.stderr')).open('wb')
    p = subprocess.Popen([tt.qemu, '-m', '256M', '-nic', 'none', '-display', 'none',
                          '-serial', 'file:'+str(serial),
                          '-qmp', 'unix:'+str(d/'qmp')+',server=on,wait=off',
                          '-cdrom', str(iso), '-boot', 'd'], stderr=err)
    try:
        end = time.monotonic()+120
        while time.monotonic() < end:
            text = serial.read_text(errors='replace') if serial.exists() else ''
            if 'sh> ' in text:
                break
            assert p.poll() is None, ('QEMU exited', label, text[-1500:])
            time.sleep(.05)
        else:
            raise AssertionError(('no prompt', label))
        import json, socket
        s = socket.socket(socket.AF_UNIX); s.settimeout(15)
        s.connect(str(d/'qmp'))
        f = s.makefile('rwb', buffering=0); json.loads(f.readline())
        def cmd(name, args=None):
            r = {'execute': name}
            if args is not None: r['arguments'] = args
            f.write(json.dumps(r).encode()+b'\r\n')
            while True:
                m = json.loads(f.readline())
                if 'return' in m: return m['return']
        cmd('qmp_capabilities')
        time.sleep(.5)
        cmd('human-monitor-command', {'command-line': 'screendump '+str(shot)})
        time.sleep(1)
        with shot.open('rb') as im:
            assert im.readline().strip() == b'P6', 'not a PPM'
            dims = im.readline()
            while dims.startswith(b'#'): dims = im.readline()
            assert dims.strip() == b'640 480', dims
            assert im.readline().strip() == b'255'
            rgb = im.read()
        assert len(rgb) == 640*480*3, len(rgb)
        return rgb
    finally:
        p.terminate()
        try: p.wait(timeout=10)
        except subprocess.TimeoutExpired: p.kill()
        err.close()


def run(ir):
    with tempfile.TemporaryDirectory(prefix='trialpixels-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t)
        bios = d/'trial-bios.iso'
        subprocess.run([str(ROOT/'scripts/build-gui-iso.sh'), str(bios), 'shell-trial'],
                       env=sb.ENV, check=True, capture_output=True, timeout=300)
        chars, rows = font()
        # The uppercase pin. The shared font has no lowercase glyphs, so the
        # screen shows DISPLAY: SCAN where the log says "display: scan", and a
        # lowercase oracle here could never pass. If the font ever grows
        # lowercase this reds, and whoever adds it has to update the trial
        # note that tells Ash the screen will be in capitals.
        lower = [c for c in chars if 'a' <= c <= 'z']
        assert not lower, ('the font grew lowercase glyphs', lower)
        rgb = screenshot(d, bios, 'bios')
        top = first_text_row(rgb)
        assert top >= 0, 'the screen is empty: nothing was drawn at all'

        # the first report line, exactly where the console starts
        line = 'DISPLAY: SCAN'
        assert crop(rgb, top, len(line)) == want(chars, rows, line), \
            ('the first report line is not drawn at the top of the screen', top)

        # the line Ash will photograph when input is the question
        kbd = 'INPUT: USB KBD=0'
        hits = [y for y in range(0, 480-16) if crop(rgb, y, len(kbd)) == want(chars, rows, kbd)]
        assert hits, 'the input line is not on the screen'

    print('ok trial pixels', 'ir' if ir else 'ast')


if __name__ == '__main__':
    if not tt.qemu:
        if os.environ.get('HS_REQUIRE_GUI') == '1':
            raise SystemExit('FAIL required trial pixel gate: QEMU missing')
        print('skip trial pixels: QEMU unavailable')
        sys.exit(0)
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} trial pixel gates')
