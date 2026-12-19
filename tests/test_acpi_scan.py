#!/usr/bin/env python3
"""ACPI discovery at boot (B54): the image says what the firmware reports.

The disk shell prints one machine-shaped line before it mounts:

    acpi: scan rsdp=0|1 rev=N oem=ID apic=0|1 lapic=HEX ioapic=HEX gsis=N cpus=N bad=HEX

It is a diagnostic, not a driver: nothing is enabled, armed or changed. Two
boots of the same image:

- present: QEMU's own tables. The values are QEMU's and are pinned, because a
  field that silently becomes zero is the failure this line exists to catch.
- absent: QEMU with `-machine pc,acpi=off`, which must still print the line -
  rsdp=0, every field zero - and still reach the shell. A machine where the
  line is missing is indistinguishable from one where the unit is broken, and
  a photograph of a blank screen tells us nothing.

The bad-checksum case needs a table we control, so it lives in
tests/test_acpi_tables.py against a synthetic buffer rather than here.
"""
import os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd
from test_gui_session import qemu

LAYOUTS = {
    'present': ([], ['rsdp=1', 'apic=1', 'cpus=1', 'lapic=4276092928',
                     'ioapic=4273995776', 'gsis=24', 'bad=00000000']),
    'absent': (['-machine', 'pc,acpi=off'], ['rsdp=0', 'apic=0', 'cpus=0', 'lapic=0',
                              'ioapic=0', 'gsis=0', 'bad=NONE']),
}


def boot_lines(d, iso, extra):
    serial = d/'serial'; serial.unlink(missing_ok=True)
    err = (d/'qemu.stderr').open('wb')
    disk = d/'disk.img'; disk.write_bytes(b'\0' * (1 << 20))
    args = ['-m', '256M', '-nic', 'none', '-display', 'none',
            '-serial', 'file:'+str(serial)] + extra + \
           ['-drive', 'file='+str(disk)+',if=ide,format=raw',
            '-cdrom', str(iso), '-boot', 'd']
    p = subprocess.Popen([qemu] + args, stderr=err)
    try:
        end = time.monotonic() + 120
        while time.monotonic() < end:
            text = serial.read_text(errors='replace') if serial.exists() else ''
            if 'shell start' in text:
                return [l.strip() for l in text.splitlines()], text
            assert p.poll() is None, ('QEMU exited', p.returncode,
                                      (d/'qemu.stderr').read_text(errors='replace')[-1500:],
                                      text[-1500:])
            time.sleep(.05)
        raise AssertionError(('no shell start',
                              (d/'qemu.stderr').read_text(errors='replace')[-1500:],
                              (serial.read_text(errors='replace') if serial.exists() else '')[-1500:]))
    finally:
        p.terminate()
        try: p.wait(timeout=10)
        except subprocess.TimeoutExpired: p.kill()
        err.close()


def run(ir, layout='present', iso=None):
    extra, want = LAYOUTS[layout]
    with tempfile.TemporaryDirectory(prefix='acpiscan-'+layout+'-') as t:
        d = Path(t)
        if iso is None:
            # one ISO per backend: the ir build packages a whole image and two
            # of those do not fit in a gate run
            iso = sd.build(d, ir)
        lines, text = boot_lines(d, iso, extra)
        scan = [l for l in lines if l.startswith('acpi: scan ')]
        assert len(scan) == 1, (scan, text[-1500:])
        for token in want:
            assert token in scan[0], (scan[0], token, text[-1500:])
    print('ok acpi scan', 'ir' if ir else 'ast', layout, '->', scan[0])


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    layouts = ['present', 'absent']
    if '--layout' in sys.argv: layouts = [sys.argv[sys.argv.index('--layout')+1]]
    for ir in backends:
        with tempfile.TemporaryDirectory(prefix='acpiscan-build-') as t:
            iso = sd.build(Path(t), ir)
            for layout in layouts: run(ir, layout, iso)
    print(f'{len(backends)*len(layouts)}/{len(backends)*len(layouts)} acpi scan gates')
