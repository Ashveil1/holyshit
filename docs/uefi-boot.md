# The UEFI image boots to the same shell (B56)

The trial machine is a 2016 laptop whose firmware may be UEFI-only with CSM
off. The BIOS image would then produce nothing at all: no shell, no report
line, no evidence. So the UEFI image is gated as a boot, not as a build - an
image that starts and dies somewhere else is the same nothing from the far side
of the screen.

`tests/test_uefi_shell.py` builds both images from the same kernel and boots
each with the same disk image: the BIOS one under SeaBIOS, the UEFI one under
OVMF with a scratch copy of the variables template. Both must reach
`shell start` and print their report lines, and the machine facts in those
lines must agree field by field - width, height, bpp, pitch, the disk choice and
volume transport, the APIC addresses, the CPU count and the ACPI checksum
result.

## What the two firmwares do differently

They differ in exactly one field, and it is a finding rather than a defect: the
ACPI revision. Under BIOS, GRUB hands over the 20-byte ACPI 1.0 RSDP copy
(`rev=0`), so the kernel walks the RSDT. Under UEFI it hands over the 36-byte
copy (`rev=2`), so the kernel walks the XSDT. Both paths are in the parser and
both produce the same machine facts, which is what makes the comparison worth
running rather than assuming.

## Building the UEFI image

`scripts/build-gui-iso.sh OUTPUT shell-disk uefi` needs `grub-mkimage`, the
`x86_64-efi` GRUB modules (`HS_GRUB_EFI_DIR`), mtools (`mformat`, `mmd`,
`mcopy`) and `xorriso`. The boot needs OVMF (`HS_OVMF_CODE`, with its matching
`OVMF_VARS` template); the test skips without it unless `HS_REQUIRE_UEFI=1`.

## What this does not claim

Firmware-emulated UEFI boot, not real hardware support. Secure Boot is not
tested and the image is unsigned, so a machine with Secure Boot on will refuse
it before GRUB runs - that is a trial prerequisite, not a code path.
