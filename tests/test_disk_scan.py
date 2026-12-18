#!/usr/bin/env python3
"""Storage discovery at boot (B53b): the image says what the machine has and what
the volume will use.

The disk shell prints one machine-shaped line before it mounts:

    disk: scan ahci=IDX nvme=IDX ata=0|1 choice=NAME volume=NAME

`choice` is the transport the machine offers, `volume` the one the volume can
actually use; they differ on a machine with AHCI or NVMe but no ATA, which is
the case this unit exists for. Three boots of the same image:

- ata: a disk on the legacy IDE interface, which is what ATA PIO talks to.
- ahci: a disk behind an AHCI controller and no IDE interface at all.
- none: no disk, which must still reach a prompt rather than die.
"""
import os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
import test_shell_disk as sd
from test_gui_session import qemu

LAYOUTS = {
    'ata': (['-drive', 'file=DISK,if=ide,format=raw'],
            ['ata=1', 'choice=ata', 'volume=ata']),
    'ahci': (['-machine', 'q35', '-device', 'ich9-ahci,id=sata',
              '-drive', 'if=none,id=d0,file=DISK,format=raw',
              '-device', 'ide-hd,bus=sata.2,drive=d0'],
             ['ata=0', 'choice=ahci', 'volume=none']),
    'none': ([], ['ata=0', 'choice=none', 'volume=none']),
}


def boot_lines(d, iso, extra):
    serial = d/'serial'; serial.unlink(missing_ok=True)
    err = (d/'qemu.stderr').open('wb')
    args = ['-m', '256M', '-nic', 'none', '-display', 'none',
            '-serial', 'file:'+str(serial), '-cdrom', str(iso), '-boot', 'd'] + extra
    p = subprocess.Popen([qemu] + args, stderr=err)
    try:
        end = time.monotonic() + 120
        while time.monotonic() < end:
            text = serial.read_text(errors='replace') if serial.exists() else ''
            if 'shell start' in text:
                return [l.strip() for l in text.splitlines()], text
            assert p.poll() is None, ('QEMU exited', text[-1500:])
            time.sleep(.05)
        raise AssertionError(('no shell start', (serial.read_text(errors='replace') if serial.exists() else '')[-1500:]))
    finally:
        p.terminate()
        try: p.wait(timeout=10)
        except subprocess.TimeoutExpired: p.kill()
        err.close()


def run(ir, layout='ata', iso=None):
    extra, want = LAYOUTS[layout]
    with tempfile.TemporaryDirectory(prefix='diskscan-'+layout+'-') as t:
        d = Path(t)
        if iso is None:
            # one ISO per backend, not one per layout: the ir build packages a
            # whole image and three of those do not fit in a gate run
            iso = sd.build(d, ir)
        disk = d/'disk.img'; disk.write_bytes(b'\0' * (1 << 20))
        extra = [a.replace('DISK', str(disk)) for a in extra]
        lines, text = boot_lines(d, iso, extra)
        scan = [l for l in lines if l.startswith('disk: scan ')]
        assert len(scan) == 1, (scan, text[-1500:])
        for token in want:
            assert token in scan[0], (scan[0], token, text[-1500:])
    print('ok disk scan', 'ir' if ir else 'ast', layout, '->', scan[0])


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    layouts = ['ata', 'ahci', 'none']
    if '--layout' in sys.argv: layouts = [sys.argv[sys.argv.index('--layout')+1]]
    for ir in backends:
        with tempfile.TemporaryDirectory(prefix='diskscan-build-') as t:
            iso = sd.build(Path(t), ir)
            for layout in layouts: run(ir, layout, iso)
    print(f'{len(backends)*len(layouts)}/{len(backends)*len(layouts)} disk scan gates')
