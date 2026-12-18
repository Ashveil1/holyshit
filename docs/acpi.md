# ACPI discovery at boot (B54)

`kernel/kacpi.holy` reads the firmware's ACPI tables and prints one line. It is
a diagnostic, not a driver: nothing is enabled, no interrupt is armed, no APIC
is brought up, and nothing about how the machine runs changes.

    acpi: scan rsdp=0|1 rev=N oem=ID apic=0|1 lapic=HEX ioapic=HEX gsis=N cpus=N bad=HEX

- `rsdp` is 1 when an RSDP was found and its checksum held.
- `rev` is the RSDP revision: 0 means the ACPI 1.0 copy, so the RSDT is walked;
  2 means the XSDT.
- `oem` is the six-character OEM ID from the RSDP, printed as text because that
  is the string that says which firmware a machine is running.
- `apic` is the MADT's PCAT-compatibility bit, `lapic` the local APIC address,
  `ioapic` the first IOAPIC's address, `gsis` the number of redirection entries
  that IOAPIC reports in its version register, and `cpus` the number of enabled
  processor entries.
- `bad` names the first table whose checksum failed, or NONE when the RSDP
  itself was not found. A field that could not be read prints as 0 rather than
  being dropped, so the line keeps its shape and a parser has one case.

Sources, in order: the multiboot2 ACPI tag, then the EBDA and the
0xE0000-0xFFFFF region for firmware that omits the tag.

## What it cost, so nobody pays twice

- The multiboot2 tags carry a copy of the RSDP, not a pointer to it. The
  address to use is the payload's; reading the payload as an address yields
  `RSD `, which is what a wrong answer looks like here.
- `RSD ` as a little-endian u32 is 0x20445352. Spelled from the letters it is
  0x20534452, and then a valid table fails its own signature check.
- RSDT entries are 4 bytes, XSDT entries 8. Stepping both by 8 skips half the
  RSDT and reads as "this machine has no MADT".
- The local APIC address is in the MADT at offset 36 with the flags at 40, not
  in the FADT, where offset 36 is FIRMWARE_CTRL.
- `kpage.map()` reports failure for a page that is already mapped, so the
  region mapper asks `is_mapped()` first; otherwise the loader's own region
  looks unmappable.

## Gate

`tests/test_acpi_scan.py` boots the disk image twice: with QEMU's own tables,
where every field is pinned (a field that silently becomes zero is exactly the
failure this line exists to catch), and with `-no-acpi`, where the line must
still print with `rsdp=0` and the boot must still reach the shell. A machine
where the line is missing is indistinguishable from one where the unit is
broken.

A deliberately corrupt table cannot be produced by a QEMU flag. That case is
not gated yet: it needs a synthetic buffer fed to the parser, which means
splitting `scan()` into "find the RSDP" and "parse this one" and a test kernel
that builds the buffer. Until then the `bad=` field is code that has been read
but not exercised, and this paragraph is here so nobody mistakes the two
layouts above for proof of it.
