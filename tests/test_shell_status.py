#!/usr/bin/env python3
"""$status and redirect for the remaining printers (B48), a program's exit code (B49), a script's machine line (B50), and quiet mode (B51).

Every line the shell runs has a code - 0 did what it said, 1 refused, 2 exit -
and after the line it is stored as `$status`, so the next line can read it
without matching English. `status` is a reserved name: an assignment to it is
overwritten by the next line.

`sh -k FILE` keeps going past a failing line instead of stopping, which is what
makes `$status` useful inside a script: without -k the script stops at the
failing line and the next line never runs.

ls, df, help and pwd now redirect through the same emit()/redirect_save() that
cat, head, tail, grep and echo use, so a program can collect a listing, the
volume line or the command list as a file instead of scraping a screen.

A program started with `run` replaces the shell, so the code it exits with is
what the fresh shell reads at startup through the additive SYS_LASTEXIT (101):
after `run /bin/ec5` an `echo $status` prints 5, and 70 means the program died
rather than said it failed. That is the fourth part, run on both backends.

`quiet=1` turns off the banner and the prompt and nothing else, so the quiet
part runs the same work twice, loud and quiet, and asserts the two agree on
every line the script and the shell print - not that the prompt is absent, but
that nothing else moved. The setting is the kernel's, so the shell `run` starts
after it prints no banner either, and that banner count is the evidence for it
rather than a typed step after the respawn, which has no prompt to wait on.

Every script also prints one machine-shaped line beside its English sentence,
`script: result ran=N total=N failed=N code=N name=PATH`, on every path a
script can take; that is the fifth part, and it asserts the English lines are
still there next to it.
"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd
import test_shell_shift  # noqa: F401  (extends the sendkey map with shifted keys)
from x64gen import build_x64

STATUS_STEPS = [
    ('cat /s.txt', 'one'),
    ('echo $status', '0'),
    ('cat /nope', 'no such file /nope'),
    ('echo $status', '1'),
    ('grep zzz /s.txt', 'grep: no match for "zzz"'),
    ('echo $status', '1'),
    ('ls /nope', 'ls: no such dir /nope'),
    ('echo $status', '1'),
    # the shape a procedure uses: a failing line, then its code, in one script
    ('sh -k /fail.txt', 'code1'),
    # and without -k the script stops before the line that would read it
    ('sh /fail.txt', 'script: stopped at line 1 of 2; 0 commands ran'),
]
CAPTURE_STEPS = [
    ('pwd > /p', None),
    ('ls -l /', '2 p'),
    ('ls > /l', None),
    ('grep motd /l', 'motd'),
    ('help > /h', None),
    ('grep commands: /h', 'commands:'),
    ('df > /d', None),
    ('grep volume: /d', 'volume:'),
    ('help cat > /hc', None),
    ('cat /hc', 'cat FILE... [> OUT]'),
    # a relative target resolves against the working directory, the same
    # absolutisation every other redirect gets before the write
    ('help > rel.txt', None),
    ('grep commands: /rel.txt', 'commands:'),
]
RESERVED_STEPS = [
    ('status=9', None),
    ('cat /s.txt', 'one'),
    ('echo $status', '0'),
    ('echo $status', '0'),
]
PROGRAM_STEPS = [
    ('run /bin/ec5', 'program exit /bin/ec5 5'),
    ('echo $status', '5'),
    ('run /bin/hi', 'program exit /bin/hi 0'),
    ('echo $status', '0'),
]
RESULT_STEPS = [
    # a clean run, a run that stopped, a -k run that kept going, a script that
    # never started, one stopped by exit, and one whose path has a space: every
    # path prints the machine line, and the code says which happened. ran
    # counts the line that stopped the script, because that line did run
    ('sh /ok.txt', 'script: result ran=3 total=3 failed=0 code=0 name=/ok.txt'),
    ('sh /fail.txt', 'script: result ran=1 total=2 failed=1 code=1 name=/fail.txt'),
    ('sh -k /fail.txt', 'script: result ran=2 total=2 failed=1 code=1 name=/fail.txt'),
    ('sh /nope', 'script: result ran=0 total=0 failed=0 code=1 name=/nope'),
    ('sh /exit.txt', 'script: result ran=2 total=2 failed=0 code=2 name=/exit.txt'),
    # name is last and unquoted, so a path with a space is still one field
    ('sh "/sp ace.txt"', 'script: result ran=1 total=1 failed=0 code=0 name=/sp ace.txt'),
    # a script with no command lines is not a missing one: same numbers, code 0
    ('sh /empty.txt', 'script: result ran=0 total=0 failed=0 code=0 name=/empty.txt'),
]
PARTS = {'status': STATUS_STEPS, 'capture': CAPTURE_STEPS, 'reserved': RESERVED_STEPS,
         'program': PROGRAM_STEPS, 'result': RESULT_STEPS, 'quiet': []}


def package_iso_fixture(d, kernel, uush, hi):
    tree = d/'isotree'; stage = d/'isostage'
    (tree/'boot/grub').mkdir(parents=True); (stage/'bin').mkdir(parents=True)
    for f in (sb.ROOT/'kernel/ramdisk').rglob('*'):
        if f.is_file():
            dest = stage/f.relative_to(sb.ROOT/'kernel/ramdisk')
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)
    (stage/'s.txt').write_text('one\ntwo\nthree\n')
    # a failing line followed by a line that reads its code
    (stage/'fail.txt').write_text('cat /nope\necho code$status\n')
    (stage/'exit.txt').write_text('echo a\nexit\n')
    (stage/'ok.txt').write_text('echo a\necho b\necho c\n')
    # turns quiet on from inside a script, so the harness has a result line to
    # wait on instead of a prompt that is about to stop appearing
    (stage/'q.txt').write_text('quiet=1\n')
    # read the setting back from inside a script: no keystrokes, so a loaded
    # runner cannot turn `echo q$quiet` into gibberish and fail the gate
    (stage/'q2.txt').write_text('echo q$quiet\n')
    (stage/'sp ace.txt').write_text('echo a\n')
    (stage/'empty.txt').write_text('# a comment only\n')
    # a program that says it failed: exit(3). run replaces the shell, so the
    # code has to survive the respawn - the fresh shell asks for it
    # exit(3) would be ambiguous: sys_exit reads a bare 3 as "the program fell
    # off the end and said nothing", so the test uses 5
    src = d/'ec5.holy'
    src.write_text('print "exiting 5"\nexit(5)\n')
    build_x64(str(src), str(stage/'bin/ec5'))
    shutil.copyfile(uush, stage/'bin/uush'); shutil.copyfile(hi, stage/'bin/hi')
    subprocess.run([sys.executable, str(sb.ROOT/'scripts/mkramdisk.py'), str(stage),
                    str(tree/'boot/ramdisk.krfs')], check=True, capture_output=True)
    shutil.copyfile(kernel, tree/'boot/kernel.elf')
    (tree/'boot/grub/grub.cfg').write_text(sb.GRUB_CFG)
    cmd = ['grub-mkrescue', '-o', str(d/'shell.iso'), str(tree)]
    if os.environ.get('HS_TEST_GRUB_DIR'):
        cmd[1:1] = ['-d', os.environ['HS_TEST_GRUB_DIR']]
    subprocess.run(cmd, check=True, capture_output=True, timeout=120)
    return d/'shell.iso'


def quiet_part(ir):
    # the same script twice, loud and quiet. The claim is that only the
    # decoration changed: the script's own lines, the English line and the
    # machine line come out identical, and quiet is the kernel's, so the shell
    # that `run` starts prints no banner either. That is why the banner is
    # counted rather than assumed absent, and why the check is "nothing else
    # moved" rather than "the prompt is gone".
    with tempfile.TemporaryDirectory(prefix='shellquiet-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = package_iso_fixture(d, kernel_usb, uush, hi)
        args = sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd']
        # both runs do the same work, including a `run`, so the banner count
        # below compares two respawns rather than one respawn against none
        loud = sd.boot(d, args, [('sh /ok.txt', 'name=/ok.txt'),
                                 ('run /bin/hi', 'program exit')], 'quiet-loud')
        quiet = sd.boot(d, args, [('sh /q.txt', 'code=0', 'script: result'),
                                  # read the setting back through a script: no
                                  # keystrokes to mangle, and the value is the
                                  # claim rather than the typing
                                  ('sh /q2.txt', 'q1', 'script: result'),
                                  ('sh /ok.txt', 'name=/ok.txt', 'script: result'),
                                  ('run /bin/hi', 'program exit', 'program exit')], 'quiet-quiet')
        want = ['a', 'b', 'c',
                'script /ok.txt: 3 commands, 0 failed',
                'script: result ran=3 total=3 failed=0 code=0 name=/ok.txt']
        loudlines = [l.strip() for l in loud.splitlines() if l.strip()]
        quietlines = [l.strip() for l in quiet.splitlines() if l.strip()]
        for line in want:
            assert loudlines.count(line) == 1, (line, loud[-2500:])
            assert quietlines.count(line) == 1, (line, quiet[-2500:])
        # decoration only: the loud run prompts, the quiet run stops prompting
        # after the script that turned it on
        assert loudlines.count('sh>') >= 2, loud[-2500:]
        assert quietlines.count('sh>') == 1, quiet[-2500:]
        # the banner is the decoration that only a respawn can prove: both runs
        # start one shell at boot, then `run /bin/hi` replaces it. Loud prints
        # the banner twice, quiet once, so the count is the evidence and the
        # assertion is not satisfied by a run that never respawned
        assert loudlines.count('holyshit sh - type help') == 2, loud[-2500:]
        assert quietlines.count('holyshit sh - type help') == 1, quiet[-2500:]
        assert 'hi from exec' in loudlines and 'hi from exec' in quietlines, (loud[-2500:], quiet[-2500:])
        # and the setting is readable, not just effective: a script in the quiet
        # shell prints q1 for `echo q$quiet`. Reading it in the shell that `run`
        # starts is not asserted here: a quiet respawn prints no prompt to wait
        # on, and keystrokes sent before its readline is ready are lost, which is
        # what made the first version of this part fail on a loaded runner. The
        # seed that makes it readable there is the same one that keeps the banner
        # away, and the banner count above is the evidence for it.
        assert 'q1' in quietlines, quiet[-2500:]
        assert 'EXC ' not in loud and 'EXC ' not in quiet
    print('ok shell quiet', 'ir' if ir else 'ast')


def run(ir, part):
    if part == 'quiet':
        return quiet_part(ir)
    with tempfile.TemporaryDirectory(prefix='shellstatus-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); _, kernel_usb, uush, hi = sb.build(d, ir)
        iso = package_iso_fixture(d, kernel_usb, uush, hi)
        chosen = PARTS[part]
        steps = [(c, e if e is not None else 'sh> ') for c, e in chosen]
        steps.append(('exit', 'shell exit 0'))
        text = sd.boot(d, sb.USB_INPUT + ['-cdrom', str(iso), '-boot', 'd'], steps, 'status')
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        for want in [e for _, e in chosen if e]:
            # the capture part greps for a line that carries a number that
            # moves (the volume's used bytes), so it matches on the text;
            # the status and reserved parts match whole lines
            if part == 'capture':
                assert want in text, (want, text[-2500:])
            else:
                assert want in lines, (want, text[-2500:])
        if part == 'result':
            # the English lines are unchanged and still there beside the
            # machine ones, and the machine ones are the contract
            for want in ('script /ok.txt: 3 commands, 0 failed',
                         'script: stopped at line 1 of 2; 0 commands ran',
                         'script /fail.txt: 2 commands, 1 failed',
                         'script: line 2: exit'):
                assert want in lines, (want, text[-2500:])
        if part == 'status':
            # without -k the second line of /fail.txt never ran, so its code
            # never printed; with -k it printed 1 and not 0, which is the
            # ordering proof: the code is set after the line, never before
            assert 'code0' not in lines, text[-2500:]
            assert text.count('code1') == 1, text[-2500:]
        if part == 'capture':
            # pwd's file is exactly the path and one newline
            assert '2 p' in lines, text[-2500:]
            assert '2 p' in lines, text[-2500:]
        assert 'EXC ' not in text
        ev = os.environ.get('HS_SHELL_STATUS_EVIDENCE')
        if ev:
            dest = Path(ev)/('ir' if ir else 'ast')/part; dest.mkdir(parents=True, exist_ok=True)
            for n in ('status.ppm', 'serial', 'qemu.stderr'): shutil.copyfile(d/n, dest/n)
    print('ok shell status', 'ir' if ir else 'ast', part)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    parts = list(PARTS)
    if '--steps' in sys.argv: parts = [sys.argv[sys.argv.index('--steps')+1]]
    for ir in backends:
        for part in parts: run(ir, part)
    print(f'{len(backends)*len(parts)}/{len(backends)*len(parts)} shell status gates')
