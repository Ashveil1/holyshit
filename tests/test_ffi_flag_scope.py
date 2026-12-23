#!/usr/bin/env python3
"""One program's extern does not decide the next program's pointer safety.

interp.FFI_USED is a process-global. It is set the first time any program binds
an extern, and us_check reads it to allow an address outside the simulated
memory: with it set, `load8(as_ptr(<any mapped address>))` reads real process
memory, and with it clear the same program is refused with "unsafe: address out
of bounds".

So a process that interprets a program with extern and then one without ran the
second with the first one's permission - and the second program's own source
says nothing about externs. The differential harnesses, the JIT driver and the
LSP all run more than one program in a process, so this is not a corner.

The case runs four programs in this one process, in this order, and asserts on
what each prints:

  1. the probe, before any extern: refused, "address out of bounds";
  2. a program that binds an extern: prints 0.0. Checked first and on its own,
     because a case that only asserts the probe is refused would pass just as
     happily if the binding had quietly stopped working;
  3. the same probe again: still refused, and interp.FFI_USED is still clear;
  4. a program after that refusal: allocates inside the simulated memory, reads
     back what it stored, and does arithmetic - so a refusal cannot leave the
     parser or the builtins env in a state where the next program misbehaves.

The probe's address is a ctypes buffer in this process, so a leak shows as a
wrong value rather than as a crash: the case measures the permission, not the
consequences of using it.
"""
import contextlib
import ctypes
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import interp

REFUSED = "address out of bounds"

fails = 0
total = 0


def check(name, got, want):
    global fails, total
    total += 1
    if got == want:
        print("ok   %s" % name)
    else:
        fails += 1
        print("FAIL %s: got %r want %r" % (name, got, want))


def run(src):
    """One program, through the same three steps interp.main() takes."""
    interp.reset_parse_state()
    prog = interp.parse_program(src, path="<ffi-scope>")
    benv = interp.Env()
    for n, fn in interp.BUILTINS.items():
        benv.vars[n] = interp.HSBuiltin(n, fn)
    env = interp.Env(parent=benv, basedir=ROOT)
    env.gbase = env
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            interp.ex_body(prog, env)
        return ("ok", out.getvalue().strip())
    except interp.HSErr as e:
        return ("err", e.msg)


buf = ctypes.create_string_buffer(b"Z", 8)
probe = ("unsafe:\n  Ptr p = as_ptr(%d)\n  print load8(p)\n"
         % ctypes.addressof(buf))
extern_prog = 'extern from "m":\n  F64 sin(F64 x)\nprint sin(0.0)\n'
after = ("unsafe:\n  Ptr p = alloc(16)\n  store8(p, 65)\n  print load8(p)\n"
         "print 1 + 1\n")

# 1. before any extern in this process
check("the probe is refused before any extern runs",
      run(probe)[0], "err")
check("the refusal names the address check",
      REFUSED in run(probe)[1], True)

# 2. a program that binds an extern really binds it
check("the extern program runs", run(extern_prog), ("ok", "0.0"))

# 3. the same probe, after that program, in the same process
status, detail = run(probe)
check("the probe is still refused after another program used extern",
      status, "err")
check("and it is refused for the same reason",
      REFUSED in detail, True)
check("the flag is not left set", interp.FFI_USED, False)

# 4. the process is still usable after a refusal
check("a program after the refusal runs normally", run(after),
      ("ok", "65\n2"))

print("%d/%d ffi flag scope gates" % (total - fails, total))
sys.exit(1 if fails else 0)
