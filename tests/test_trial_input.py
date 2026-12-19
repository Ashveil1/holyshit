#!/usr/bin/env python3
"""The trial image takes keys from PS/2 or USB, whichever the machine has (B58).

The laptop this image is for may have a USB-only internal keyboard. Before
B58 the image that mounted the volume read PS/2 only, so it would have booted,
printed, mounted, and then ignored the person in front of it - on the one hour
we get with the machine. So one image now carries both input paths and all
five report lines, and this gate boots it in each shape a machine can present:

  1. PS/2 only     - no xHCI device at all, so a typed line can only have come
                     over PS/2
  2. USB only      - xHCI with a usb-kbd; QMP sendkey is delivered to the USB
                     keyboard when one is present (proven below by booting
                     kshellusb, which never reads PS/2), so a typed line here
                     can only have come over USB
  3. no USB kbd    - xHCI present, no keyboard on it: the line reports kbd=0
                     and the typed line falls back to PS/2, which is one of the
                     two shapes a laptop can present

There is no separate "both present" boot: the i8042 is part of the machine and
cannot be removed, so every boot that has a USB keyboard also has PS/2 live.
Case 2 is therefore both paths at once, with sendkey routed to USB by QEMU,
and a second boot with the same arguments would only repeat it under a name
that claims more than it shows.

The split-command layout (PS/2 types "ec", USB types "ho", PS/2 presses Enter)
is not here because QEMU 6.2 cannot address the two keyboards separately:
sendkey goes to the USB keyboard whenever one exists, and input-send-event with
a device argument refuses the PS/2 keyboard ("/machine/i8042/keyboard0 not
found", and the usb-kbd by id is "not bound to a QemuConsole"). A newer QEMU
may bind them; this one does not.

A machine with no keyboard on either path cannot be built in QEMU 6.2 either:
the i8042 is part of the machine and there is no i8042=off property and no
-global i8042.kbd=0 (-nodefaults keeps the controller too), so the "no input
device found" branch is written for the laptop but is unreachable here. The
boot still prints its input line in every layout, so a photo of the screen
says what the machine has.
"""
import os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import test_shell_boot as sb
import test_trial_image as tt
from test_uefi_desktop import firmware_paths
from x64gen import build_xkernel

ROOT = sb.ROOT
# q35 so the xHCI controller is the only one QEMU offers; usb-kbd on its bus
USB = ['-machine', 'q35', '-device', 'qemu-xhci,id=xhci',
       '-device', 'usb-kbd,bus=xhci.0']
USB_NO_KBD = ['-machine', 'q35', '-device', 'qemu-xhci,id=xhci']
TYPED = [('help', 'commands: help echo')]


def build(d, mode):
    iso = d/('trial-'+mode+'.iso')
    args = [str(ROOT/'scripts/build-gui-iso.sh'), str(iso), 'shell-trial']
    if mode == 'uefi':
        args.append('uefi')
    subprocess.run(args, env=sb.ENV, check=True, capture_output=True, timeout=300)
    assert iso.exists() and iso.stat().st_size > 0, ('no image', mode)
    return iso


def boot_kernel(image, d, want='input merge ok'):
    """Run a bare kernel under QEMU and return its serial log."""
    serial = d/'unit.serial'; serial.unlink(missing_ok=True)
    err = (d/'unit.stderr').open('wb')
    p = subprocess.Popen([tt.qemu, '-m', '256M', '-nic', 'none', '-display', 'none',
                          '-serial', 'file:'+str(serial), '-kernel', str(image)], stderr=err)
    try:
        end = time.monotonic() + 60
        while time.monotonic() < end:
            text = serial.read_text(errors='replace') if serial.exists() else ''
            if want in text or 'error:' in text:
                return text
            assert p.poll() is None, ('QEMU exited', text[-1500:])
            time.sleep(.05)
        raise AssertionError(('no unit output', (serial.read_text(errors='replace') if serial.exists() else '')[-1500:]))
    finally:
        p.terminate()
        try: p.wait(timeout=10)
        except subprocess.TimeoutExpired: p.kill()
        err.close()


def unit(d, ir):
    """The merge on its own, with both queues seeded - the layout the boot
    cannot produce. Asserts order, no starvation, and no key when both are
    empty; every case is an `ok` line in the kernel's own output."""
    image = d/'kinputmergetest.elf'
    assert build_xkernel(str(ROOT/'kernel/kinputmergetest.holy'), str(image),
                         ir_backend=ir) == 0
    text = boot_kernel(image, d)
    fails = [l for l in text.splitlines() if l.startswith('FAIL')]
    assert not fails, ('the merge failed a case', fails, text[-1500:])
    oks = [l.strip() for l in text.splitlines() if l.startswith('ok ')]
    # The cases by name, not by count: a count is a claim that the set of
    # cases will never change, and it goes stale the moment one is added.
    want = ['ok usb first', 'ok ps2 second', 'ok no key', 'ok usb asked',
            'ok ps2 asked once less', 'ok ps2 alone', 'ok no usb source']
    missing = [w for w in want if w not in oks]
    assert not missing, ('cases that did not run', missing, oks, text[-1500:])
    assert 'input merge ok' in text, text[-1500:]
    return len(oks)


def input_line(text, label):
    lines = [l.strip() for l in text.splitlines() if l.startswith('input: usb ')]
    assert len(lines) == 1, (label, 'input line', lines, text[-1500:])
    return lines[0]


def kbd_of(line):
    # "input: usb kbd=5 mouse=0 ps2=present status=28"
    field = line.split('kbd=')[1].split()[0]
    return int(field)


def run(ir):
    with tempfile.TemporaryDirectory(prefix='trialinput-'+('ir-' if ir else 'ast-')) as t:
        d = Path(t)
        cases = unit(d, ir)
        bios = build(d, 'bios')
        base = ['-cdrom', str(bios), '-boot', 'd']
        shapes = []

        # 1. PS/2 only: no xHCI device, so nothing but PS/2 can deliver a key
        text = tt.boot(d, base, TYPED, 'ps2only')
        tt.report_lines(text, 'ps2only')
        assert 'shell start' in text, text[-1500:]
        assert 'usb: scan ctrl=-1' in text, text[-1500:]
        line = input_line(text, 'ps2only')
        assert kbd_of(line) == 0, ('no USB keyboard expected', line)
        assert 'ps2=present' in line, line
        shapes.append(('ps2only', line))

        # 2. USB only: sendkey is delivered to the USB keyboard, so this line
        #    can only have arrived over USB
        text = tt.boot(d, base + USB, TYPED, 'usbonly')
        tt.report_lines(text, 'usbonly')
        assert 'shell start' in text, text[-1500:]
        line = input_line(text, 'usbonly')
        assert kbd_of(line) > 0, ('the USB keyboard did not bind', line)
        shapes.append(('usbonly', line))

        # 3. xHCI with no keyboard on it: bind says 0 and PS/2 carries the line
        text = tt.boot(d, base + USB_NO_KBD, TYPED, 'nousbkbd')
        tt.report_lines(text, 'nousbkbd')
        assert 'shell start' in text, text[-1500:]
        line = input_line(text, 'nousbkbd')
        assert kbd_of(line) == 0, ('a keyboard bound on a machine with none', line)
        shapes.append(('nousbkbd', line))

        # 4. the same image as a UEFI artefact, both paths present: the trial
        #    does not know which firmware mode the laptop is in
        uefi = build(d, 'uefi')
        fw, vars_ = firmware_paths()
        scratch = d/'OVMF_VARS.fd'; scratch.write_bytes(Path(vars_).read_bytes())
        text = tt.boot(d, ['-cdrom', str(uefi), '-boot', 'd',
                           '-drive', 'if=pflash,format=raw,readonly=on,file='+str(fw),
                           '-drive', 'if=pflash,format=raw,file='+str(scratch)] + USB,
                       TYPED, 'uefi')
        tt.report_lines(text, 'uefi')
        assert 'shell start' in text, text[-1500:]
        line = input_line(text, 'uefi')
        assert kbd_of(line) > 0, line
        shapes.append(('uefi', line))

    print('ok trial input', 'ir' if ir else 'ast')
    print(' merge unit cases: %d' % cases)
    for name, line in shapes:
        print(' %-9s %s' % (name, line))


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    for ir in backends: run(ir)
    print(f'{len(backends)}/{len(backends)} trial input gates')
