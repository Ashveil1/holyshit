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

Routes gated here: reference interp, ir-x64, ast-x64, seed-native,
hs-interpreter, and gcc-native when the gc toolchain is available (6/6, else
5/5 with --skip-gcc or no gc.h).

Two engines had this bug and both are gated now. The gcc route popped the try
frames before evaluating the return expression. The self-hosted IR interpreter
lost the handler the other way round: unwind() walked the lexical parent chain
and popped a handler pushed by a dynamic caller, so a raise inside a callee
went past the caller's try. tests/fixtures/try_return_min.holy is the
one-frame-down repro of the second one.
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

    for label, src in (("seed-native", SRC), ("hs-interpreter", ROOT / "selfhost/be/irinterp_run.holy")):
        image = d / label
        r = subprocess.run(runner + [str(ROOT / "bootstrap/hs-hosted-x86_64"), str(src), str(image)],
                           env=env, capture_output=True, text=True, timeout=600)
        assert r.returncode == 0 and image.exists(), (label, r.stdout[-500:], r.stderr[-500:])
        cmd = runner + [str(image)]
        if label == "hs-interpreter":
            cmd.append(str(SRC))
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=600)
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
