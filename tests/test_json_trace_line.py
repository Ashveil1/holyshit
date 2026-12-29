#!/usr/bin/env python3
"""A trace from inside <json> reports the caller's line, not a garbage number.

json_str is a builtin whose encoder is the private <json> module, compiled into
the image. When an error is raised inside that module with its frames live, the
trace prints one line per frame and finishes with <main>. The <main> position
comes out of the call-site ring, which the callee's prologue fills from rsi, and
call_js_entry - the wrapper that calls into <json> - never put the caller's line
there. A one-line program reported:

  at <main> (j1.holy:4467647)

which is not a line number at all: it was whatever rsi happened to hold.

The program below still raises inside <json> on a build without the encoder's
key check, and stops doing so once json_str refuses a non-Str key before it
starts encoding. So the assertion is conditional in one direction only: if a
trace is printed at all, its <main> position has to be the line that made the
call. A route that prints no trace passes, because it has no position to get
wrong; a route that prints a wrong one fails.
"""
import io
import contextlib
import re
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import x64gen

env = dict(os.environ, HSROOT=str(ROOT), HSPATH=os.pathsep.join([
    str(ROOT), str(ROOT/'selfhost'), str(ROOT/'selfhost/be')]))

# The json_str call sits on line 3, after two statements, so a position of 0 or
# a huge number is unmistakable.
PROG = 'x = 1\ny = 2\nprint json_str({1: "a"})\n'
CALL_LINE = 3
MESSAGES = ('json_str needs Str keys', 'byte_len wants byte_len(s)')


def main_line(stderr):
    for line in stderr.splitlines():
        if 'at <main> (' in line:
            tail = line.rsplit(':', 1)[-1].rstrip(')')
            return int(tail)
    return None


def header_line(stderr):
    first = stderr.splitlines()[0] if stderr else ''
    m = re.match(r'^error: .* at line (\d+)$', first)
    return int(m.group(1)) if m else None


headers = {}


def check(label, r):
    assert r.returncode == 70, (label, r.returncode, r.stdout[-400:], r.stderr[-600:])
    assert any(m in r.stderr for m in MESSAGES), (label, r.stderr[-600:])
    headers[label] = header_line(r.stderr)
    line = main_line(r.stderr)
    if line is None:
        print('ok trace line', label, 'no <main> frame to check', flush=True)
        return
    assert line == CALL_LINE, (label, 'main frame line', line, r.stderr[-600:])
    print('ok trace line', label, 'main frame line', line, flush=True)


with tempfile.TemporaryDirectory(prefix='hs-traceline-') as tmp:
    d = Path(tmp)
    source = d/'line.holy'
    source.write_text(PROG, encoding='utf-8')
    runner = []
    if platform.machine() not in ('x86_64', 'amd64'):
        qemu = shutil.which('qemu-x86_64')
        if not qemu:
            print('skip hosted x86 path routes: qemu-x86_64 unavailable')
            raise SystemExit(0)
        runner = [qemu]
    old = os.environ.get('HSPATH')
    os.environ['HSPATH'] = env['HSPATH']
    try:
        for label, build in [('ir-x64', x64gen.build_x64), ('ast-x64', x64gen.build_x64_ast)]:
            image = d/label
            with contextlib.redirect_stdout(io.StringIO()):
                rc = build(str(source), str(image))
            assert rc == 0 and image.exists(), label
            check(label, subprocess.run(runner + [str(image)], env=env,
                                        capture_output=True, text=True, timeout=120))
    finally:
        if old is None: os.environ.pop('HSPATH', None)
        else: os.environ['HSPATH'] = old
# The two routes used to disagree here: the AST path printed the module's own
# line in the header ("at line 117" for a one-line program) where the IR path
# printed none. A position in runtime/json.holy is not the user's line, so the
# header carries none on either route and the frames name the module.
assert len(set(headers.values())) == 1, headers
print('2/2 trace-line routes; header line %r on both; <main> position is the caller line'
      % (list(headers.values())[0],))
