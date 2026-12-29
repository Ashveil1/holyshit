#!/usr/bin/env python3
"""Write a listing of the code x64gen emits for a program.

    python3 scripts/asm-listing.py prog.holy /tmp/prog.asm

One line per assembler call, with the byte offset it landed at, plus a comment at
each function boundary naming the function and the file it came from. A call
target is a generated label, so the comment is what makes the listing readable:

    grep -n "function js_encode" /tmp/prog.asm

This lives here rather than inside x64.py because the emitter is translated to
the hs compiler: every method of x64.py, x64gen.py and irx64.py has to be
something the py-to-hs parser can read, and it rejects *args/**kwargs. A generic
forwarding wrapper needs both. Python can express it, so the wrapper lives in
Python and wraps the class the compiler uses.

Nothing here changes what is emitted: the wrapper calls the real method and then
records it, and the image built through this script is byte-identical to one
built without it (tests/test_asm_listing.py asserts that).
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def brief(value, limit=48):
    text = repr(value)
    if len(text) > limit:
        return text[:limit - 3] + "..."
    return text


def trace_class(cls, out):
    """Record every public call on `cls` as one line of the listing."""
    # the emitter's own notes (function boundaries) are comments, not calls
    setattr(cls, "comment", lambda self, text: out.write("%08x  ; %s\n" % (len(self.code), text)))
    skip = {"pos", "comment"}  # the wrapper reads the offset itself; comment is added below
    for name in sorted(dir(cls)):
        if name.startswith("_") or name in skip:
            continue
        fn = getattr(cls, name)
        if not callable(fn):
            continue

        def make(name, fn):
            def wrapper(self, *args, **kwargs):
                result = fn(self, *args, **kwargs)
                shown = [brief(a) for a in args] + ["%s=%s" % (k, brief(v)) for k, v in kwargs.items()]
                out.write("%08x  %s(%s)\n" % (len(self.code), name, ", ".join(shown)))
                return result
            return wrapper

        setattr(cls, name, make(name, fn))


def main(argv):
    if len(argv) != 3:
        print("usage: asm-listing.py <program.holy> <out.asm>", file=sys.stderr)
        return 2
    prog, out_path = argv[1], argv[2]
    import x64gen

    with open(out_path, "w", buffering=1) as out:
        trace_class(x64gen.Asm, out)
        # the emitter is asked for its own name for each function as it starts
        # one; that is what makes a call target readable
        original = x64gen.Gen.cs_push

        def cs_push(self, name, fname):
            self.a.comment("function " + str(name) + " in " + str(fname))
            return original(self, name, fname)

        x64gen.Gen.cs_push = cs_push
        image = out_path + ".bin"
        rc = x64gen.build_x64(prog, image)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
