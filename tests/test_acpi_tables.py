#!/usr/bin/env python3
"""ACPI parser against synthetic tables (B54): the corrupt-table path.

A QEMU flag cannot produce a bad table, so this builds the tables itself in
kernel/kacpitest.holy, parses them, then breaks the RSDT checksum and parses
again. Two lines come out and both are asserted:

- good: the parser reads the RSDP, the RSDT and the MADT, and reports the
  synthetic machine - one CPU, the local APIC address, QEMU's IOAPIC and the 24
  lines it really reports.
- bad: the RSDT checksum is one byte off, so `bad` must name RSDT (0x54445352)
  and every other field must fall back to zero, with the kernel still running
  to print the second line. A parser that poisons the boot on a bad table is
  the failure this case exists to catch.
"""
import os, shutil, subprocess, sys, tempfile, time
import qemu_launch as ql
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from x64gen import build_xkernel

QEMU = ql.binary()


def boot(image, d):
    serial = d/'serial'; serial.unlink(missing_ok=True)
    p = ql.launch(['-m', '256M', '-nic', 'none', '-display', 'none',
                   '-serial', 'file:'+str(serial), '-kernel', str(image)],
                  serial=serial, stderr=d/'qemu.stderr', label=str(d/'acpi_tables'))
    try:
        end = time.monotonic() + 60
        while time.monotonic() < end:
            text = serial.read_text(errors='replace') if serial.exists() else ''
            if 'acpitest bad' in text:
                return text
            p.alive(text)
            time.sleep(.05)
        raise AssertionError(('no acpitest lines', (serial.read_text(errors='replace') if serial.exists() else '')[-1500:]))
    finally:
        p.stop()


def run(ir):
    with tempfile.TemporaryDirectory(prefix='acpitables-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t); image = d/'kacpitest.elf'
        assert build_xkernel(str(ROOT/'kernel/kacpitest.holy'), str(image), ir_backend=ir) == 0
        text = boot(image, d)
        good = [l for l in text.splitlines() if l.startswith('acpitest good ')]
        bad = [l for l in text.splitlines() if l.startswith('acpitest bad ')]
        assert len(good) == 1 and len(bad) == 1, text[-1500:]
        for token in ('rsdp=1', 'oem=TEST', 'apic=1', 'lapic=4276092928',
                      'ioapic=4273995776', 'gsis=24', 'cpus=1', 'bad=00000000'):
            assert token in good[0], (good[0], token)
        # RSDT's signature, little-endian: "RSDT" is 0x54445352
        for token in ('bad=54445352', 'apic=0', 'cpus=0', 'lapic=0'):
            assert token in bad[0], (bad[0], token)
        assert 'EXC ' not in text
    print('ok acpi tables', 'ir' if ir else 'ast')


if __name__ == '__main__':
    ql.skip_or_fail('ACPI tables')
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} acpi table gates')
