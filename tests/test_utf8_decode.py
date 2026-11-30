#!/usr/bin/env python3
"""utf8_decode: CPython-exact UTF-8 decode on interp/native/x64/AST (C17).

Spec: docs/string-semantics.md. The oracle is CPython's
bytes.decode("utf-8", errors=mode): replace-mode stdout is compared
byte-exact, strict-mode stderr must carry the exact
"utf8_decode: <reason> at byte <offset>" CPython would imply, on every
route. Corpus covers all planes, overlongs, surrogates, truncation and
maximal-subpart boundaries.
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import x64gen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HS = os.path.join(ROOT, "hs.py")
INTERP = os.path.join(ROOT, "interp.py")

# (name, corpus bytes) - decoded with errors="replace", stdout compared
# byte-exact against CPython's output.
CORPUS = [
    ("ascii", b"hello"),
    ("empty", b""),
    ("thai", "สวัสดีครับ".encode("utf-8")),
    ("latin1_supp", "é".encode("utf-8")),
    ("emoji4", "😀🙂".encode("utf-8")),
    ("invalid_start_ff", b"\xff"),
    ("invalid_start_cont", b"\x80\x80"),
    ("trunc2", b"\xc3"),
    ("trunc3_mid", b"\xe0\xa0"),
    ("trunc4_tail", b"\xf0\x9f\x99"),
    ("overlong2", b"\xc0\xaf"),
    ("overlong3", b"\xe0\x80\x80"),
    ("overlong4", b"\xf0\x80\x80\x80"),
    ("surrogate", b"\xed\xa0\x80"),
    ("surrogate_hi", b"\xed\xbf\xbf"),
    ("above_max", b"\xf4\x90\x80\x80"),
    ("cont_then_start", b"\xe2\x82\xac\xff"),
    ("prefix_resume", b"\xc3\x28"),
    ("maximal_subpart", b"\xf0\x90\x80A"),
    ("mixed", ("Aๆเอา😀".encode("utf-8") + b"\xc3\x28" + b"\xff"
               + b"\xe0\x80\x80" + b"\xed\xa0\x80" + b"\xf4\x90\x80\x80"
               + b"\xc2" + "ญ".encode("utf-8"))),
]

# (name, src suffix after the read, want_err_substr or callable oracle)
STRICT_CASES = [
    ("strict_start", b"0123456789abcdef0123456789abcdef\xffX"),
    ("strict_cont", b"\xc3\x28"),
    ("strict_trunc", b"\xc3"),
    ("strict_overlong", b"\xe0\x80\x80"),
]

BACKENDS = [("interp", None), ("native", None), ("x64", None), ("x64-ast", None)]

fails = 0
total = 0


def run_case(name, src, want_out, want_err, d):
    global fails, total
    p = os.path.join(d, name + ".holy")
    with open(p, "w") as f:
        f.write(src)
    for backend, _ in BACKENDS:
        total += 1
        if backend == "x64-ast":
            out = os.path.join(d, name + "-ast")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = x64gen.build_x64_ast(p, out)
            if rc != 0:
                ok = want_err is not None and want_err in err.getvalue()
                print(("ok  " if ok else "FAIL") + f" {name} [{backend}] build")
                if not ok:
                    print(f"  rc={rc} err={err.getvalue()!r}")
                    fails += 1
                continue
            cmd = [out]
        elif backend == "interp":
            cmd = [sys.executable, INTERP, p]
        else:
            cmd = [sys.executable, HS, "run", p, "--backend", backend]
        r = subprocess.run(cmd, capture_output=True, timeout=120)
        if want_err is not None:
            err = r.stderr.decode("utf-8", errors="replace")
            ok = r.returncode != 0 and want_err in err
        else:
            ok = r.returncode == 0 and r.stdout == want_out and not r.stderr
        print(("ok  " if ok else "FAIL") + f" {name} [{backend}]")
        if not ok:
            fails += 1
            print(f"  rc={r.returncode} out={r.stdout!r} "
                  f"err={r.stderr[-200:]!r}")


with tempfile.TemporaryDirectory() as d:
    # replace-mode differential corpus, plus a Str pass-through check
    for name, data in CORPUS:
        binp = os.path.join(d, name + ".bin")
        with open(binp, "wb") as f:
            f.write(data)
        want = data.decode("utf-8", errors="replace").encode("utf-8") + b"\n"
        src = (f'b = read_bytes("{binp}")\n'
               f's = utf8_decode(b)\n'
               f'print(s)\n'
               f'print(utf8_decode("ok"))\n')
        run_case(name, src, want + b"ok\n", None, d)

    # strict mode: exact CPython reason and offset on every route
    for name, data in STRICT_CASES:
        binp = os.path.join(d, name + ".bin")
        with open(binp, "wb") as f:
            f.write(data)
        try:
            data.decode("utf-8", errors="strict")
            raise AssertionError("corpus case decodes clean")
        except UnicodeDecodeError as e:
            want_err = f"utf8_decode: {e.reason} at byte {e.start}"
        src = (f'b = read_bytes("{binp}")\n'
               f'print(utf8_decode(b, "strict"))\n')
        run_case(name, src, None, want_err, d)

    # error surface
    binp = os.path.join(d, "err.bin")
    with open(binp, "wb") as f:
        f.write(b"ab")
    ERRORS = [
        ("bad_mode", f'b = read_bytes("{binp}")\nprint(utf8_decode(b, "x"))\n',
         'utf8_decode mode must be "replace" or "strict"'),
        ("mode_null", f'b = read_bytes("{binp}")\nprint(utf8_decode(b, null))\n',
         "utf8_decode wants utf8_decode(bytes, mode)"),
        ("mode_int", f'b = read_bytes("{binp}")\nprint(utf8_decode(b, 1))\n',
         "utf8_decode wants utf8_decode(bytes, mode)"),
        ("type_int", "print(utf8_decode(5))\n",
         "utf8_decode wants utf8_decode(bytes)"),
        ("arity0", "print(utf8_decode())\n",
         "utf8_decode wants utf8_decode(bytes)"),
        ("arity3", f'b = read_bytes("{binp}")\nprint(utf8_decode(b, "strict", 1))\n',
         "utf8_decode wants utf8_decode(bytes)"),
    ]
    for name, src, want_err in ERRORS:
        run_case(name, src, None, want_err, d)

    # user definitions shadow the builtin on every route
    run_case("shadow",
             'def utf8_decode(x):\n  return 42\nprint(utf8_decode(0))\n',
             b"42\n", None, d)

print(f"{total - fails}/{total} passed")
sys.exit(1 if fails else 0)
