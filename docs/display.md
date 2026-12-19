# Display at boot (B55)

`kernel/kdisplay.holy` asks the firmware what it offered for output and prints
one line before anything else. Nothing here raises: a display problem must not
cost the boot, because on a laptop with no serial port a dead boot is a black
screen and no evidence.

    display: scan fb=0|1 width=N height=N bpp=N pitch=N why=TEXT

`why=ok` means a framebuffer was found and understood. Anything else names the
first thing wrong, and the console falls back to the serial port, so the report
lines and the shell appear either way. The console is one entry point,
`kdisplay.put`, which writes to both channels: the framebuffer when there is
one, and always the serial port. Routing to one or the other was the first
version, and it put the disk, ACPI and display lines on a port a laptop does
not have - the screen showed the banner and the shell while the evidence went
nowhere anyone could read.

`kframebuffer.map()` raises on a page it cannot map. `map_ok()` is the same
mapping without the raise, and `kdisplay.start()` uses it: a descriptor that
decodes but cannot be mapped sets `why=mapping failed` and falls back to the
serial port. A raise there would land before the first line prints, which is
the black screen with no evidence this unit exists to prevent.

Depths: 24 and 32bpp with 8-bit components, and 16bpp in the one layout worth
supporting, RGB565. A palette mode (8bpp) is refused by name rather than drawn
in the wrong colours.

The checks mirror `std.fbinfo.decode`, which raises and is left alone for the
callers that want that; `kdisplay` is the non-raising path, and `probe_at()`
exists so a test can feed it a multiboot2 block it built itself.

## Gate

Two suites, because the interesting cases cannot be produced by a boot:

- `tests/test_display_scan.py` boots the disk image with GRUB's configuration
  varied and asserts the line and that the shell still starts. Only the 32bpp
  case is reachable this way: GRUB hands over a 32bpp tag whatever `gfxmode`,
  `gfxpayload` or `terminal_output` say, on std VGA and on cirrus.
- `tests/test_display_blocks.py` boots `kernel/kdisplaytest.holy`, which builds
  multiboot2 blocks in memory and calls `probe_at()`: no framebuffer tag, an
  RGB565 tag, an 8bpp palette tag, and a 32bpp tag whose red and green claim
  the same position. Each must report its own reason, and the kernel must still
  be running to print the next line.

Still open: a VBE mode set for firmware that hands over no framebuffer at all.
That path is not written yet, and the line says `why=no framebuffer tag` rather
than pretending.
