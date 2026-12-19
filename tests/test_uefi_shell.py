#!/usr/bin/env python3
"""The UEFI image boots to the same shell as the BIOS one (B56).

The trial's machine is a 2016 laptop whose firmware may well be UEFI-only with
CSM off, and the BIOS image would then produce nothing at all - no shell, no
report line, no evidence. So the UEFI image is gated as a boot, not as a build:
it must reach the shell and print the same report lines the BIOS image prints.

Both boots use the same disk image and the same kernel; only the packaging and
the firmware differ. The lines are compared field by field, and any difference
is reported rather than smoothed over - the ACPI revision already differs
between firmware modes (GRUB hands over the ACPI 1.0 copy under BIOS and the
36-byte copy under UEFI), which is the parser proving both table paths.
"""
import os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd
from test_gui_session import qemu
from test_uefi_desktop import firmware_paths

# fields that must match between firmware modes, because they describe the
# machine rather than the firmware's choice of table revision
SAME = ('display: scan ', 'disk: scan ', 'acpi: scan ')

# OVMF's console writes ANSI escapes in front of what the firmware itself
# prints, so a line that reads 'display: scan ' in the log can begin with an
# escape sequence instead. Which line it prefixes depends on the firmware
# build, so the matcher strips escapes unconditionally and requires none: a
# gate that insisted on them would be green on one machine and red on another.
ESC = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]')


def clean(lines):
    """Strip console escapes and trailing space, and prove the strip is total."""
    out = [ESC.sub('', l).strip() for l in lines]
    left = [l for l in out if ESC.search(l)]
    assert not left, ('escape stripper left sequences behind', left[:3])
    return out


def boot(d, iso, extra, label):
    serial = d/(label+'.serial'); serial.unlink(missing_ok=True)
    disk = d/(label+'.img'); disk.write_bytes(b'\0' * (1 << 20))
    err = (d/(label+'.stderr')).open('wb')
    args = ['-m', '256M', '-nic', 'none', '-display', 'none',
            '-serial', 'file:'+str(serial),
            '-drive', 'file='+str(disk)+',if=ide,format=raw'] + extra + \
           ['-cdrom', str(iso), '-boot', 'd']
    p = subprocess.Popen([qemu] + args, stderr=err)
    try:
        end = time.monotonic() + 120
        while time.monotonic() < end:
            text = serial.read_text(errors='replace') if serial.exists() else ''
            if 'shell start' in text:
                raw = text.splitlines()
                # recorded, never required: how many lines the firmware escaped
                return clean(raw), text, sum(1 for l in raw if ESC.search(l))
            assert p.poll() is None, ('QEMU exited', label, text[-1500:])
            time.sleep(.05)
        raise AssertionError(('no shell start', label, (serial.read_text(errors='replace') if serial.exists() else '')[-1500:]))
    finally:
        p.terminate()
        try: p.wait(timeout=10)
        except subprocess.TimeoutExpired: p.kill()
        err.close()


def lines_with(lines, prefix):
    return [l for l in lines if l.startswith(prefix)]


def firmware():
    # A missing OVMF is a failure here, not a skip. This suite is the only
    # proof that the UEFI image reaches a shell at all, and firmware_paths()
    # skips when the firmware is optional - a skip that reads as a pass in the
    # shard log, which is the shape of a red hidden behind green. The shard job
    # installs ovmf, so nothing legitimate is refused by failing here.
    try:
        return firmware_paths()
    except SystemExit as exc:
        if exc.code not in (0, None):
            raise
        raise AssertionError(
            'FAIL the UEFI shell gate needs OVMF firmware: firmware_paths() '
            'found none and skipped, which would hide this gate entirely')


def run(ir):
    with tempfile.TemporaryDirectory(prefix='uefishell-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t)
        bios = sd.build(d, ir)
        fw, vars_ = firmware()
        scratch = d/'OVMF_VARS.fd'; scratch.write_bytes(Path(vars_).read_bytes())
        uefi_iso = d/'uefi.iso'
        subprocess.run([str(sd.ROOT/'scripts/build-gui-iso.sh'), str(uefi_iso), 'shell-disk', 'uefi'],
                       env=dict(sb.ENV), check=True, capture_output=True, timeout=300)
        b_lines, b_text, b_esc = boot(d, bios, [], 'bios')
        u_lines, u_text, u_esc = boot(d, uefi_iso,
                                      ['-drive', 'if=pflash,format=raw,readonly=on,file='+str(fw),
                                       '-drive', 'if=pflash,format=raw,file='+str(scratch)], 'uefi')
        for prefix in SAME:
            b = lines_with(b_lines, prefix); u = lines_with(u_lines, prefix)
            assert len(b) == 1 and len(u) == 1, (prefix, b, u, u_text[-1200:])
            # the machine's own facts must agree whatever the firmware does
            for field in ('width=', 'height=', 'bpp=', 'pitch=', 'choice=', 'volume=',
                          'apic=', 'lapic=', 'ioapic=', 'gsis=', 'cpus=', 'bad='):
                if field in b[0]:
                    bv = b[0].split(field)[1].split()[0]
                    uv = u[0].split(field)[1].split()[0]
                    assert bv == uv, (prefix, field, bv, uv, b[0], u[0])
        # the ACPI revision is allowed to differ, and the difference is printed
        b_rev = b_lines[[i for i, l in enumerate(b_lines) if l.startswith('acpi: scan ')][0]]
        u_rev = u_lines[[i for i, l in enumerate(u_lines) if l.startswith('acpi: scan ')][0]]
        assert 'rsdp=1' in u_rev, u_rev
    print('ok uefi shell', 'ir' if ir else 'ast')
    print(' console escapes stripped: bios=%d uefi=%d' % (b_esc, u_esc))
    print('  bios:', b_rev)
    print('  uefi:', u_rev)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} uefi shell gates')
