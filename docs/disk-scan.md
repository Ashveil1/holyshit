# Storage discovery at boot (B53b)

`kernel/kdisk.holy` asks the machine what storage it has and reports it before
the volume is mounted:

    disk: scan ahci=IDX nvme=IDX ata=0|1 choice=NAME volume=NAME

`ahci` and `nvme` are the PCI indices `kpci.find_class_pi` returns (class 1,
subclass 6, programming interface 1 for AHCI; class 1, subclass 8, interface 2
for NVMe), `-1` when absent. `ata` is 1 when `kvol.probe()` finds a legacy ATA
disk, which is the interface ATA PIO talks to.

`choice` is the transport the machine offers, in the order the boot prefers
them; `volume` is the transport the volume can actually use. They differ on a
machine with AHCI or NVMe and no ATA - the likely shape of the HP Pavilion -
and that difference is the point of reporting both: the volume still goes
through ATA PIO, because that is the only transport with a write path today.
AHCI and NVMe are read-only experiments (docs/ahci.md, docs/nvme.md), so
`volume=none` means "found storage, cannot keep files on it yet", not "no
storage".

`tests/test_disk_scan.py` boots the same image three ways and asserts the line
and that the shell still starts: a disk on the legacy IDE interface, a disk
behind an AHCI controller with no IDE interface, and no disk at all. The third
case is the one that matters on a machine we cannot see - a boot with no usable
disk has to reach a prompt and say so rather than die.
