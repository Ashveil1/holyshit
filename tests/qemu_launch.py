"""One place where a suite starts QEMU, waits for it, and says what went wrong.

Every QEMU suite used to do this itself, and most of them did it in a way that
loses the reason: 25 suites sent QEMU's stderr to /dev/null, 17 more wrote it
to a file and never read it back, and 46 have a skip path that exits 0 when the
binary is missing. A launch failure then reads as "no output" or as a green
run, which is how a suite stops testing anything without anyone noticing.

This module owns three things and no assertions:
  * resolving the binary and the other tools a suite needs, and naming which
    one is missing rather than failing anonymously
  * starting the process and keeping its stderr where a failure can quote it
  * waiting for text in the serial log, and distinguishing "QEMU died before
    the guest wrote a byte" from "the guest ran and never said the thing"

Suites keep their own assertions. Nothing here decides whether a boot is
correct; it decides what a suite says when the boot never happened.

This file is not named test_*.py on purpose: tests/run_all.py discovers suites
by that glob, and this is not a suite.
"""
import os, shutil, subprocess, time
from pathlib import Path

TAIL = 20          # lines of stderr a failure quotes
POLL = 0.05        # seconds between serial reads


def binary():
    """The QEMU a suite should use: HS_TEST_QEMU, else the one on PATH.

    An HS_TEST_QEMU that names nothing counts as missing, so a typo in the
    environment surfaces as "qemu-system-x86_64 is not available" instead of
    as a Popen traceback from deep inside a suite."""
    override = os.environ.get('HS_TEST_QEMU')
    if override:
        return override if os.path.isfile(override) and os.access(override, os.X_OK) else None
    return shutil.which('qemu-system-x86_64')


def missing(need=('qemu',)):
    """Which of the tools a suite needs are absent, by name.

    A skip that does not say what is missing costs the next person the same
    search twice, and a CI image that drops a package should surface as one
    clear failure rather than thirty confusing ones."""
    out = []
    for tool in need:
        if tool == 'qemu':
            if not binary():
                out.append('qemu-system-x86_64')
            continue
        if tool == 'ovmf':
            if not (os.environ.get('HS_OVMF_CODE') or
                    Path('/usr/share/OVMF/OVMF_CODE.fd').is_file() or
                    Path('/usr/share/OVMF/OVMF_CODE_4M.fd').is_file() or
                    Path('/usr/share/ovmf/OVMF.fd').is_file()):
                out.append('OVMF firmware')
            continue
        if shutil.which(tool) is None:
            out.append(tool)
    return out


def required():
    """True when a missing tool must fail the suite instead of skipping it.

    HS_CI is set once in the workflow, so every suite fails in CI when the
    toolchain is absent; the per-suite HS_REQUIRE_* flags keep working for the
    steps that already set them."""
    if os.environ.get('HS_CI') == '1':
        return True
    return any(k.startswith('HS_REQUIRE_') and v == '1'
               for k, v in os.environ.items())


def skip_or_fail(suite, need=('qemu',)):
    """Print the skip line and exit 0, or fail loudly when the tools are required."""
    gone = missing(need)
    if not gone:
        return
    msg = 'skip %s: missing %s' % (suite, ', '.join(gone))
    if required():
        raise SystemExit('FAIL %s: missing %s (HS_CI/HS_REQUIRE says the suite '
                         'must run)' % (suite, ', '.join(gone)))
    print(msg)
    raise SystemExit(0)


def skip_gate(suite, need=('qemu',)):
    """Skip one optional gate: True when it must not run.

    A suite whose QEMU part is optional keeps its own gates and its own count,
    so it cannot exit here the way skip_or_fail does. It still fails in CI,
    because a gate that silently does not run is the thing this module exists
    to stop."""
    gone = missing(need)
    if not gone:
        return False
    if required():
        raise SystemExit('FAIL %s: missing %s (HS_CI/HS_REQUIRE says the suite '
                         'must run)' % (suite, ', '.join(gone)))
    print('skip %s: missing %s' % (suite, ', '.join(gone)))
    return True


def tail(path):
    try:
        lines = Path(path).read_text(errors='replace').splitlines()
    except OSError:
        return ''
    return '\n'.join(lines[-TAIL:])


class Run:
    """A started QEMU, with the serial log and the stderr a failure needs."""

    def __init__(self, proc, args, serial, stderr_path):
        self.proc = proc
        self.args = args
        self.serial = Path(serial) if serial else None
        self.stderr_path = Path(stderr_path)

    # the process API a wait loop already uses
    def poll(self):
        return self.proc.poll()

    def wait(self, timeout=None):
        return self.proc.wait(timeout)

    def terminate(self):
        self.proc.terminate()

    def kill(self):
        self.proc.kill()

    def text(self):
        if self.serial is None or not self.serial.exists():
            return ''
        return self.serial.read_text(errors='replace')

    def why(self):
        """The command, its exit status and the tail of its stderr."""
        code = self.proc.poll()
        return ('command: %s\n  exit: %s\n  stderr tail:\n%s'
                % (' '.join(self.args), 'still running' if code is None else code,
                   tail(self.stderr_path) or '    (empty)'))

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def alive(self, text=''):
        """Raise with the reason when QEMU has died; return otherwise.

        A suite's wait loop calls this where it used to assert `poll() is None`
        with no reason attached, so the same loop keeps its shape and gains the
        command, the exit code and the stderr tail."""
        if self.proc.poll() is None:
            return
        if not text:
            raise AssertionError('QEMU exited before the guest wrote anything\n  %s'
                                 % self.why())
        raise AssertionError('QEMU exited after the guest wrote %d bytes\n  %s\n'
                             '  serial tail:\n%s'
                             % (len(text), self.why(),
                                '\n'.join(text.splitlines()[-TAIL:])))

    def wait_for(self, test, what, timeout=120):
        """Wait for `test(text)` to hold, and say precisely which way it failed.

        Three outcomes are told apart: QEMU died before the guest wrote
        anything (a launch failure), QEMU died after writing (a boot that went
        wrong, where the serial log is the evidence), and the timeout with QEMU
        still alive (the guest never said it)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            text = self.text()
            if test(text):
                return text
            if self.proc.poll() is not None:
                if not text:
                    raise AssertionError(
                        '%s: QEMU exited before the guest wrote anything\n  %s'
                        % (what, self.why()))
                raise AssertionError(
                    '%s: QEMU exited after the guest wrote %d bytes\n  %s\n'
                    '  serial tail:\n%s'
                    % (what, len(text), self.why(), '\n'.join(text.splitlines()[-TAIL:])))
            time.sleep(POLL)
        raise AssertionError('%s: timed out after %ss with QEMU still running\n  %s'
                             % (what, timeout, self.why()))


def launch(args, serial=None, stderr=None, label='qemu', env=None):
    """Start QEMU with `args` (everything after the binary) and keep its stderr.

    The caller passes exactly the arguments it passed before; nothing is added
    or reordered here, so a conversion cannot change what a suite boots. `env`
    is passed through unchanged for the suites that set HSPATH for the guest."""
    exe = binary()
    if not exe:
        raise AssertionError('qemu-system-x86_64 is not available: %s'
                             % (', '.join(missing()) or 'unknown'))
    # Three suites passed their whole argv, binary included, and QEMU then tried
    # to open itself as a disk: "Could not open '/usr/bin/qemu-system-x86_64':
    # Permission denied", which reads like a permissions problem and is not.
    if args and os.path.abspath(str(args[0])) == os.path.abspath(exe):
        raise AssertionError('launch() takes the arguments after the binary; '
                             'this call passed %s twice - use args[1:]' % exe)
    argv = [exe] + list(args)
    err_path = Path(stderr) if stderr else Path('%s.stderr' % label)
    err_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(err_path, 'wb')
    try:
        proc = subprocess.Popen(argv, stderr=fh, env=env)
    finally:
        fh.close()
    return Run(proc, argv, serial, err_path)
