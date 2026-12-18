# Storage discovery at boot (B53b)

`kernel/kdisk.holy` asks the machine what storage it has and reports it before
the volume is mounted:

    disk: scan ahci=IDX nvme=IDX ata=0|1 choice=NAME volume=NAME

`ahci` and `nvme` are the PCI indices `kpci.find_class_pi` returns (class 1,
subclass 6, programming interface 1 for AHCI; class 1, subclass 8, interface 2
for NVMe), `-1` when absent. `ata` is 1 when `kvol.probe()` finds a legacy ATA
disk, which is the interface ATA PIO talks to.

`choice` is the transport the machine offers, in the order the boot prefers
them; `volume` is the transport the volume can actually use. They differ only
when the machine has storage the volume cannot use, and reporting both is what
makes that visible instead of a mount that quietly keeps nothing.

Two transports carry the volume today: ATA PIO through the legacy IDE
interface, and AHCI through a port scan (`kahci.bringup` plus `scan_ports`,
which binds the first port whose PxSSTS and PxSIG say "SATA disk" - no port
number is passed in). AHCI writes with WRITE DMA EXT, chunked to the 8-sector
command cap, so a 256-sector volume operation is 32 commands. Neither
transport flushes the drive's write cache (`kernel/kvol.holy` says so at the
top): `sync` orders the header last, but a power cut can still lose a file the
shell said it kept.

NVMe stays read-only (docs/nvme.md): there is no write opcode and no PRP write
path, so it is reported in the line and never chosen for the volume. That is a
known gap, not an accident, and it is paid for only if the machine turns out to
have no SATA at all.

`tests/test_disk_scan.py` boots the same image three ways and asserts the line
and that the shell still starts: a disk on the legacy IDE interface, a disk
behind an AHCI controller with no IDE interface, and no disk at all. The third
case is the one that matters on a machine we cannot see - a boot with no usable
disk has to reach a prompt and say so rather than die.
