#!/usr/bin/env python3
"""Root-port scan over xHCI (B53a): the boot line names the ports, not the layout.

The shell image prints `usb: scan ctrl=N count=K ports=P,Q` from PORTSC's
current-connect bits before it binds anything, so the line reports what is on
the controller rather than the ports the image happens to ask for. Two boots:
the default layout, where QEMU puts the keyboard on root port 5 and the mouse
on 6, and a rearranged one with the keyboard on 3 and the mouse on 4. Finding
the same two devices under different port numbers is the evidence that the scan
reads the port status instead of repeating a constant.

No typing is needed, so this gate reads the serial and stops; the default
layout goes on to start the shell, and the rearranged one raises "USB input
unavailable" afterwards, which is expected until B53b binds by kind.
"""
import os, shutil, subprocess, sys, tempfile, time
import qemu_launch as ql
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_shell_boot as sb
from test_gui_session import qemu
LAYOUTS = {
    # qemu-xhci's `port` property is 0-based over the USB2 ports and PORTSC
    # reports the global 1-based number, so asking for 2 and 3 shows up as 6
    # and 7. Left alone, the two devices land on 5 and 6.
    'default': (['-device', 'usb-kbd,bus=xhci.0', '-device', 'usb-mouse,bus=xhci.0'], 'ports=5,6'),
    'moved': (['-device', 'usb-kbd,bus=xhci.0,port=2', '-device', 'usb-mouse,bus=xhci.0,port=3'], 'ports=6,7'),
    # a mass-storage device on the lowest port, with the keyboard above it: the
    # scan must skip what it cannot bind and still reach the shell
    'storage': (['-device', 'usb-storage,bus=xhci.0,port=1,drive=usbdisk',
                 '-device', 'usb-kbd,bus=xhci.0,port=3'], 'count=2'),
}


def scan_line(d, ir, extra, wait_for=None, drive=None):
    kernel, kernel_usb, uush, hi = sb.build(d, ir)
    iso = sb.package_iso(d, kernel_usb, uush, hi)
    serial = d/'serial'; serial.unlink(missing_ok=True)
    args = ['-machine', 'q35', '-device', 'qemu-xhci,id=xhci'] + extra + ['-cdrom', str(iso), '-boot', 'd']
    if drive is not None:
        args = ['-drive', 'if=none,id=usbdisk,file='+str(drive)+',format=raw'] + args
    p = ql.launch(['-m', '256M', '-nic', 'none', '-display', 'none',
        '-serial', 'file:'+str(serial)] + args, serial=serial,
        stderr=d/'qemu.stderr', label=str(d/'usb_scan'))
    try:
        end = time.monotonic() + 90
        while time.monotonic() < end:
            text = serial.read_text(errors='replace') if serial.exists() else ''
            for line in text.splitlines():
                if line.startswith('usb: scan '):
                    if wait_for is not None:
                        # the default layout goes on to bind and start the shell;
                        # give it a moment so the caller can assert that too
                        mark = time.monotonic() + 30
                        while wait_for not in text and time.monotonic() < mark:
                            time.sleep(.05)
                            text = serial.read_text(errors='replace')
                    # The capture that matched can be one write behind: the
                    # serial file was read while the guest was still writing the
                    # line, so `line` is a prefix of it ('... ports') and the
                    # rest arrived by the time the wait above returned. Take the
                    # line from the final text instead. This is one pass, not a
                    # retry loop: a line that is really absent is not in the
                    # final text either, and the caller's assertion still fails.
                    scan = [l.strip() for l in text.splitlines()
                            if l.startswith('usb: scan ')]
                    return (scan[0] if scan else line.strip()), text
            p.alive(text)
            time.sleep(.05)
        raise AssertionError(('no usb: scan line', (serial.read_text(errors='replace') if serial.exists() else '')[-1500:]))
    finally:
        p.stop()


def run(ir, layout='default'):
    extra, want_ports = LAYOUTS[layout]
    with tempfile.TemporaryDirectory(prefix='usbscan-'+layout+'-') as t:
        d = Path(t)
        drive = None
        if layout == 'storage':
            drive = d/'disk.img'; drive.write_bytes(b'\0' * 65536)
        line, text = scan_line(d, ir, extra, 'shell start', drive)
        assert 'count=2' in line, (line, text[-1500:])
        assert want_ports in line, (line, want_ports, text[-1500:])
        assert 'ctrl=' in line, line
        # every layout now binds by kind and reaches the shell, including the
        # one where a storage device sits below the keyboard
        assert 'shell start' in text, text[-1500:]
        assert 'usb: bind kbd=' in text, text[-1500:]
    print('ok usb scan', 'ir' if ir else 'ast', layout, '->', line)


if __name__ == '__main__':
    backends = (True, False)
    if '--backend' in sys.argv: backends = (sys.argv[sys.argv.index('--backend')+1] == 'ir',)
    layouts = ['default', 'moved', 'storage']
    if '--layout' in sys.argv: layouts = [sys.argv[sys.argv.index('--layout')+1]]
    for ir in backends:
        for layout in layouts: run(ir, layout)
    print(f'{len(backends)*len(layouts)}/{len(backends)*len(layouts)} usb scan gates')
