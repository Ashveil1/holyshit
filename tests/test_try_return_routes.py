#!/usr/bin/env python3
"""A raise inside a return expression is caught by the enclosing try.

tests/fixtures/try_return_routes.holy returns calls inside try blocks:

    try: return json_str(json_load(p))
    except: return "caught"

On the gcc route (hs.py build -> C -> gcc) the frame was popped before the
return expression was evaluated, so a raise inside it went past every handler
and killed the process with exit 70. The interpreter and the IR routes evaluate
the value first and caught it, which is why the bug hid: the suite that found it
in the wild (tests/test_agent_state_import.py) builds its repl with hs.py build,
and nothing compared the routes on this shape.

The fixture also pins the ordering the same fix restores: the return value is
computed before the finally runs, so `order` prints ret-0, not ret-1.

Routes gated here: reference interp, ir-x64, ast-x64, seed-native, and
gcc-native when the gc toolchain is available (5/5, else 4/4 with --skip-gcc or
no gc.h).

One route is deliberately not gated: hs-interpreter (selfhost/be/irinterp_run.holy)
still loses the handler on this shape - `try: return boom() except: return
"caught"` dies with "error: boom" there. That is the same class of bug in a
different engine and is a separate unit; tests/fixtures/try_return_min.holy is
its repro, and this file should gain that route when it is fixed.
"""
import contextlib
import io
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

SRC = ROOT / "tests/fixtures/try_return_routes.holy"
env = dict(os.environ, HSROOT=str(ROOT),
           HSPATH=os.pathsep.join([str(ROOT), str(ROOT / "selfhost"), str(ROOT / "selfhost/be")]))
EXPECT = [
    "bad=caught",
    'good={"a": 1}',
    "outer=outer-caught",
    "order=ret-0",
]

outputs = {}
with tempfile.TemporaryDirectory(prefix="hs-trr-") as tmp:
    d = Path(tmp)

    r = subprocess.run([sys.executable, str(ROOT / "interp.py"), str(SRC)],
                       env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, (r.returncode, r.stderr[-500:])
    outputs["reference"] = r.stdout

    old = os.environ.get("HSPATH")
    os.environ["HSPATH"] = env["HSPATH"]
    try:
        runner = []
        if platform.machine() not in ("x86_64", "amd64"):
            q = shutil.which("qemu-x86_64")
            if not q:
                print("skip: qemu-x86_64 unavailable")
                raise SystemExit(0)
            runner = [q]
        for label, build in (("ir-x64", x64gen.build_x64), ("ast-x64", x64gen.build_x64_ast)):
            image = d / label
            with contextlib.redirect_stdout(io.StringIO()):
                rc = build(str(SRC), str(image))
            assert rc == 0 and image.exists(), label
            r = subprocess.run(runner + [str(image)], env=env, capture_output=True, text=True, timeout=300)
            assert r.returncode == 0, (label, r.returncode, r.stderr[-500:])
            outputs[label] = r.stdout
    finally:
        if old is None:
            os.environ.pop("HSPATH", None)
        else:
            os.environ["HSPATH"] = old

    for label, src in (("seed-native", SRC),):
        image = d / label
        r = subprocess.run(runner + [str(ROOT / "bootstrap/hs-hosted-x86_64"), str(src), str(image)],
                           env=env, capture_output=True, text=True, timeout=600)
        assert r.returncode == 0 and image.exists(), (label, r.stdout[-500:], r.stderr[-500:])
        r = subprocess.run(runner + [str(image)], env=env, capture_output=True, text=True, timeout=600)
        assert r.returncode == 0, (label, r.returncode, r.stderr[-500:])
        outputs[label] = r.stdout

    have_gcc = (shutil.which("gcc") and
                (os.path.exists("/usr/include/gc.h") or os.environ.get("CPATH")))
    if "--skip-gcc" not in sys.argv and have_gcc:
        r = subprocess.run([sys.executable, str(ROOT / "hs.py"), "build", str(SRC), "-o", str(d / "gcc-native")],
                           env=env, capture_output=True, text=True, timeout=600)
        assert r.returncode == 0, ("gcc-native build", r.returncode, r.stderr[-800:])
        r = subprocess.run([str(d / "gcc-native")], env=env, capture_output=True, text=True, timeout=300)
        # the bug this gates killed the process here with exit 70
        assert r.returncode == 0, ("gcc-native", r.returncode, (r.stdout + r.stderr)[-800:])
        outputs["gcc-native"] = r.stdout

for label, out in outputs.items():
    got = [ln for ln in out.splitlines() if ln.strip()]
    assert got == EXPECT, (label, got, EXPECT)
    print("ok try-return", label, flush=True)

n = len(outputs)
print(f"{n}/{n} try-return routes agree")
