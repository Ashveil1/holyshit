#!/usr/bin/env python3
"""Kernel console font: printable ASCII symbols missing from std.font (B26).

std.font covers space, A-Z (lowercase folds to upper), 0-9 and . , : ! ? - + /
= < > [ ] ( ) _. Everything else drew as `?`, so the symbols the USB shell can
now type (" # $ % & ' * ; @ \\ ^ ` { | } ~) were unreadable on screen. This
draws every one of them through kfont.draw_bytes on a QEMU-run kernel image
into a guarded RGB32 buffer and compares each pixel against these glyph
bitmaps (the oracle). Letters and an existing symbol are drawn too, so
nothing already working changes. Raw bytes 0 and 255 keep falling back to `?`
(covered by test_kfont_bytes).
"""
from pathlib import Path
import contextlib, io, json, os, shutil, subprocess, sys, tempfile, time
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0,str(ROOT/'tests'))
import qemu_launch as ql
from x64gen import build_xkernel
qemu = shutil.which('qemu-system-x86_64')
if not qemu: print('skip kernel font ext: QEMU unavailable'); sys.exit(0)
os.environ['HSPATH'] = ':'.join(str(ROOT/p) for p in ('', 'kernel', 'selfhost', 'selfhost/be'))
os.environ['HSROOT'] = str(ROOT)
FORMS = {
    '"': [10, 10, 10, 0, 0, 0, 0], '#': [10, 10, 31, 10, 31, 10, 10],
    '$': [4, 15, 20, 14, 5, 30, 4], '%': [24, 25, 2, 4, 8, 19, 3],
    '&': [12, 18, 20, 8, 21, 18, 13], "'": [4, 4, 8, 0, 0, 0, 0],
    '*': [0, 4, 21, 14, 21, 4, 0], ';': [0, 6, 6, 0, 6, 4, 8],
    '@': [14, 17, 23, 21, 23, 16, 14], '\\': [16, 8, 8, 4, 2, 2, 1],
    '^': [4, 10, 17, 0, 0, 0, 0], '`': [8, 4, 2, 0, 0, 0, 0],
    '{': [3, 4, 4, 8, 4, 4, 3], '|': [4, 4, 4, 4, 4, 4, 4],
    '}': [24, 4, 4, 2, 4, 4, 24], '~': [0, 0, 13, 22, 0, 0, 0],
    # already in std.font: must stay exactly as they were
    'A': [14, 17, 17, 31, 17, 17, 17], '/': [1, 2, 2, 4, 8, 8, 16], '?': [14, 17, 1, 2, 4, 0, 4],
}
TEXT = '"#$%&\'*;@\\^`{|}~A/?'
COLOR = 0x125690
w, h = 6 * len(TEXT) + 4, 11
bpp = 4; channels = [2, 1, 0]; pitch = w * bpp + 7; size = pitch * h + 32
lines = ['import kfont', 'def address(text):', '  unsafe:', '    return as_int(as_ptr(text)) + 16',
         'def make(size):', '  unsafe:', '    return as_int(alloc(size))', 'def put(p, value):', '  unsafe:',
         '    store8(as_ptr(p), value)', 'def get(p):', '  unsafe:', '    return load8(as_ptr(p))',
         f'p = make({size})', f'for i in range({size}):', '  put(p + i, 90)',
         f'f = [p + 16, {pitch}, {w}, {h}, {bpp}, 2, 1, 0]', f'kfont.fill(f, 0, 0, {w}, {h}, 7)',
         f'kfont.draw_bytes(f, 2, 2, address({json.dumps(TEXT)}), {len(TEXT)}, {COLOR}, 1)',
         'out = []', f'for i in range({size}):', '  append(out, get(p + i))', 'print out', 'print "KFONT DONE"']
want = [90] * size
def pixel(x, y, color):
    for channel, shift in zip(channels, [16, 8, 0]): want[16 + y * pitch + x * bpp + channel] = (color >> shift) & 255
for y in range(h):
    for x in range(w): pixel(x, y, 7)
cx = 2
for ch in TEXT:
    for row, bits in enumerate(FORMS[ch]):
        for col in range(5):
            if bits & (1 << (4 - col)): pixel(cx + col, 2 + row, COLOR)
    cx += 6
with tempfile.TemporaryDirectory() as temp:
    d = Path(temp); source = d/'source.holy'; source.write_text('\n'.join(lines) + '\n'); image = d/'image'
    with contextlib.redirect_stdout(io.StringIO()): rc = build_xkernel(str(source), str(image))
    assert not rc
    serial = d/'serial'
    p = ql.launch(['-kernel', str(image), '-serial', 'file:'+str(serial), '-display', 'none', '-monitor', 'none', '-nic', 'none'],
                  serial=serial, label=str(d/'kfont_ext'))
    try:
        end = time.monotonic() + 30; out = ''
        while time.monotonic() < end:
            out = serial.read_text(errors='replace') if serial.exists() else ''
            if 'KFONT DONE\n' in out: break
            if p.poll() is not None: p.alive(out)
            time.sleep(.1)
    finally: p.stop()
    got = json.loads(out.splitlines()[0])
    bad = [(i, got[i], want[i]) for i in range(size) if got[i] != want[i]]
    assert not bad and out == str(want) + '\nKFONT DONE\n', (len(bad), bad[:8], out[-80:])
    if os.environ.get('HS_KFONT_EXT_IMAGE'):
        sys.path.insert(0, str(ROOT))
        from PIL import Image
        im = Image.new('RGB', (w, h))
        im.putdata([tuple(got[16 + y * pitch + x * bpp + c] for c in channels) for y in range(h) for x in range(w)])
        im.resize((w * 8, h * 8), Image.Resampling.NEAREST).save(os.environ['HS_KFONT_EXT_IMAGE'])
print(f'1/1 kernel console font draws {len(FORMS) - 3} extra ASCII symbols exactly and keeps A / ? unchanged (native image, QEMU pixels)')
