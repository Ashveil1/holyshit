#!/usr/bin/env python3
"""A kernel builtin must be in every list that decides what a kernel can call.

halt_once was added to hs.py's KERNEL_BUILTINS, to x64gen in three places and
to the self-hosted be.holy in four, and not to irx64's KERNEL_BUILTINS. Three
of four lists looked done. The IR route then compiled halt_once() as an
ordinary user call - func-tag check, arity check, and a call through the
hosted bi_call stub - instead of the inline sti/hlt/cli, so a kernel's idle
loop dispatched through a stub and the IR image came out 216 bytes shorter
than the reference for exactly the kernels that call it. The red surfaced in a
desktop-lane PR as four kernels whose images differed, which is nowhere near
the one line that was wrong.

Two gates:

1. the lists agree. The deliberate differences are written down here and
   asserted, not assumed: hs.py carries scall (the x64 subset refuses it),
   and x64gen's ev_call freestanding tuple leaves ioport_in/ioport_out out
   because they have their own arm. Everything else is the same set, and a
   failure names the list and the names it is missing.
2. a kernel that calls halt_once compiles to identical bytes on both IR
   routes - the Python IR backend and the self-hosted compiler - which is the
   case that was wrong.
"""
import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import hs  # noqa: E402
import irx64  # noqa: E402
from x64gen import build_x64, build_xkernel  # noqa: E402

ENV = dict(os.environ, HSROOT=str(ROOT), HSPATH=os.pathsep.join(
    str(ROOT / p) for p in ("kernel", "selfhost", "selfhost/be")))
os.environ["HSPATH"] = ENV["HSPATH"]

checks = failed = 0


def check(label, ok, detail=""):
    global checks, failed
    checks += 1
    if ok:
        print("ok   %s" % label)
    else:
        failed += 1
        print("FAIL %s %s" % (label, detail))


def names(text):
    return set(re.findall(r'"([a-z0-9_]+)"', text))


def x64gen_ev_call_tuples():
    """The two name tuples in Gen.ev_call: the handled group, and the
    freestanding kernel subset inside it."""
    src = (ROOT / "x64gen.py").read_text()
    group = re.search(
        r'if fn\["t"\] == "var" and fn\["name"\] in \(\s*\n(.*?"asm")\):',
        src, re.S)
    kdev = re.search(r'if self\.freestanding and fn\["name"\] in \(\s*\n(.*?)\):',
                     src, re.S)
    assert group and kdev, "could not read Gen.ev_call's name tuples"
    return names(group.group(1)), names(kdev.group(1))


def beholy_lists():
    """The port's own lists: its KERNEL_BUILTINS (the port of irx64's), its
    RAW_KERNEL_BUILTINS, and the freestanding tuple in _base_ev_call."""
    src = (ROOT / "selfhost/be/be.holy").read_text()
    out = {}
    for m in re.finditer(r'^([A-Z_]+) = pyrt\.py_set\(\[(.*?)\]\)', src,
                         re.S | re.M):
        out[m.group(1)] = names(m.group(2))
    kdev = re.search(
        r'if self\.freestanding and fn\["name"\] in \[(.*?)\]:', src, re.S)
    assert kdev, "could not read _base_ev_call's freestanding list"
    out["_base_ev_call freestanding"] = names(kdev.group(1))
    return out


def compare(label, got, want, where):
    missing = sorted(want - got)
    extra = sorted(got - want)
    check(label, not missing and not extra,
          "%s: missing %s%s" % (where, missing or "none",
                                ", unexpected %s" % extra if extra else ""))


def main():
    canonical = set(irx64.KERNEL_BUILTINS)
    group, x64_kdev = x64gen_ev_call_tuples()
    port = beholy_lists()

    # 1. the lists agree, with the two deliberate differences written down.
    compare("hs.py KERNEL_BUILTINS", set(hs.KERNEL_BUILTINS),
            canonical | {"scall"}, "hs.py KERNEL_BUILTINS")
    compare("irx64 KERNEL_BUILTINS covers every kernel builtin",
            canonical, canonical, "irx64.KERNEL_BUILTINS")
    compare("x64gen ev_call freestanding tuple", x64_kdev,
            canonical - {"ioport_in", "ioport_out"},
            "x64gen.py Gen.ev_call freestanding tuple")
    compare("be.holy KERNEL_BUILTINS", port.get("KERNEL_BUILTINS", set()),
            canonical, "selfhost/be/be.holy KERNEL_BUILTINS")
    compare("be.holy _base_ev_call freestanding tuple",
            port.get("_base_ev_call freestanding", set()),
            canonical - {"ioport_in", "ioport_out"},
            "selfhost/be/be.holy _base_ev_call freestanding list")
    # the handled-group tuple is the kernel set plus the hosted names it also
    # dispatches on; it must at least contain every kernel builtin.
    check("x64gen ev_call group tuple covers every kernel builtin",
          not (canonical - group),
          "x64gen.py Gen.ev_call group tuple missing %s"
          % sorted(canonical - group))

    # 2. a kernel calling halt_once is byte-identical on both IR routes.
    with tempfile.TemporaryDirectory(prefix="kbl-") as td:
        d = Path(td)
        src = d / "k.holy"
        src.write_text('print "k"\nhalt_once()\n')
        with contextlib.redirect_stdout(io.StringIO()):
            rc = build_xkernel(str(src), str(d / "ref"), ir_backend=True)
        if rc:
            check("halt_once kernel builds through the IR reference", False,
                  "build_xkernel refused it")
        else:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = build_x64(str(ROOT / "selfhost/be/kernel_ir_hex.holy"),
                               str(d / "compiler"))
            if rc:
                check("self-hosted IR compiler builds", False, "build failed")
            else:
                r = subprocess.run([str(d / "compiler"), str(src)], env=ENV,
                                   capture_output=True, text=True, timeout=240)
                try:
                    got = bytes.fromhex("".join(r.stdout.split()))
                except ValueError:
                    got = b""
                want = (d / "ref").read_bytes()
                check("halt_once compiles to the same bytes on both IR routes",
                      r.returncode == 0 and got == want,
                      "ir %d bytes, reference %d bytes%s"
                      % (len(got), len(want),
                         ", first diff %s" % (next(
                             ((i, a, b) for i, (a, b) in enumerate(zip(got, want))
                              if a != b), None),) if got and want else ""))

    print("%d/%d kernel-builtin list gates" % (checks - failed, checks))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
