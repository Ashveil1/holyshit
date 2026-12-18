# Experimental USB HID input over xHCI

`kernel/kxhci.holy` adds an opt-in USB input path beside the existing PS/2
keyboard and mouse. It is not imported by any desktop, shell or input-queue
entry point. Default BIOS/UEFI desktop behavior and PS/2 input are unchanged.
This is tested on QEMU, not on an HP or any physical USB hardware.

## Port scan (B53a)

`kxhci.bringup(index)` brings the controller up without configuring a device,
and `kxhci.scan()` then reports which root ports have something plugged in, in
port order, by PORTSC's current-connect bit. The scan only reads: no slot is
enabled, no port is reset, and an empty port is not a failure, which is what
lets it run before anything is bound and keeps it from tripping the module's
terminal-failure model.

The shell image prints the result before it binds anything:

    usb: scan ctrl=IDX count=K ports=P,Q

The line reports what the controller says, not where the image expects the
devices to be: the same two devices asked for different root ports come out as
a different list, and `tests/test_usb_scan.py` boots both layouts and asserts
the numbers change while the count stays two.

`kusbin.start_auto(exclusive)` then binds by kind: every connected port is
offered to the keyboard pass and then to the mouse pass, and a device that is
not a boot HID is skipped - its slot released with Disable Slot, its device
index put back - so a storage stick or a hub on a lower port cannot stop the
keyboard from being found. A keyboard is required; the mouse is optional,
because a laptop may have none on USB. The image prints what it chose:

    usb: bind kbd=PORT mouse=PORT

The gate's third layout puts a usb-storage device on the lowest port with the
keyboard above it and asserts the boot still reaches the shell, which is the
only way the skip path is proven rather than believed. `kusbin.start(5, 6,
true)` stays as the explicit form, unchanged and still terminal on a mismatch.

Skipping is bounded on purpose, and the boundary is worth knowing before
trusting it on a machine nobody has booted:

- skipped, with the slot released: a port whose device resets and then reports
  the wrong speed, a device descriptor that is not a boot HID's, and a device
  with no boot HID interface of the kind being asked for.
- still terminal, even with `skip_ok`: a port reset that never completes, a
  control transfer that times out, a short or failed descriptor read, a slot id
  that is not the expected 1 or 2, and a failed Disable Slot. After a stalled
  transfer the controller's state is not something this unit knows how to
  recover, and no QEMU device resets and then stops answering, so a skip on
  those paths would be untested code.

Disable Slot is not optional in the skip path. The module requires slot id 1
for the first device and 2 for the second, and the controller hands out the
lowest free slot: a skipped device that kept its slot would make the next
enable-slot return 3 and the module would poison on "xHCI slot id unexpected".
Releasing the slot is what lets the scan offer the next port at all.

## Scope

A caller first runs `kpci.init()`, then calls `kxhci.init(pci_index, port,
kind)` with an explicit PCI function, root port and device kind (1 keyboard,
2 mouse). There is no port scan or automatic device selection. At most two
devices are brought up per boot, one keyboard and one mouse on their own
root ports, each with a separate `init` call; initialization is one attempt
per device. All work is polled: no xHCI interrupts, MSI or event-ring IRQ
delivery are used anywhere.

Supported here:

- any PCI class/subclass/prog-if `0C/03/30` xHCI controller that passes
  the capability checks below; exercised on QEMU's `qemu-xhci` (`1b36:000d`)
  and `nec-usb-xhci` (NEC uPD72020x, `1033:0194`). Other controllers are
  unproven, not refused by vendor: bring-up stops honestly at whichever
  capability check the controller cannot satisfy;
- a 64-bit memory BAR anywhere in the firmware-assigned physical map (both
  the SeaBIOS below-4GiB and the OVMF above-4GiB assignments are covered);
  xHCI versions 1.0 through 1.2, 4K page size, no
  scratchpad buffers and no USB legacy-support extended capability (a
  legacy-support capability is refused, never taken over);
- any boot-protocol HID keyboard or mouse (interface class 3, subclass 1,
  protocol 1 or 2), one keyboard and one mouse on their own root ports,
  high-speed only, with an 8-byte keyboard or small mouse boot report on a
  single interrupt-IN endpoint; exercised with the QEMU USB Keyboard and
  USB Mouse;
- controller stop/reset with bounded waits, one enabled slot, device
  addressing, descriptor parsing (device and configuration), SET_CONFIGURATION,
  boot protocol and idle-rate requests, one configured interrupt endpoint,
  and a single outstanding interrupt transfer that is re-armed after every
  report. Full-speed and low-speed devices are refused before any reset.

This does not implement USB hubs or tiered topology, more than the one
keyboard plus one mouse pair, USB storage or any non-HID class, EHCI/UHCI
companion controllers, SuperSpeed root ports, interrupt-driven completion,
endpoint halting/recovery, device removal, port power management, or
streams.

Desktop integration exists as a separate opt-in layer. `kernel/kusbin.holy`
translates the boot reports into the PS/2-spelling events the window router
already speaks (keyboard usages edge-detected into `readkey_event` codes;
mouse buttons and deltas into packed pointer words, in report order, so a
click edge always lands at the final cursor position). `kwinroute` grows
three hooks - `usb_pointer_fn`, `usb_key_fn` and `usb_only` - drained by
`pump` after the PS/2 FIFOs; with `usb_only` set the PS/2 FIFOs are
drop-drained, so routed input provably arrived over xHCI. The
`kernel/kguiusb.holy` entry runs the normal desktop session on USB input.
Nothing changes for the default entries: with no hooks installed the router
behaves exactly as before, and no new syscall is added (the bridge is
kernel-internal like `kahci`).

Completed interrupt reports are queued per device (depth 32, drop-newest)
between the event-ring drain and the caller's poll, so a host-side pause
that lets completions burst cannot poison the controller. Polls and command
waits have both a 100-PIT-tick limit and a finite iteration
budget. These are conservative prototype limits, not a real-hardware timing
or recovery claim. Any command error, transfer error, descriptor rejection or
timeout stops the controller, disables PCI bus mastering, invalidates the
exposed report, and makes this instance terminal for the rest of the boot.
The whole pinned DMA arena (device context array, command/event/transfer
rings and buffers) is never recycled, including after failure. There is no
retry or reinitialization path.

## API

`init(index, port, kind)` returns true only after the device is addressed,
configured and the first interrupt transfer is armed. One attempt is allowed
per device. `ready()` reports whether polling is usable; `error()` returns
the current initialization/terminal-failure status.

`poll()` returns 0 when no report completed, otherwise the device kind; the
second device uses `poll1()`. Each completion is copied to a snapshot buffer
before the next transfer is armed, so the report stays stable while polled.
`report_bytes()` is the snapshot length and `report_byte(index)` returns one
byte (`-1` outside); `report1_bytes()`/`report1_byte(index)` mirror that for
the second device. Boot
keyboard reports are 8 bytes (modifiers, reserved, six usage IDs); mouse
reports are buttons plus signed deltas. `issued()` counts command-ring
commands and `events()` counts completed interrupt transfers; both back the
refusal/failure gates. The other helpers and globals are kernel
implementation details, not a ring-3 interface. No new syscall is added.

## Reproduce

Only QEMU's emulated controller and devices are used; no host USB device is
ever passed through. `tests/test_xhci.py` boots real q35 kernels built by
both backends, plus the actual OVMF/GRUB UEFI boot path with firmware-owned
controller takeover, checks native-compiler full-ELF identity, injects real keys
(`sendkey`) and pointer deltas (`mouse_move`/`mouse_button`) over QMP into
`usb-kbd`/`usb-mouse` on both qemu-xhci and nec-usb-xhci, asserts the
decoded boot reports in-guest, cross-checks the PCI topology with the QEMU
monitor, runs nine init-refusal configurations (wrong controller class, USB
storage on the HID port, empty/unimplemented ports, full-speed device,
wrong device kind, and more), and exercises the terminal path with a real
USB stall (requesting descriptor type 9, which the device rejects). DMA guard
regions around every ring and buffer are verified untouched after all of it.

    HS_REQUIRE_XHCI=1 python3 tests/test_xhci.py

`tests/test_usb_desktop.py` boots the `kguiusb` desktop entry with PS/2
drop-drained, injects keys and pointer over QMP, and proves in screendump
pixels that USB input routes into windows: typed characters land in a note
(exactly one edit per injected key) and a window drag lands once. Both
backends and both firmware paths run; the IR leg packages through the real
`build-gui-iso.sh desktop-usb` mode and checks the packaged kernel against
the reference build.

    HS_REQUIRE_GUI=1 HS_REQUIRE_XHCI=1 HS_REQUIRE_UEFI=1 python3 tests/test_usb_desktop.py

Run from the repository root. QEMU provides the controller and devices; no
hardware access, root privileges or host USB involvement is needed.
