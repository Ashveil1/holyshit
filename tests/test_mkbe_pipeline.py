#!/usr/bin/env python3
"""mkbe pipeline (C2.7): the whole be.holy regeneration is Python-free.

scripts/mkbe.sh translates, patches and formats using only the hosted seed
(no python3 anywhere in the script). This pins that running it leaves
selfhost/be/be.holy byte-identical, i.e. the checked-in backend matches the
current translator sources, and that the postport patch applies cleanly.

It also compiles the committed backend with the seed, because byte-identity is
not the property that matters: a be.holy can regenerate perfectly and still be
broken. That happened once - a duplicated method left the module uncompilable
while this suite, which only compared bytes, stayed green. The compile is the
command the arm64-port job runs, so a broken backend now fails here first.
"""
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BE = ROOT / "selfhost" / "be" / "be.holy"
REJ = ROOT / "selfhost" / "be" / "be.holy.rej"


def compiles():
    """Build the compiler from the committed backend, as arm64-port does."""
    with tempfile.TemporaryDirectory(prefix="mkbe-compile-") as t:
        exe = Path(t) / "compiler"
        env = dict(os.environ)
        env["HSROOT"] = str(ROOT)
        env["HSPATH"] = ":".join(str(ROOT / p) if p else str(ROOT)
                                 for p in ("", "kernel", "selfhost",
                                           "selfhost/be"))
        r = subprocess.run(
            [str(ROOT / "bootstrap" / "hs-hosted-x86_64"),
             str(ROOT / "selfhost" / "be" / "kernel_ir.holy"), str(exe)],
            capture_output=True, text=True, errors="replace", env=env)
        assert r.returncode == 0, (r.stdout + r.stderr)[-4000:]
        assert exe.exists(), "the compiler build produced no output"
        assert exe.stat().st_size > 1_000_000, (
            "the compiler build produced an implausibly small binary",
            exe.stat().st_size)


def main():
    before = BE.read_bytes()
    try:
        r = subprocess.run(["sh", "scripts/mkbe.sh"], cwd=ROOT,
                           capture_output=True, text=True, errors="replace")
        assert r.returncode == 0, r.stdout + r.stderr
        assert BE.read_bytes() == before, "mkbe.sh changed be.holy"
        assert not REJ.exists(), "postport patch left rejects"
    finally:
        BE.write_bytes(before)
        if REJ.exists():
            REJ.unlink()
    print("1/2 mkbe.sh regenerates be.holy byte-identically (Python-free)")
    compiles()
    print("2/2 the regenerated backend compiles into the seed-built compiler")


if __name__ == "__main__":
    main()
