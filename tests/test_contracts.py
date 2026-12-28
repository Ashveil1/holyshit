#!/usr/bin/env python3
"""B61: contracts as runtime checks - requires / ensures on every route.

A clause is checked at the function boundary, and the failure message is the
instruction: function, clause kind, clause text, the values the clause read,
the file and the clause line. Every route must print the same line, because a
route that says something different is the bug this unit is meant to avoid.

Routes: reference interp, reference-ir, ir-x64, ast-x64, and gcc-native when
the gc toolchain can build (else 4/5 with --skip-gcc). gcc-native needs
libgc; a sandbox without it can link a stub libgc (GC_MALLOC -> calloc) to
exercise the lowering, but that is a local-only substitution and is not what
CI's real libgc covers.

Also asserted: the parse/check rules (no calls, no indexing, `result` only in
ensures, clause names must be parameters), the --json error shape, the
explain codes, fmt keeping the clauses, verify_module rejecting a malformed
contract op, and the LSP showing the clause at the definition and the call.
"""
import contextlib
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import fmt as _fmt
import interp
import ir
import x64gen

env = dict(os.environ, HSROOT=str(ROOT),
           HSPATH=os.pathsep.join([str(ROOT), str(ROOT / 'selfhost'),
                                   str(ROOT / 'selfhost/be')]))

# (name, source, stdout, last stderr line, rc)
CASES = [
    ('requires_false',
     'def f(a, b) requires a > 0:\n  return a + b\n\nprint f(2, 3)\nprint f(0, 1)\n',
     '5\n',
     'error: contract failed: f requires a > 0 (a=0) in prog.holy at line 1', 70),
    ('ensures_false',
     'def g(a) ensures result >= a:\n  return a - 1\n\nprint g(3)\n',
     '',
     'error: contract failed: g ensures result >= a (result=2, a=3) in prog.holy at line 1', 70),
    ('ensures_every_return',
     'def pick(n) ensures result > 0:\n  if n > 0:\n    return n\n  return -1\n\n'
     'print pick(5)\nprint pick(0)\n',
     '5\n',
     'error: contract failed: pick ensures result > 0 (result=-1) in prog.holy at line 1', 70),
    ('ensures_through_finally',
     'def w(a) ensures result > 0:\n  try:\n    return a\n  finally:\n'
     '    print "cleanup"\n\nprint w(2)\nprint w(0)\n',
     'cleanup\n2\ncleanup\n',
     'error: contract failed: w ensures result > 0 (result=0) in prog.holy at line 1', 70),
    ('both_hold',
     'def mean(t, n) requires n > 0 ensures result >= 0:\n  return t / n\n\n'
     'print mean(6, 3)\n',
     '2.0\n', '', 0),
    ('clause_cannot_evaluate',
     'def h(a) requires a > 0:\n  return a\n\nprint h("x")\n',
     '', 'error: cannot compare Str and Int at line 1', 70),
    ('ensures_null_result',
     'def noRet(a) ensures result > 0:\n  a = a + 1\n\nprint noRet(1)\n',
     '', 'error: cannot compare Null and Int at line 1', 70),
    # a value longer than the 80-character cut: every route must cut it the
    # same way, which is the whole point of building one message shape
    ('long_value_cut',
     'def f(a) requires a == "z":\n  return 1\nprint f("' + 'A' * 90 + '")\n',
     '',
     'error: contract failed: f requires a == "z" (a=' + 'A' * 80
     + ') in prog.holy at line 1', 70),
    ('catchable',
     'def f(a) requires a > 0:\n  return a\n\ntry:\n  print f(0)\n'
     'except:\n  print "caught"\nprint "after"\n',
     'caught\nafter\n', '', 0),
]

# parse / check errors: (name, source, message fragment, line)
BAD = [
    ('call_in_clause',
     'def f(a) requires len(a) > 0:\n  return a\n',
     "a requires clause cannot call 'len'", 1),
    ('index_in_clause',
     'def f(a) requires a[0] > 0:\n  return a\n',
     'a requires clause cannot use indexing', 1),
    ('result_in_requires',
     'def f(a) requires result > 0:\n  return a\n',
     "'result' is only available in an ensures clause", 1),
    ('body_sets_result',
     'def f(a) ensures result > 0:\n  result = a\n  return a\n',
     "the body assigns 'result'", 2),
    ('param_named_result',
     'def f(result) ensures result > 0:\n  return result\n',
     "'result' is reserved in a function with a contract", 1),
]

# hs check only (the runners do not re-enforce this one)
CHECK_ONLY = [
    ('clause_reads_global',
     'g = 3\ndef f(a) requires a > g:\n  return a\n',
     "requires clause reads 'g', which is not a parameter of 'f'", 2),
]


def run_routes(d, src_path, text):
    """One program on every hosted route -> {label: (rc, stdout, last line)}."""
    # B69: a route that runs the agent repl keeps its state in a state
    # directory; give it one inside this case's scratch directory.
    renv = dict(env, HS_AGENT_STATE_DIR=str(Path(tempfile.mkdtemp(dir=str(d)))))
    res = {}
    r = subprocess.run([sys.executable, str(ROOT / 'interp.py'), str(src_path)],
                       env=renv, capture_output=True, timeout=300)
    # The first line, not the last: an uncaught error now prints its call
    # chain after the message, so the message is the first line and the trace
    # is the tail (pinned route by route in tests/test_error_trace.py).
    res['reference'] = (r.returncode, r.stdout.decode(),
                        r.stderr.decode('utf8', 'replace').strip().splitlines()[0]
                        if r.stderr.strip() else '')

    old = os.environ.get('HSPATH')
    os.environ['HSPATH'] = renv['HSPATH']
    try:
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                ir.run_module(ir.build_module(interp.parse_program(text, path=str(src_path))),
                              str(d))
            res['reference-ir'] = (0, out.getvalue(), '')
        except interp.HSErr as e:
            res['reference-ir'] = (70, out.getvalue(), str(e))

        runner = []
        if platform.machine() not in ('x86_64', 'amd64'):
            q = shutil.which('qemu-x86_64')
            if not q:
                print('skip: qemu-x86_64 unavailable')
                raise SystemExit(0)
            runner = [q]
        for label, build in [('ir-x64', x64gen.build_x64),
                             ('ast-x64', x64gen.build_x64_ast)]:
            image = d / label
            with contextlib.redirect_stdout(io.StringIO()):
                rc = build(str(src_path), str(image))
            assert rc == 0 and image.exists(), label
            r = subprocess.run(runner + [str(image)], env=renv,
                               capture_output=True, timeout=300)
            res[label] = (r.returncode, r.stdout.decode(),
                          r.stderr.decode('utf8', 'replace').strip().splitlines()[0]
                          if r.stderr.strip() else '')
    finally:
        if old is None:
            os.environ.pop('HSPATH', None)
        else:
            os.environ['HSPATH'] = old
    return res


def gcc_route(d, src_path):
    import hs
    image = d / 'gcc-native'
    out = io.StringIO()
    err = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = hs.build(str(src_path), str(image))
    except Exception:
        return None
    if rc != 0 or not image.exists():
        return None
    r = subprocess.run([str(image)], env=env, capture_output=True, timeout=300)
    return (r.returncode, r.stdout.decode(),
            r.stderr.decode('utf8', 'replace').strip().splitlines()[0]
            if r.stderr.strip() else '')


def _mask_c_literals(text):
    """Spaces out the inside of C string and char literals, keeping offsets.

    A C compiler's own source is full of braces inside string literals, so a
    brace count that reads them as code reports the wrong function end.
    """
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in ('"', chr(39)):
            quote = ch
            i += 1
            while i < n:
                if text[i] == '\\':
                    out[i] = ' '
                    if i + 1 < n:
                        out[i + 1] = ' '
                    i += 2
                    continue
                if text[i] == quote:
                    break
                out[i] = ' '
                i += 1
        i += 1
    return ''.join(out)


def _function_count(c_text):
    """How many functions the native backend emitted."""
    import re
    return len(re.findall(r'^static Val \w+\([^)]*\) \{$',
                          _mask_c_literals(c_text), re.M))


def _functions_without_return(c_text):
    """Names of emitted functions whose last statement is not a return."""
    import re
    code = _mask_c_literals(c_text)
    missing = []
    for m in re.finditer(r'^static Val (\w+)\([^)]*\) \{$', code, re.M):
        i = m.end() - 1
        depth = 0
        for j in range(i, len(code)):
            if code[j] == '{':
                depth += 1
            elif code[j] == '}':
                depth -= 1
                if depth == 0:
                    break
        body = c_text[i + 1:j]
        tail = [ln.strip() for ln in body.splitlines()
                if ln.strip() and ln.strip() != '}']
        if not tail or not tail[-1].startswith('return'):
            missing.append(m.group(1))
    return missing


def main(argv):
    skip_gcc = '--skip-gcc' in argv
    d = Path(tempfile.mkdtemp(prefix='hscontracts'))
    fails = []

    for name, src, out_want, err_want, rc_want in CASES:
        p = d / f'{name}.holy'
        p.write_text(src)
        res = run_routes(d, p, src)
        if not skip_gcc:
            g = gcc_route(d, p)
            if g is not None:
                res['gcc-native'] = g
        err_want = err_want.replace('prog.holy', p.name)
        for label, got in res.items():
            want = (rc_want, out_want, err_want)
            if got != want:
                fails.append(f'{name} [{label}]: want {want!r}, got {got!r}')

    # parse errors: every route that parses must reject them the same way
    for name, src, frag, line in BAD:
        p = d / f'{name}.holy'
        p.write_text(src)
        try:
            interp.reset_parse_state()
            interp.parse_program(src, path=str(p))
            fails.append(f'{name}: interp accepted a bad clause')
        except interp.HSErr as e:
            if frag not in e.msg or e.line != line:
                fails.append(f'{name}: want {frag!r} at {line}, got {e.msg!r} at {e.line}')
        r = subprocess.run([sys.executable, str(ROOT / 'hs.py'), '--json', 'check', str(p)],
                           capture_output=True, text=True)
        if r.returncode != 1:
            fails.append(f'{name}: hs check accepted a bad clause')
        else:
            j = json.loads(r.stderr.strip().splitlines()[-1])
            if frag not in j['message'] or j['line'] != line:
                fails.append(f'{name}: json want {frag!r} at {line}, got {j}')

    for name, src, frag, line in CHECK_ONLY:
        p = d / f'{name}.holy'
        p.write_text(src)
        r = subprocess.run([sys.executable, str(ROOT / 'hs.py'), '--json', 'check', str(p)],
                           capture_output=True, text=True)
        if r.returncode != 1:
            fails.append(f'{name}: hs check accepted a clause reading a global')
        else:
            j = json.loads(r.stderr.strip().splitlines()[-1])
            if frag not in j['message'] or j['line'] != line:
                fails.append(f'{name}: json want {frag!r} at {line}, got {j}')

    # a good program must still check clean
    ok = d / 'ok.holy'
    ok.write_text('def f(a) requires a > 0 ensures result > 0:\n  return a\nprint f(1)\n')
    r = subprocess.run([sys.executable, str(ROOT / 'hs.py'), 'check', str(ok)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        fails.append(f'ok: hs check rejected a valid contract: {r.stderr.strip()}')

    # explain knows both codes
    for code, want in (('E013', 'contract failed'), ('E014', 'not a parameter')):
        r = subprocess.run([sys.executable, str(ROOT / 'hs.py'), 'explain', code],
                           capture_output=True, text=True)
        if want not in r.stdout:
            fails.append(f'explain {code}: {r.stdout.strip()[:200]}')

    # fmt keeps the clauses, twice (idempotent)
    src = ('def f(a, b) requires a > 0 and b > 0 ensures result >= a:\n'
           '  return a + b\n')
    once = _fmt.fmt_program(interp.parse_program(src, raw=True))
    twice = _fmt.fmt_program(interp.parse_program(once, raw=True))
    if 'requires a > 0 and b > 0' not in once or 'ensures result >= a' not in once:
        fails.append(f'fmt dropped a clause: {once!r}')
    if once != twice:
        fails.append(f'fmt not idempotent: {once!r} vs {twice!r}')

    # verify_module rejects a malformed contract op
    m = ir.build_module(interp.parse_program(
        'def f(a) requires a > 0:\n  return a\n', path='v.holy'))
    ins = [i for b in m['funcs']['f$L1']['blocks'] for i in b['instrs']
           if i['op'] == 'contract'][0]
    for field, value in (('kind', 'needs'), ('names', []), ('text', '')):
        bad = json.loads(json.dumps(m))
        b0 = [i for bl in bad['funcs']['f$L1']['blocks'] for i in bl['instrs']
              if i['op'] == 'contract'][0]
        b0[field] = value
        try:
            ir.verify_module(bad)
            fails.append(f'verify_module accepted contract with {field}={value!r}')
        except interp.HSErr:
            pass

    # A real program from the tree through the native route. Every case above
    # is a toy, and a native route that builds a toy proves the toy: when the
    # interpreter changed under the self-hosted C compiler, every toy still
    # built and agent/repl.holy came out with its module-level globals lost,
    # raising "unknown variable 'state'" four lines below the assignment that
    # defines it. One real program, built and run, is what closes that gap.
    if not skip_gcc:
        # The probe decides whether this machine has the native toolchain at
        # all. A toy that builds means the route works here, and then the real
        # program below must build and run too.
        probe = d / 'probe.holy'
        probe.write_text('print 1\n')
        if gcc_route(d, probe) is None:
            print('note: no native toolchain here, tree program skipped')
        else:
            repl = ROOT / 'agent' / 'repl.holy'
            exe = d / 'repl-native'
            r = subprocess.run([sys.executable, str(ROOT / 'hs.py'), 'build',
                                str(repl), '-o', str(exe)],
                               capture_output=True, text=True, timeout=900)
            if r.returncode != 0 or not exe.exists():
                fails.append('tree program: the native route builds a toy and '
                             'fails on agent/repl.holy: '
                             + r.stderr.strip()[-400:])
            else:
                r = subprocess.run([str(exe)], input='quit\n',
                                   capture_output=True, text=True, timeout=180)
                if r.returncode != 0:
                    fails.append('tree program: agent/repl.holy through the '
                                 'native route exited ' + str(r.returncode)
                                 + ': ' + r.stderr.strip()[-400:])
                elif 'holyshit agent' not in r.stdout:
                    fails.append('tree program: agent/repl.holy printed no '
                                 'banner: ' + r.stdout.strip()[:200])

    # The native backend must give every function a return. The contracts unit
    # routed every return through the ensures path, which returned early when a
    # function had no ensures clause, so the plain return vanished from the
    # generated C and the function fell off its end: the caller read whatever
    # the return register held. That is visible in the emitted C, so this check
    # needs no gcc and runs everywhere the suite runs.
    # The floors are not a claim about the corpus, they stop the invariant above
    # from passing over an empty set: a generator that emitted nothing would
    # satisfy "every function ends in a return" vacuously. 422 and 253 are what
    # these two programs emitted when the case was written; the floor sits below
    # that so ordinary codegen growth and shrinkage stay free, and the count is
    # printed every run so a real change is visible.
    import hs as _hs
    for src_name, floor in (('agent/repl.holy', 400), ('selfhost/cc.holy', 240)):
        text = (ROOT / src_name).read_text(encoding='utf-8')
        c_text = _hs.gen_c(text, src_name)
        emitted = _function_count(c_text)
        print(f'  {src_name}: {emitted} functions emitted (floor {floor})')
        if emitted < floor:
            fails.append(f'{src_name}: only {emitted} functions emitted, floor '
                         f'{floor}: the return invariant would be green over '
                         f'nothing')
        missing = _functions_without_return(c_text)
        if missing:
            fails.append(f'{src_name}: {len(missing)} function(s) fall off their '
                         f'end in the generated C, first: {missing[0]}')

    # LSP: hover on the def and signature help at the call show the clauses
    lsp = d / 'lsp.holy'
    lsp.write_text('def area(w, h) requires w > 0 ensures result >= w:\n'
                   '  return w * h\n\nprint area(2, 3)\n')
    r = subprocess.run([sys.executable, str(ROOT / 'scripts/lsp_client.py'),
                        '--hover', str(lsp), '1', '5'],
                       capture_output=True, text=True, timeout=120)
    if 'requires' not in r.stdout or 'w > 0' not in r.stdout:
        fails.append(f'hover: {r.stdout.strip()[:300]}')
    r = subprocess.run([sys.executable, str(ROOT / 'scripts/lsp_client.py'),
                        '--sig', str(lsp), '4', '12'],
                       capture_output=True, text=True, timeout=120)
    if 'requires' not in r.stdout or 'result >= w' not in r.stdout:
        fails.append(f'sig: {r.stdout.strip()[:300]}')

    for f in fails:
        print('FAIL ' + f)
    print(f"{'ok' if not fails else 'FAILED'}: contracts, "
          f"{len(CASES)} programs, {len(BAD)} parse errors, "
          f"{'gcc skipped' if skip_gcc else 'gcc included'}")
    return 0 if not fails else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
