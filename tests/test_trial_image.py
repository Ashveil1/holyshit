#!/usr/bin/env python3
"""The trial artefact boots and never writes the internal disk (B57).

The trial is Ash booting a USB stick on a 2016 laptop whose internal disk is
not ours: it holds a foreign filesystem or nothing at all. The artefact must
reach the shell, print its report lines, and leave that disk untouched. A
boot that repartitions the machine would be worse than no boot at all.

So the proof is made from outside the guest, not from a counter inside it:

  * the disk image is hashed before and after the boot and must be identical
  * QMP query-blockstats must report wr_operations = 0 and wr_bytes = 0,
    sampled twice: once when the shell is reached and once after the guest
    has idled, so a lazy write after the prompt cannot pass a single sample
  * a positive control boot writes on purpose and must show non-zero
    wr_operations, non-zero wr_bytes and a changed hash, so the zero above
    is a zero and not a dead path. It runs on a copy of the foreign image,
    not on a blank one: the control and the zero are then the same branch on
    the same layout, which is the only way the comparison says anything

Four disk states, because the guest treats them differently and one of them
is the machine's real state: a valid KVOL volume with a file on it (mounted
and read, so mount and read paths really run), foreign content (mount fails,
which the guest reports as a blank volume - the branch that could plausibly
write), an empty disk (the same branch, kept because "foreign" and "empty"
must be shown to behave the same), and no disk at all.

The write path stays compiled in. A trial image with writes removed would
not be the artefact we would ship, so the control boot uses the same binary.

BIOS covers all four layouts; UEFI covers the two a firmware difference could
change, and the two images are proven to carry byte-identical kernels.
"""
import hashlib, json, os, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd
from test_gui_session import qemu
from test_uefi_desktop import firmware_paths

ROOT = sb.ROOT
KEYMAP = sd.KEYMAP
REPORT = ('usb: scan ', 'usb: bind ', 'disk: scan ', 'acpi: scan ', 'display: scan ')


def build_artefacts(d):
    """The two images the trial could ship, from one kernel build.

    The artefact is the B58 merged shell: it mounts the volume, prints every
    report line and takes keys from either path. The older shell-disk kernel
    could mount but had no USB, so it could not carry the trial."""
    bios = d/'trial-bios.iso'; uefi = d/'trial-uefi.iso'
    for out, mode in ((bios, 'bios'), (uefi, 'uefi')):
        args = [str(ROOT/'scripts/build-gui-iso.sh'), str(out), 'shell-trial']
        if mode == 'uefi':
            args.append('uefi')
        subprocess.run(args, env=sb.ENV, check=True, capture_output=True, timeout=300)
        assert out.exists() and out.stat().st_size > 0, ('no image', mode)
    k_bios = d/'kernel-bios.elf'; k_uefi = d/'kernel-uefi.elf'
    for iso, dest in ((bios, k_bios), (uefi, k_uefi)):
        subprocess.run(['xorriso', '-osirrox', 'on', '-indev', str(iso),
                        '-extract', '/boot/kernel.elf', str(dest)],
                       env=sb.ENV, check=True, capture_output=True, timeout=60)
    assert k_bios.read_bytes() == k_uefi.read_bytes(), 'the two images carry different kernels'
    return bios, uefi, hashlib.sha256(k_bios.read_bytes()).hexdigest()


def blockstats(cmd):
    """Write requests the block layer has seen, summed over every device."""
    st = cmd('query-blockstats')
    wr = sum(s['stats'].get('wr_operations', 0) for s in st)
    wb = sum(s['stats'].get('wr_bytes', 0) for s in st)
    return wr, wb


def boot(d, args, script, label, samples=None, idle=4.0,
         expect_timeout=40, prompt_timeout=120):
    """Boot, type `script` at the shell, and sample blockstats twice."""
    serial = d/(label+'.serial'); qmp = d/(label+'.qmp')
    serial.unlink(missing_ok=True); qmp.unlink(missing_ok=True)
    err = (d/(label+'.stderr')).open('wb')
    p = subprocess.Popen([qemu, '-m', '256M', '-nic', 'none', '-display', 'none',
        '-serial', 'file:'+str(serial), '-qmp', 'unix:'+str(qmp)+',server=on,wait=off'] + args,
        stderr=err)
    def out():
        return serial.read_text(errors='replace') if serial.exists() else ''
    def wait_for(test, what, seconds=60):
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            if test(): return
            assert p.poll() is None, ('QEMU exited', label, what, out()[-2000:])
            time.sleep(.05)
        raise AssertionError((label, what, out()[-2000:]))
    try:
        wait_for(lambda: 'sh> ' in out(), 'shell prompt', prompt_timeout)
        s = socket.socket(socket.AF_UNIX); s.settimeout(10); s.connect(str(qmp))
        f = s.makefile('rwb', buffering=0); json.loads(f.readline())
        def cmd(name, cargs=None):
            req = {'execute': name}
            if cargs is not None: req['arguments'] = cargs
            f.write(json.dumps(req).encode()+b'\r\n')
            while True:
                r = json.loads(f.readline()); assert 'error' not in r, r
                if 'return' in r: return r['return']
        cmd('qmp_capabilities')
        def h(c):
            r = cmd('human-monitor-command', {'command-line': c}); assert not r, (c, r)
        at_prompt = blockstats(cmd)
        for step in script:
            line, expect = step[:2]; prompt = step[2] if len(step) > 2 else 'sh> '
            n = out().count(prompt)
            for ch in line:
                h('sendkey '+KEYMAP.get(ch, ch)); time.sleep(0.6)
            h('sendkey ret')
            wait_for(lambda: expect in out(), 'output of '+line, expect_timeout)
            wait_for(lambda: out().count(prompt) > n, 'prompt after '+line, prompt_timeout)
            time.sleep(0.5)
        # idle sample: a write issued after the prompt must still be caught
        time.sleep(idle)
        after_idle = blockstats(cmd)
        text = out(); assert 'EXC ' not in text, (label, text[-2000:])
        h('screendump '+str(d/(label+'.ppm')))
        if samples is not None:
            samples.append({'label': label, 'at_prompt': at_prompt, 'after_idle': after_idle})
        return text
    finally:
        p.terminate()
        try: p.wait(timeout=10)
        except subprocess.TimeoutExpired: p.kill()
        err.close()


def note(msg):
    # progress on stdout as it happens: the suite is long enough that a
    # silent run gives no way to tell a slow boot from a stuck one
    print(msg, flush=True)


def report_lines(text, label):
    missing = [p for p in REPORT if p not in text]
    assert not missing, ('report lines missing', label, missing, text[-2000:])


def volume_files(text, label):
    """The count in 'SHELL VOLUME n', asserted as a state, not as a number.

    n is how many files the volume restored, so it moves whenever the ramdisk
    gains or loses a file - a count pinned to six would redden on a change
    that is not a fault. What this boot has to show is that a volume was found
    and its files came back; the cat below is what proves the files are real."""
    lines = [l.strip() for l in text.splitlines() if 'SHELL VOLUME ' in l]
    assert len(lines) == 1, (label, 'volume line', lines, text[-1500:])
    n = int(lines[0].split('SHELL VOLUME ')[1].split()[0])
    assert n > 0, (label, 'a volume was found but restored no files', lines[0])
    return n


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def disk_args(path):
    return ['-drive', 'file='+str(path)+',if=ide,format=raw']


def run(ir):
    with tempfile.TemporaryDirectory(prefix='trialimage-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t)
        bios, uefi, kernel_sha = build_artefacts(d)
        bios_sha = sha(bios)
        note('built both images, one kernel: %s' % kernel_sha[:16])
        boot_cmd = ['-cdrom', str(bios), '-boot', 'd']
        samples = []

        # 1. a valid KVOL volume with a file on it. The setup boot is the only
        # boot in this unit that is allowed to write: it is what formats the
        # volume, since nothing but the guest's own sync can create one.
        vol = d/'volume.img'; vol.write_bytes(bytes(2*1024*1024))
        setup = boot(d, boot_cmd + disk_args(vol),
                     [('write /hello trial artefact', 'sh> '), ('sync', 'synced')], 'setup')
        assert 'SHELL VOLUME 0' in setup, setup[-1500:]
        assert vol.read_bytes()[:4] == b'KVOL', 'setup boot wrote no volume'
        formatted = sha(vol)
        before = sha(vol)
        t0 = time.monotonic()
        text = boot(d, boot_cmd + disk_args(vol), [('cat /hello', 'trial artefact')],
                    'kvol', samples)
        note(' kvol: %d writes at prompt, %d after idle (%.1fs)'
             % (samples[-1]['at_prompt'][0], samples[-1]['after_idle'][0], time.monotonic()-t0))
        report_lines(text, 'kvol')
        note(' kvol: volume restored %d files' % volume_files(text, 'kvol'))
        assert sha(vol) == before, 'the measured boot changed a valid volume'

        # 2. foreign content: what the laptop's disk actually holds. mount()
        # finds no KVOL header and reports a blank volume, which is the branch
        # where a wrong implementation would helpfully format the disk.
        foreign = d/'foreign.img'
        foreign.write_bytes(b'\x53\xEF' + bytes(range(256))*8190 + b'\xAA'*510)
        assert foreign.stat().st_size == 2*1024*1024, foreign.stat().st_size
        before = sha(foreign)
        t0 = time.monotonic()
        text = boot(d, boot_cmd + disk_args(foreign), [], 'foreign', samples)
        note(' foreign: %d writes after idle (%.1fs)'
             % (samples[-1]['after_idle'][0], time.monotonic()-t0))
        report_lines(text, 'foreign')
        assert 'SHELL VOLUME 0' in text, text[-1500:]
        assert sha(foreign) == before, 'the boot wrote to a foreign disk'

        # 3. an empty disk: the same branch, kept so the two are shown to agree
        empty = d/'empty.img'; empty.write_bytes(bytes(2*1024*1024))
        before = sha(empty)
        text = boot(d, boot_cmd + disk_args(empty), [], 'empty', samples)
        note(' empty: %d writes after idle' % samples[-1]['after_idle'][0])
        report_lines(text, 'empty')
        assert 'SHELL VOLUME 0' in text, text[-1500:]
        assert sha(empty) == before, 'the boot wrote to an empty disk'

        # 4. no disk at all
        text = boot(d, boot_cmd, [], 'nodisk', samples)
        note(' nodisk: reached the prompt, volume line printed')
        report_lines(text, 'nodisk')
        assert 'SHELL VOLUME -1' in text, text[-1500:]

        # 5. the positive control: the same binary, asked to write, must write.
        # Without this the zeros above would prove only that the path is dead.
        # It boots a copy of the foreign image, because that is the layout the
        # laptop actually has and the one where a wrong mount could format:
        # the branch that stayed silent above is shown here to be able to write.
        scratch = d/'control.img'; scratch.write_bytes(foreign.read_bytes())
        before = sha(scratch)
        text = boot(d, boot_cmd + disk_args(scratch),
                    [('write /control written on purpose', 'sh> '), ('sync', 'synced')],
                    'control', samples)
        note(' control: %d writes, %d bytes after idle'
             % (samples[-1]['after_idle'][0], samples[-1]['after_idle'][1]))
        assert scratch.read_bytes()[:4] == b'KVOL', 'the control boot wrote no volume'
        assert sha(scratch) != before, 'the control boot did not change the disk'

        for s in samples:
            if s['label'] == 'control':
                continue
            assert s['at_prompt'] == (0, 0), ('a write before the prompt', s)
            assert s['after_idle'] == (0, 0), ('a write after the prompt', s)
        control = [s for s in samples if s['label'] == 'control'][0]
        assert control['after_idle'][0] > 0 and control['after_idle'][1] > 0, \
            ('the control boot issued no write', control)
        # The control booted the same file every other boot booted. If anything
        # had rebuilt the image between them, "the same binary" would be an
        # assumption rather than the reason the zero means anything.
        assert sha(bios) == bios_sha, 'an image was rebuilt between the boots'

        # 6. UEFI: the two layouts a firmware difference could change
        fw, vars_ = firmware_paths()
        scratch_vars = d/'OVMF_VARS.fd'; scratch_vars.write_bytes(Path(vars_).read_bytes())
        uefi_args = ['-cdrom', str(uefi), '-boot', 'd',
                     '-drive', 'if=pflash,format=raw,readonly=on,file='+str(fw),
                     '-drive', 'if=pflash,format=raw,file='+str(scratch_vars)]
        before = sha(vol)
        text = boot(d, uefi_args + disk_args(vol), [('cat /hello', 'trial artefact')],
                    'uefi-kvol', samples)
        report_lines(text, 'uefi-kvol')
        volume_files(text, 'uefi-kvol')
        assert sha(vol) == before, 'the UEFI boot changed a valid volume'
        before = sha(foreign)
        text = boot(d, uefi_args + disk_args(foreign), [], 'uefi-foreign', samples)
        report_lines(text, 'uefi-foreign')
        assert 'SHELL VOLUME 0' in text, text[-1500:]
        assert sha(foreign) == before, 'the UEFI boot wrote to a foreign disk'

        for s in samples:
            if s['label'].startswith('uefi') and s['label'] != 'control':
                assert s['at_prompt'] == (0, 0), ('a UEFI write before the prompt', s)
                assert s['after_idle'] == (0, 0), ('a UEFI write after the prompt', s)

    print('ok trial image', 'ir' if ir else 'ast')
    print(' kernel sha256 both images:', kernel_sha)
    for s in samples:
        print(' %-13s at prompt wr=%d/%d bytes  after idle wr=%d/%d bytes'
              % (s['label'], s['at_prompt'][0], s['at_prompt'][1],
                 s['after_idle'][0], s['after_idle'][1]))
    print(' volume formatted by the setup boot:', formatted[:16])


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} trial image gates')
