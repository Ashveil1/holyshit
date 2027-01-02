#!/usr/bin/env python3
"""The launch helper says what went wrong, and fails when a tool is missing (B62).

This suite tests the helper rather than a boot. Four shapes of failure have to
read differently, because they mean different things:

  died at launch     QEMU exited before the guest wrote a byte - a launch
                     failure, and the reason is in stderr
  partial boot       QEMU wrote some serial and then exited - a boot that went
                     wrong, where the serial log is the evidence
  silent             QEMU ran and never wrote - the guest never got there
  missing tool       nothing can start at all, and in CI that must fail rather
                     than skip

A fake QEMU stands in for the real one, so this runs anywhere and costs a
second. The helper is the thing under test: every suite's failure message is
now produced by it, so it gets its own gate rather than being trusted.
"""
import ast, os, stat, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import qemu_launch as ql

FAKE = '''#!/usr/bin/env python3
import os, sys, time
mode = os.environ.get("FAKE_MODE", "ok")
serial = None
for i, a in enumerate(sys.argv):
    if a == "-serial" and i + 1 < len(sys.argv) and sys.argv[i + 1].startswith("file:"):
        serial = sys.argv[i + 1][5:]
def write(s):
    if serial:
        open(serial, "a").write(s)
if mode == "die":
    sys.stderr.write("fake: cannot find bios-256k.bin\\n")
    sys.exit(1)
if mode == "silent":
    time.sleep(30)
if mode == "partial":
    write("booting...\\n")
    time.sleep(0.3)
    sys.stderr.write("fake: accel init failed\\n")
    sys.exit(3)
write("shell start\\n")
time.sleep(30)
'''


def run_case(d, mode, fn):
    os.environ['FAKE_MODE'] = mode
    try:
        return fn()
    finally:
        os.environ.pop('FAKE_MODE', None)


def _head(node):
    """What a list starts with, when that is a name or the binary itself."""
    e = node.elts[0]
    if isinstance(e, ast.Name):
        return e.id
    if isinstance(e, ast.Call) and getattr(e.func, 'attr', '') == 'binary':
        return 'ql.binary()'
    return None


def doubled_binary(paths):
    """launch() calls whose first argument is the binary, as file:line.

    launch() prepends the binary, so a call that passes it again hands QEMU its
    own path as a disk image. That is a mistake in the diff which a boot reports
    as something else entirely - a permissions error on CI, a bogus tiny disk on
    a box where the path happens to be readable - so the invariant is checked
    statically over every call site instead of being left to whichever boot
    happens to touch the wrong device."""
    bad = []
    for path in paths:
        tree = ast.parse(Path(path).read_text())
        heads = {}
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.List) and n.value.elts:
                head = _head(n.value)
                if head:
                    for target in n.targets:
                        if isinstance(target, ast.Name):
                            heads[target.id] = head
        for n in ast.walk(tree):
            fn = n.func if isinstance(n, ast.Call) else None
            if not (isinstance(fn, ast.Attribute) and fn.attr == 'launch'
                    and isinstance(fn.value, ast.Name) and fn.value.id == 'ql'):
                continue
            if not n.args:
                continue
            a = n.args[0]
            head = (_head(a) if isinstance(a, ast.List)
                    else a.id if isinstance(a, ast.Name) else None)
            if head in ('qemu', 'QEMU', 'ql.binary()'):
                bad.append('%s:%d' % (Path(path).name, n.lineno))
            elif isinstance(a, ast.Name) and heads.get(a.id) in ('qemu', 'QEMU'):
                bad.append('%s:%d (%s)' % (Path(path).name, n.lineno, a.id))
    return bad


def main():
    checks = 0
    # The cases below are about behaviour *given* an environment, so they set
    # that environment instead of inheriting one. full and full-suites run with
    # HS_CI=1, and the first gate of this unit went red there because the
    # "outside CI it skips" case inherited it and saw a failure instead.
    saved = {k: v for k, v in os.environ.items()
             if k == 'HS_CI' or k.startswith('HS_REQUIRE_')}
    for k in saved:
        os.environ.pop(k, None)
    with tempfile.TemporaryDirectory(prefix='qemulaunch-') as t:
        d = Path(t)
        fake = d/'fake-qemu'
        fake.write_text(FAKE)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        os.environ['HS_TEST_QEMU'] = str(fake)
        try:
            serial = d/'serial'
            args = ['-m', '64M', '-display', 'none', '-serial', 'file:'+str(serial)]

            # 1. died at launch: the reason is the stderr tail, and the command
            #    is quoted so the reader does not have to reconstruct it
            def died():
                r = ql.launch(args, serial=serial, label=str(d/'die'))
                try:
                    r.wait_for(lambda s: 'shell start' in s, 'boot', timeout=5)
                except AssertionError as e:
                    msg = str(e)
                    assert 'exited before the guest wrote anything' in msg, msg
                    assert 'exit: 1' in msg, msg
                    assert 'fake: cannot find bios-256k.bin' in msg, msg
                    assert 'command: ' in msg and str(fake) in msg, msg
                    return True
                finally:
                    r.stop()
                return False
            assert run_case(d, 'die', died), 'a launch failure was not reported as one'
            checks += 1

            # 2. partial boot: serial exists, so this must read as a boot that
            #    went wrong rather than as a launch failure
            def partial():
                r = ql.launch(args, serial=serial, label=str(d/'partial'))
                try:
                    r.wait_for(lambda s: 'shell start' in s, 'boot', timeout=5)
                except AssertionError as e:
                    msg = str(e)
                    assert 'exited after the guest wrote' in msg, msg
                    assert 'exit: 3' in msg, msg
                    assert 'booting...' in msg, msg
                    assert 'accel init failed' in msg, msg
                    return True
                finally:
                    r.stop()
                return False
            assert run_case(d, 'partial', partial), 'a partial boot was misreported'
            checks += 1

            # 3. silent: still running, nothing written - a timeout, not a death
            def silent():
                r = ql.launch(args, serial=serial, label=str(d/'silent'))
                try:
                    r.wait_for(lambda s: 'shell start' in s, 'boot', timeout=1)
                except AssertionError as e:
                    msg = str(e)
                    assert 'timed out' in msg, msg
                    assert 'still running' in msg, msg
                    return True
                finally:
                    r.stop()
                return False
            assert run_case(d, 'silent', silent), 'a silent run was misreported'
            checks += 1

            # 4. success: the helper gets out of the way and returns the log
            def ok():
                r = ql.launch(args, serial=serial, label=str(d/'ok'))
                try:
                    text = r.wait_for(lambda s: 'shell start' in s, 'boot', timeout=10)
                    assert 'shell start' in text, text
                    # the arguments are passed through untouched
                    assert r.args[1:] == args, (r.args, args)
                    return True
                finally:
                    r.stop()
            assert run_case(d, 'ok', ok), 'a healthy boot was not reported'
            checks += 1

            # 5. a missing tool is named, and in CI it fails instead of skipping
            os.environ['HS_TEST_QEMU'] = str(d/'no-such-qemu')
            try:
                assert ql.missing() == ['qemu-system-x86_64'], ql.missing()
                try:
                    ql.skip_or_fail('suite')
                    raise AssertionError('a missing QEMU skipped outside CI')
                except SystemExit as e:
                    assert e.code == 0, e.code
                os.environ['HS_CI'] = '1'
                try:
                    ql.skip_or_fail('suite')
                    raise AssertionError('a missing QEMU did not fail in CI')
                except SystemExit as e:
                    assert isinstance(e.code, str) and e.code.startswith('FAIL'), e.code
                    assert 'qemu-system-x86_64' in e.code, e.code
                finally:
                    os.environ.pop('HS_CI', None)
            finally:
                os.environ['HS_TEST_QEMU'] = str(fake)
            checks += 1

            # 5b. passing the binary twice is named as such, not left to QEMU
            #     to report as "Permission denied" on its own path
            try:
                ql.launch([str(fake), '-m', '64M'], serial=d/'s', label=str(d/'twice'))
                raise AssertionError('a doubled binary was accepted')
            except AssertionError as e:
                assert 'takes the arguments after the binary' in str(e), e
                assert 'args[1:]' in str(e), e
            checks += 1

            # 6. HS_REQUIRE_* keeps working for the steps that set it
            os.environ['HS_TEST_QEMU'] = str(d/'no-such-qemu')
            try:
                os.environ['HS_REQUIRE_GUI'] = '1'
                try:
                    assert ql.required() is True
                    try:
                        ql.skip_or_fail('suite')
                        raise AssertionError('HS_REQUIRE_GUI did not fail the skip')
                    except SystemExit as e:
                        assert isinstance(e.code, str) and e.code.startswith('FAIL'), e.code
                finally:
                    os.environ.pop('HS_REQUIRE_GUI', None)
                assert ql.required() is False
            finally:
                os.environ['HS_TEST_QEMU'] = str(fake)
            checks += 1

            # 7. a suite that requires QEMU never lands in the quick job.
            # full and full-suites set HS_CI, so a missing tool fails there.
            # quick installs qemu-system-x86 and asserts it on PATH, so a suite
            # that requires QEMU at module level would not skip in quick - it
            # would boot, on every pull request, which is the budget quick
            # exists to protect. Such a suite belongs in QUICK_SKIP, where
            # run_all skips it by name with a visible reason.
            here = Path(__file__).resolve().parent
            run_all = (here/'run_all.py').read_text()
            quick = run_all.split('QUICK_SKIP = (', 1)[1].split(')', 1)[0]
            quick_skip = set(__import__('re').findall(r'"([^"]+\.py)"', quick))
            assert quick_skip, 'could not read QUICK_SKIP from run_all.py'
            # QUICK_QEMU is the deliberate exception: a cheap QEMU suite that
            # runs in the every-PR gate on purpose, because a suite that no
            # pull request runs is a suite that is already broken. The two
            # lists must not overlap - a name in both is a contradiction, not
            # a preference.
            cheap = run_all.split('QUICK_QEMU = (', 1)[1].split(')', 1)[0]
            quick_qemu = set(__import__('re').findall(r'"([^"]+\.py)"', cheap))
            both = quick_skip & quick_qemu
            assert not both, ('in both QUICK_SKIP and QUICK_QEMU: %s'
                              % ', '.join(sorted(both)))
            ci = (here.parent/'.github/workflows/ci.yml').read_text()
            jobs = __import__('re').split(r'\n  (?=[a-z][a-z-]*:\n)', ci)
            def job_env(name):
                block = [j for j in jobs if j.startswith(name + ':')]
                assert block, 'no %s job in ci.yml' % name
                return block[0]
            for job in ('full', 'full-suites'):
                assert "HS_CI: '1'" in job_env(job), (
                    '%s must set HS_CI=1, or a suite that cannot find a tool '
                    'skips there instead of failing' % job)
            # A suite that requires QEMU cannot run in quick at all, so it
            # belongs in QUICK_SKIP. A suite whose QEMU part is one optional
            # gate may stay: it keeps its other gates and skip_gate names the
            # missing tool instead of exiting 0 mid-suite.
            import ast
            offenders = []
            for f in sorted(here.glob('test_*.py')):
                if (f.name == 'test_qemu_launch.py' or f.name in quick_skip
                        or f.name in quick_qemu):
                    continue
                tree = ast.parse(f.read_text())
                if not any(isinstance(n, (ast.Import, ast.ImportFrom)) and
                           'qemu_launch' in ast.dump(n) for n in ast.walk(tree)):
                    continue
                for n in tree.body:
                    if (isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
                            and 'skip_or_fail' in ast.dump(n.value.func)):
                        offenders.append(f.name)
            assert not offenders, (
                'these suites require QEMU at module level (ql.skip_or_fail) but '
                'are in neither QUICK_SKIP nor QUICK_QEMU, so the every-PR gate '
                'either skips them or boots them by accident: %s'
                % ', '.join(offenders))
            checks += 1

            # 8. no launch() call passes the binary as its first argument.
            # This is the invariant the first gate of this unit broke: three
            # call sites handed launch() their whole argv, and QEMU answered by
            # opening itself as a disk image. Checked over the tree, and the
            # detector is checked against a planted mistake so it cannot pass by
            # finding nothing.
            offenders = doubled_binary([f for f in here.glob('test_*.py')
                                        if f.name != 'test_qemu_launch.py'])
            assert not offenders, (
                'these launch() calls pass the binary as an argument too, so '
                'QEMU opens its own path as a disk image: %s' % ', '.join(offenders))
            probe = Path(t)/'probe.py'
            probe.write_text(
                'import qemu_launch as ql\n'
                'qemu = ql.binary()\n'
                'args = [qemu, "-kernel", "k"]\n'
                'ql.launch(args)\n'
                'ql.launch([qemu, "-kernel", "k"])\n'
                'ql.launch(args[1:])\n')
            found = doubled_binary([probe])
            assert len(found) == 2 and all('probe.py' in f for f in found), found
            checks += 1
        finally:
            os.environ.pop('HS_TEST_QEMU', None)
            os.environ.update(saved)
    print(f'{checks}/{checks} launch helper gates')
    return 0


if __name__ == '__main__':
    sys.exit(main())
