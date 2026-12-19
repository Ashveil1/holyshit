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
  processor entries. `apic` is that bit and not "an APIC exists": a firmware
  that leaves it clear prints `apic=0` beside a real `lapic` and `ioapic`
  address, which is worth knowing before the line is read as a verdict.
- `bad` names the first table whose checksum failed. It is `ffffffff` when a
  table could not be read at all, or when the RSDP named no root table: a walk
  that never ran is not a clean machine, and a field that reads as "no bad
  tables" because nothing was checked is worse than no field. `NONE` is
  reserved for "no RSDP passed its checksum". A field that could not be read
  prints as 0 rather than being dropped, so the line keeps its shape.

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
- The boot identity-maps the first 1GiB with 2MiB pages, so tables below that
  are readable without any mapping at all. Above it, `map_region` maps 4KiB
  pages, and it has to be given the table's whole length: the checksum walks
  every byte, and a table that straddles a page boundary beyond the first page
  is a fault, not a bad checksum.
- `gsis` comes from reading the IOAPIC's version register, which means writing
  the register selector (IOSEL) first. That is the only write this module makes
  and it arms nothing, but a checksummed table with a wrong IOAPIC address is
  the one way it could land on something that is not an IOAPIC.

## Gate

`tests/test_acpi_scan.py` boots the disk image twice: with QEMU's own tables,
where every field is pinned (a field that silently becomes zero is exactly the
failure this line exists to catch), and with `-machine pc,acpi=off`, where the
line must still print with `rsdp=0` and the boot must still reach the shell. A
machine where the line is missing is indistinguishable from one where the unit
is broken. The absent leg used `-no-acpi` until it was caught: that option was
removed in QEMU 10, which is what ubuntu-latest ships, so the leg had never
run in CI - the runner rejected the flag and QEMU exited before the boot.

A deliberately corrupt table cannot be produced by a QEMU flag, so that case
does not go through a boot layout. `kernel/kacpitest.holy` builds an RSDP, an
RSDT and a MADT in memory, parses them, then breaks one byte of the RSDT
checksum and parses again; `tests/test_acpi_tables.py` boots that kernel on
both backends and asserts both lines. The second one must report
`bad=54445352` (RSDT's signature, little-endian) with every other field back at
zero, and the kernel must still be running to print it - a parser that poisons
the boot on a bad table is exactly what that case exists to catch.

That split is why `scan()` is only "find the RSDP" and `parse()` is "read this
one": a test has to be able to hand the parser a table it built itself.
