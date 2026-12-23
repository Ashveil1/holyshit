#!/usr/bin/env python3
"""holyshit freestanding-x64 kernel tests: python3 tests/test_xkernel.py
Builds kernel/*.holy with zero gcc/as/ld, boots on QEMU, checks serial.
"""
import os
import qemu_launch as ql
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from x64gen import build_xkernel, build_x64

# kernel modules import std.*, so the repo root has to be on HSPATH
os.environ["HSPATH"] = ROOT + os.pathsep + os.environ.get("HSPATH", "")

QEMU = ql.binary()

fails = 0
total = 0


def check(name, cond, detail=""):
    global fails, total
    total += 1
    if cond:
        print(f"ok   {name}")
    else:
        print(f"FAIL {name} {detail}")
        fails += 1


def boot(elf, timeout=30, sendkeys=(), mem="256M", initrd=None, disk=None,
         until=(), qargs=()):
    d = tempfile.mkdtemp(prefix="xkboot_")
    slog = os.path.join(d, "serial.log")
    msock = os.path.join(d, "mon.sock")
    cmd = [QEMU, "-kernel", elf, "-serial", f"file:{slog}",
           "-display", "none", "-m", mem,
           "-monitor", f"unix:{msock},server=on,wait=off"] + list(qargs)
    if initrd is not None:
        # multiboot module 0: the kernel reads it via kmb.mod_start(0)
        cmd += ["-initrd", initrd]
    if disk is not None:
        # raw disk on the primary IDE channel: the ATA driver reads it
        cmd += ["-drive", f"file={disk},if=ide,format=raw,index=0,media=disk"]
    p = ql.launch(cmd[1:], serial=slog, stderr=os.path.join(d, "qemu.stderr"),
                  label=os.path.join(d, "boot"))
    try:
        for delay, key in sendkeys:
            time.sleep(delay)
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(msock)
            s.sendall(f"sendkey {key}\n".encode())
            # wait for the monitor to consume the command; closing right
            # away can drop it on a loaded runner
            s.settimeout(2)
            try:
                s.recv(4096)
                time.sleep(0.3)
            except OSError:
                pass
            s.close()
        time.sleep(timeout)
        # emulation speed varies on shared runners: if the guest is still
        # printing, keep waiting (up to 4x) instead of cutting it off
        end = time.time() + 3 * timeout
        last = -1
        while time.time() < end:
            size = os.path.getsize(slog) if os.path.exists(slog) else 0
            if until:
                # a test with a long silent compute phase names its final
                # marker, so a quiet 2s window is not mistaken for the end
                try:
                    txt = open(slog, errors="replace").read()
                except OSError:
                    txt = ""
                if any(m in txt for m in until):
                    break
            elif size == last:
                break
            last = size
            time.sleep(2)
    finally:
        p.stop()
    with open(slog, encoding="utf-8", errors="replace") as f:
        return f.read()


with tempfile.TemporaryDirectory() as d:
    kx = os.path.join(d, "kx.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "xdemo.holy"), kx)
    check("xkernel build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kx, timeout=8)
        for line in ("hs xkernel boot", "fib: 55", "45", "7", "halted"):
            check(f"boot serial has {line!r}", line in out, out[-800:])
    # timer + keyboard + PMM
    k2 = os.path.join(d, "k2.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kx2.holy"), k2)
    check("kx2 build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(k2, timeout=6, sendkeys=[(4, "a")])
        m0 = re.search(r"t0: (\d+)", out)
        m1 = re.search(r"t1: (\d+)", out)
        check("timer t0/t1 present", m0 and m1, out[-800:])
        if m0 and m1:
            check("timer advanced ~200 ticks",
                  int(m1.group(1)) - int(m0.group(1)) >= 150, out[-800:])
        check("keyboard key: a", "key: a" in out, out[-800:])
        mems = re.findall(r"\{'total': (\d+), 'free': (\d+)", out)
        if not mems:
            mems = re.findall(r"total[:=]?\s*(\d+)", out)
        check("pmm total sane", "32768" in out, out[-800:])
        check("pmm alloc(3) addr", "67108864" in out, out[-800:])
        check("pmm free delta -3", "32765" in out, out[-800:])
        check("kdone", "kdone" in out, out[-800:])
    # Str / Bool / Null values on bare metal
    ks = os.path.join(d, "ks.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kxstr.holy"), ks)
    check("kxstr build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(ks, timeout=8)
        for line in ("ab", "abcd", "true", "false", "null",
                     "zero is false", "kstr-done"):
            check(f"kxstr serial has {line!r}", line in out, out[-800:])
        check("kxstr len", "4" in out and "2" in out, out[-800:])
    # List values on bare metal
    kl = os.path.join(d, "kl.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kxlist.holy"), kl)
    check("kxlist build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kl, timeout=8)
        for line in ("[1, 2, 3]", "[1, 2, 3, 4]", "[99, 2, 3, 4]",
                     "108", "[0, 1, 2]", "klist-done"):
            check(f"kxlist serial has {line!r}", line in out, out[-800:])
    # import on bare metal (module init + attr, no OS)
    ki = os.path.join(d, "ki.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kimp.holy"), ki)
    check("kimp build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(ki, timeout=8)
        for line in ("42", "kmod", "kimp-done"):
            check(f"kimp serial has {line!r}", line in out, out[-800:])
    # slicing + split/find/join on bare metal
    kc = os.path.join(d, "kc.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kxslice.holy"), kc)
    check("kxslice build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kc, timeout=8)
        for line in ("hello", "world", "[a, b, c]", "[x, , y]", "2", "-1",
                     "a-b", "[20, 30]", "[30, 40]", "kslice-done"):
            check(f"kxslice serial has {line!r}", line in out, out[-800:])
    # try/except/finally/raise on bare metal
    kt = os.path.join(d, "kt.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "ktry.holy"), kt)
    check("ktry build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kt, timeout=8)
        for line in ("k-try", "cannot add Int and Str", "k-boom",
                     "k-fin", "k-zero", "k-clean", "k-after", "ktry-done",
                     "k-fin-before-rethrow", "k-fin-before-typeerror",
                     "k-end"):
            check(f"ktry serial has {line!r}", line in out, out[-800:])
        # finally must run before the error keeps unwinding
        order = [out.find(x) for x in ("k-fin-before-rethrow",
                                       "k-outer at line")]
        check("ktry finally runs before rethrow unwinds",
              all(i >= 0 for i in order) and order[0] < order[1], order)
    # memory introspection primitives (CR3/CR2/mb_info/mb_magic/image_end/invlpg)
    kp = os.path.join(d, "kp.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kprim.holy"), kp)
    check("kprim build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kp, timeout=8)
        for line in ("kprim", "kprim-done"):
            check(f"kprim serial has {line!r}", line in out, out[-800:])
        check("kprim did not fault", "EXC " not in out, out[-800:])
    # Float with no libc: SSE2 + x87 + exact decimal<->double on bigints
    kf = os.path.join(d, "kf.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kfloattest.holy"), kf)
    check("kfloattest build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kf, timeout=10, until=("kfloattest ok", "kfloattest fails"))
        check("kfloattest finished", "kfloattest ok" in out, out[-800:])
        check("kfloattest did not fault", "EXC " not in out, out[-800:])
        check("kfloattest ran its checks",
              len(re.findall(r"(?m)^ok ", out)) >= 29, out[-800:])
        check("kfloattest all assertions pass",
              "kfloattest fails" not in out, out[-800:])
    # JSON in the freestanding build: runtime/json.holy compiled into the image
    kj = os.path.join(d, "kj.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kjsontest.holy"), kj)
    check("kjsontest build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kj, timeout=12)
        check("kjsontest finished", "kjsontest ok" in out, out[-800:])
        check("kjsontest did not fault", "EXC " not in out, out[-800:])
        check("kjsontest ran its checks",
              len(re.findall(r"(?m)^ok ", out)) >= 18, out[-800:])
        check("kjsontest all assertions pass",
              "kjsontest fails" not in out, out[-800:])
        for line in ("bad-bracket err json_parse failed: Expecting value",
                     "bad-inf err json_str failed: Out of range float"):
            check(f"kjsontest serial has {line!r}", line in out, out[-800:])
    # dynamic paging: map/unmap frames, split huge pages, use the mappings
    kpg = os.path.join(d, "kpg.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kpaging.holy"), kpg)
    check("kpaging build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kpg, timeout=8)
        check("kpaging finished", "kpaging-done" in out, out[-800:])
        check("kpaging did not fault", "EXC " not in out, out[-800:])
        # kpaging.holy counts its own failures and prints "fails N"
        m = re.search(r"fails (\d+)", out)
        check("kpaging all assertions pass", m and m.group(1) == "0",
              out[-800:])
        check("kpaging ran its checks", out.count("\nok ") >= 30, out[-800:])
    # real frame allocator on the bootloader's memory map
    km = os.path.join(d, "km.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kpmmtest.holy"), km)
    check("kpmmtest build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(km, timeout=10)
        check("kpmm banner", "kpmm" in out, out[-800:])
        check("kpmm finished", "kpmm-done" in out, out[-800:])
        check("kpmm did not fault", "EXC " not in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kpmm all assertions pass", m and m.group(1) == "0", out[-800:])
        check("kpmm ran its checks", out.count("\nok ") >= 25, out[-800:])
    # kmalloc: std.heap over real frames
    kh = os.path.join(d, "kh.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kheaptest.holy"), kh)
    check("kheaptest build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kh, timeout=10)
        check("kheap finished", "kheap-done" in out, out[-800:])
        check("kheap did not fault", "EXC " not in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kheap all assertions pass", m and m.group(1) == "0", out[-800:])
        check("kheap ran its checks", out.count("\nok ") >= 25, out[-800:])
    # klink's AST path. The kernels tests/test_klink.py compares are only ever
    # booted in their IR build, so for the AST linker the evidence was two
    # implementations agreeing byte for byte - and agreement is not execution:
    # two implementations can be wrong the same way. Build the same kernel with
    # the hs AST kernel compiler, which links through klink, and boot it. The
    # compiler build is the cost (about half a minute, the same one test_xhci
    # pays twice); the boot is the evidence.
    if QEMU is not None:
        ast_env = dict(os.environ,
                       HSPATH=os.pathsep.join(os.path.join(ROOT, p) for p in
                                              ("", "kernel", "selfhost", "selfhost/be")),
                       HSROOT=ROOT)
        ast_compiler = os.path.join(d, "kernel-ast-compiler")
        r = subprocess.run([os.path.join(ROOT, "bootstrap", "hs-hosted-x86_64"),
                            os.path.join(ROOT, "selfhost", "be", "kernel_hex.holy"),
                            ast_compiler],
                           env=ast_env, capture_output=True, text=True, timeout=600)
        check("klink AST: the hs AST kernel compiler builds", r.returncode == 0, r.stderr[-400:])
        if r.returncode == 0:
            r = subprocess.run([ast_compiler, os.path.join(ROOT, "kernel", "kheaptest.holy")],
                               env=ast_env, capture_output=True, text=True, timeout=300)
            try:
                image = bytes.fromhex("".join(r.stdout.split()))
            except ValueError:
                image = b""
            check("klink AST: it emits an image", r.returncode == 0 and len(image) > 0,
                  (r.returncode, r.stderr[-400:]))
            if image:
                kast = os.path.join(d, "kh-ast.elf")
                with open(kast, "wb") as f:
                    f.write(image)
                out = boot(kast, timeout=10)
                check("klink AST: the AST-built kernel finished", "kheap-done" in out, out[-800:])
                check("klink AST: it did not fault", "EXC " not in out, out[-800:])
                m = re.search(r"fails (\d+)", out)
                check("klink AST: every guest assertion passed", m and m.group(1) == "0", out[-800:])
    # ksurface: dirty-rect double-buffered surface over a mock framebuffer
    ks = os.path.join(d, "ks.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "ksurfacetest.holy"), ks)
    check("ksurfacetest build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(ks, timeout=10)
        check("ksurface finished", "ksurface-done" in out, out[-800:])
        check("ksurface did not fault", "EXC " not in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("ksurface all assertions pass", m and m.group(1) == "0", out[-800:])
        check("ksurface ran its checks", out.count("\nok ") >= 25, out[-800:])
    # kpci: config-space enumeration; the five pinned functions are the pc
    # machine's fixed slots, extra devices (default NIC) may follow them
    kp = os.path.join(d, "kp.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kpcitest.holy"), kp)
    check("kpcitest build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kp, timeout=10)
        check("kpci finished", "PCI TEST DONE" in out, out[-800:])
        check("kpci did not fault", "EXC " not in out, out[-800:])
        check("kpci all assertions pass", "PCI TEST DONE 0" in out, out[-800:])
        check("kpci ran its checks", ("\n" + out).count("\nok ") >= 35, out[-800:])
    # compositor: window registry, z-order, hit-test, cursor, compose pixels
    kc = os.path.join(d, "kc.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kcomptest.holy"), kc)
    check("kcomptest build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kc, timeout=10)
        check("kcomp finished", "KCOMP TEST DONE" in out, out[-800:])
        check("kcomp did not fault", "EXC " not in out, out[-800:])
        check("kcomp all assertions pass", "KCOMP TEST DONE 0" in out, out[-800:])
        check("kcomp ran its checks", ("\n" + out).count("\nok ") >= 68, out[-800:])
    # address spaces: a new PML4 shares the kernel, isolates user pages
    ka = os.path.join(d, "ka.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kaddrtest.holy"), ka)
    check("kaddrtest build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(ka, timeout=10)
        check("kaddr finished", "kaddr-done" in out, out[-800:])
        check("kaddr did not fault", "EXC " not in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kaddr all assertions pass", m and m.group(1) == "0", out[-800:])
        check("kaddr ran its checks", out.count("\nok ") >= 20, out[-800:])
    # the allocator's hint: no overlap, freed runs reused, and the tail wrap
    kpm = os.path.join(d, "kpm.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kpmtest.holy"), kpm)
    check("kpmtest build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kpm, timeout=10)
        check("kpm finished", "pmm-done" in out, out[-800:])
        check("kpm did not fault", "EXC " not in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kpm all assertions pass", m and m.group(1) == "0", out[-800:])
        check("kpm ran its checks", out.count("\nok ") >= 12, out[-800:])
    # cooperative tasks: spawn/yield/exit/switch on bare metal
    kt = os.path.join(d, "kt.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "ktasktest.holy"), kt)
    check("ktasktest build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kt, timeout=10)
        check("ktask finished", "ktask-done" in out, out[-800:])
        check("ktask did not fault", "EXC " not in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("ktask all assertions pass", m and m.group(1) == "0", out[-800:])
        check("ktask ran its checks", out.count("\nok ") >= 12, out[-800:])
        order = [out.find(x) for x in ("a start", "b start", "c start")]
        check("ktask starts in round-robin order",
              all(i >= 0 for i in order) and order == sorted(order), order)
        exits = [out.find(x) for x in ("a exit", "b exit", "c exit")]
        check("ktask all tasks exit, c last",
              all(i >= 0 for i in exits) and exits[2] == max(exits), exits)
    # preemption: hogs that never yield are still force-switched
    kp = os.path.join(d, "kpre.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kpreempt.holy"), kp)
    check("kpreempt build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kp, timeout=15)
        check("kpreempt finished", "kpreempt-done" in out, out[-800:])
        check("kpreempt did not fault", "EXC " not in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kpreempt all assertions pass", m and m.group(1) == "0", out[-800:])
        check("kpreempt every hog preempted",
              all(f"ok hog{i} was preempted" in out for i in range(3)),
              out[-800:])
    # filesystem: ramdisk via -initrd plus live file operations
    rd = os.path.join(d, "ramdisk.krfs")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "mkramdisk.py"),
                        os.path.join(ROOT, "kernel", "ramdisk"), rd],
                       capture_output=True, text=True)
    check("mkramdisk packs", r.returncode == 0, r.stderr[-300:])
    kf = os.path.join(d, "kf.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kfstest.holy"), kf)
    check("kfstest build clean", rc == 0)
    if rc == 0 and r.returncode == 0 and QEMU is not None:
        out = boot(kf, timeout=10, initrd=rd)
        check("kfs finished", "kfs-done" in out, out[-800:])
        check("kfs did not fault", "EXC " not in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kfs all assertions pass", m and m.group(1) == "0", out[-800:])
        check("kfs ran its checks", out.count("\nok ") >= 25, out[-800:])
    # user mode: hand-built ring-3 stub exits through the syscall stub
    kr = os.path.join(d, "kr3.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kring3.holy"), kr)
    check("kring3 build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kr, timeout=10)
        check("kring3 finished", "kring3-done" in out, out[-800:])
        check("kring3 did not fault", "EXC " not in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kring3 all assertions pass", m and m.group(1) == "0", out[-800:])
        check("kring3 ran its checks", out.count("\nok ") >= 20, out[-800:])
    # user mode: sysret back to ring 3, then hlt faults with the USER rip
    kret = os.path.join(d, "kret.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kring3ret.holy"), kret)
    check("kring3ret build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kret, timeout=10)
        check("kring3ret handler ran", "ret-ok" in out, out[-800:])
        check("kring3ret faults in ring 3",
              re.search(r"EXC 13 rip=87\d+ cs=35", out) is not None,
              out[-800:])
    # user mode: write() returns to ring 3, then exit() stops back in kernel
    krw = os.path.join(d, "krw.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kring3wr.holy"), krw)
    check("kring3wr build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(krw, timeout=10)
        check("kring3wr finished", "kring3wr-done" in out, out[-800:])
        check("kring3wr did not fault", "EXC " not in out, out[-800:])
        check("kring3wr user output", "hello" in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kring3wr all assertions pass", m and m.group(1) == "0", out[-800:])
    # user mode: real user ELF in ring 3, syscalls served from .holy
    uu = os.path.join(d, "uuser.elf")
    rc = build_x64(os.path.join(ROOT, "kernel", "uuser.holy"), uu)
    check("uuser build clean", rc == 0)
    ku = os.path.join(d, "ku.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kusermode.holy"), ku)
    check("kusermode build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        # 25s: binaries grew (arity checks, file runtime, names) and TCG
        # translation is slow on the first boot; 15s flaked on loaded hosts
        out = boot(ku, timeout=25, initrd=uu)
        check("kusermode finished", "kusermode-done" in out, out[-800:])
        check("kusermode did not fault", "EXC " not in out, out[-800:])
        for line in ("hello from ring 3, holyshit", "user line 3"):
            check(f"kusermode user output {line!r}", line in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kusermode all assertions pass", m and m.group(1) == "0",
              out[-800:])
        check("kusermode ran its checks", out.count("\nok ") >= 15, out[-800:])
    # file syscalls without ring 3: sys_open/read/write/close + copy_out,
    # deterministic (no keyboard timing involved)
    kio = os.path.join(d, "kio.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kiotest.holy"), kio)
    check("kiotest build clean", rc == 0)
    if rc == 0 and r.returncode == 0 and QEMU is not None:
        out = boot(kio, timeout=10, initrd=rd)
        check("kio finished", "kiotest-done" in out, out[-800:])
        check("kio did not fault", "EXC " not in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kio all assertions pass", m and m.group(1) == "0", out[-800:])
        check("kio ran its checks", out.count("\nok ") >= 10, out[-800:])
    # ATA driver (kernel/kata.holy) on a real IDE disk: identify + PIO
    # read/write round-trip. The image is built here so the pattern
    # sector 4 (AB CD 5A repeating) and the intact neighbour byte
    # (sector 10 offset 0 = 0x5A) are exactly what katatest expects.
    kdisk = os.path.join(d, "kata.img")
    with open(kdisk, "wb") as f:
        img = bytearray(1 << 20)
        pat = (0xAB, 0xCD, 0x5A)
        for i in range(512):
            img[4 * 512 + i] = pat[i % 3]
        img[10 * 512] = 0x5A
        f.write(img)
    ka = os.path.join(d, "kata.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "katatest.holy"), ka)
    check("katatest build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(ka, timeout=20, disk=kdisk)
        check("kata finished", "kata-done" in out, out[-800:])
        check("kata did not fault", "EXC " not in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kata all assertions pass", m and m.group(1) == "0", out[-800:])
        check("kata ran its checks", out.count("\nok ") >= 8, out[-800:])
    # persistent volume (kernel/kvol.holy): a KRFS image on the ATA disk.
    # One kernel is booted three times against the SAME image file - the
    # tree must survive across processes: populate, verify + mutate,
    # verify the mutation. Content-driven modes live in kvoltest.holy.
    volimg = os.path.join(d, "kvol.img")
    with open(volimg, "wb") as f:
        f.write(bytes(1 << 20))
    kvt = os.path.join(d, "kvol.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kvoltest.holy"), kvt)
    check("kvoltest build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kvt, timeout=20, disk=volimg, until=["kvol-done"])
        check("kvol populate finished", "kvol-populated" in out, out[-800:])
        check("kvol populate clean", "EXC " not in out and "\nFAIL " not in out,
              out[-800:])
        out = boot(kvt, timeout=20, disk=volimg, until=["kvol-done"])
        check("kvol modify finished", "kvol-modified" in out, out[-800:])
        check("kvol modify clean", "EXC " not in out and "\nFAIL " not in out,
              out[-800:])
        out = boot(kvt, timeout=20, disk=volimg, until=["kvol-done"])
        check("kvol final finished", "kvol-final" in out, out[-800:])
        check("kvol final clean", "EXC " not in out and "\nFAIL " not in out,
              out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kvol all assertions pass", m and m.group(1) == "0", out[-800:])
    # Fail-closed storage cases. Every rejected sync must leave the host
    # disk file byte-identical, not merely print a success marker.
    safety = os.path.join(d, "kvolsafety.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kvolsafety.holy"), safety)
    check("kvol safety build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        import struct
        cases = [("oversize", None, "cap-refusal-ok"),
                 ("length zero", 0, "corrupt-refusal-ok"),
                 ("length too short", 7, "corrupt-refusal-ok"),
                 ("length over cap", 131073, "corrupt-refusal-ok"),
                 ("bad payload", 8, "corrupt-refusal-ok")]
        for label, size, marker in cases:
            before = bytearray(1 << 20)
            if size is not None:
                before[:12] = b"KVOL" + struct.pack("<II", size, 23)
                before[512:520] = b"BAD!" + bytes(4)
            image = os.path.join(d, "safety.img")
            with open(image, "wb") as f:
                f.write(before)
            out = boot(safety, timeout=5, disk=image,
                       until=["kvol-safety-done"])
            check("kvol safety " + label,
                  marker in out and "kvol-safety-done" in out
                  and "EXC " not in out and "error:" not in out,
                  out[-800:])
            with open(image, "rb") as f:
                after = f.read()
            check("kvol unchanged " + label, after == before)
    # shell: stage ramdisk + user ELFs, pack, then type over sendkeys.
    # Keys start late and slow: TCG boot takes seconds and the keyboard
    # FIFO is bounded; slow pacing still avoids assumptions about host PS/2 timing.
    shd = os.path.join(d, "stage")
    shutil.copytree(os.path.join(ROOT, "kernel", "ramdisk"), shd)
    os.makedirs(os.path.join(shd, "bin"))
    uu = os.path.join(d, "uush.elf")
    rc = build_x64(os.path.join(ROOT, "kernel", "uush.holy"), uu)
    check("uush build clean", rc == 0)
    uh = os.path.join(d, "hi.elf")
    import io as _io
    from contextlib import redirect_stderr as _rs
    _eb = _io.StringIO()
    with _rs(_eb):
        rc = build_x64(os.path.join(ROOT, "kernel", "uuhi.holy"), uh)
    check("uuhi build clean", rc == 0, _eb.getvalue()[-600:])
    shutil.copy(uu, os.path.join(shd, "bin", "uush"))
    shutil.copy(uh, os.path.join(shd, "bin", "hi"))
    srd = os.path.join(d, "shell.krfs")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "mkramdisk.py"),
                        shd, srd], capture_output=True, text=True)
    check("shell ramdisk packs", r.returncode == 0, r.stderr[-300:])
    ku = os.path.join(d, "kush.elf")
    rc = build_xkernel(os.path.join(ROOT, "kernel", "kushtest.holy"), ku)
    check("kushtest build clean", rc == 0)

    def shkeys(lines):
        # (delay, key) with a slow start and 0.6s pacing; \x08 = backspace.
        # Unknown QEMU key names fail LOUD (reply-checked) instead of
        # silently dropping keys and garbling the session.
        out = []
        first = True
        for line in lines:
            for ch in line:
                if ch == "\x08":
                    key = "backspace"
                elif ch == " ":
                    key = "spc"
                elif ch == "/":
                    key = "slash"
                else:
                    key = ch
                out.append(((15 if first else 0.6), key))
                first = False
            out.append((0.6, "ret"))
        return out

    def shboot(lines, timeout, kern=None, disk=None):
        # boot() but every sendkey reply is checked for errors
        slog = os.path.join(d, "shserial.log")
        msock = os.path.join(d, "shmon.sock")
        if os.path.exists(slog):
            os.unlink(slog)
        try:
            os.unlink(msock)
        except OSError:
            pass
        cmd = [QEMU, "-kernel", kern or ku, "-serial", f"file:{slog}",
               "-display", "none", "-m", "256M",
               "-monitor", f"unix:{msock},server=on,wait=off",
               "-initrd", srd]
        if disk is not None:
            cmd += ["-drive", f"file={disk},if=ide,format=raw,index=0,media=disk"]
        p = ql.launch(cmd[1:], serial=slog, stderr=os.path.join(d, "qemu.stderr"),
                      label=os.path.join(d, "session"))
        try:
            booted = False
            nret = 1
            for delay, key in shkeys(lines):
                time.sleep(delay)
                if not booted:
                    # slow runners: do not type before the guest is up
                    t_end = time.time() + 60
                    while time.time() < t_end:
                        try:
                            if "boot info found" in open(slog, errors="replace").read():
                                break
                        except OSError:
                            pass
                        time.sleep(0.5)
                    booted = True
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.settimeout(5)
                s.connect(msock)
                s.recv(4096)
                s.sendall(f"sendkey {key}\n".encode())
                time.sleep(0.2)
                try:
                    rep = s.recv(4096).decode(errors="replace")
                except socket.timeout:
                    rep = ""
                s.close()
                check(f"sendkey {key} accepted", "error" not in rep.lower()
                      and "unknown" not in rep.lower(), rep[-200:])
                if key == "ret":
                    # let the guest finish the line (new prompt) before
                    # typing the next one; a slow guest drops keys otherwise
                    t_end = time.time() + 20
                    while time.time() < t_end:
                        try:
                            if open(slog, errors="replace").read().count("sh> ") > nret:
                                break
                        except OSError:
                            pass
                        time.sleep(0.3)
                    nret += 1
            time.sleep(timeout)
            end = time.time() + 3 * timeout
            last = -1
            while time.time() < end:
                size = os.path.getsize(slog) if os.path.exists(slog) else 0
                if size == last:
                    break
                last = size
                time.sleep(2)
        finally:
            p.stop()
        with open(slog, encoding="utf-8", errors="replace") as f:
            return f.read()

    if rc == 0 and r.returncode == 0 and QEMU is not None:
        # session A: files, errors, write/rm, backspace correction, exit
        out = shboot(["help", "ls /", "caa\x08t /motd", "cat /nope", "bogus",
                      "mkdir /tmp", "ls /", "write /n xyzzy 123", "cat /n",
                      "rm /n", "exit"], 25)
        check("kush finished", "kushell-done" in out, out[-800:])
        check("kush did not fault", "EXC " not in out, out[-800:])
        for line in ("commands: help echo cat ls cd pwd mkdir rm write append cp mv edit run sync df head tail grep sh exit",
                     "holyshit test ramdisk", "second line here",
                     "no such file", "unknown command: bogus", "xyzzy 123"):
            check(f"kush output {line!r}", line in out, out[-800:])
        check("kush tmp listed with directory marker", "\ntmp/\n" in out,
              out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kush all assertions pass", m and m.group(1) == "0", out[-800:])
        check("kush ran its checks", out.count("\nok ") >= 12, out[-800:])
        # session B: exec a real program from VFS (one-shot: no return).
        # The teardown after `run` is paced by the kernel timer (the exec'd
        # program exits, the outer session resumes and reports), so this
        # needs more slack than session A -- 20s sat right on the boundary
        # and failed intermittently.
        out = shboot(["help", "ls /", "run /nope", "run /bin/hi"], 30)
        check("kushexec finished", "kushell-done" in out, out[-800:])
        check("kushexec did not fault", "EXC " not in out, out[-800:])
        for line in ("exec failed", "hi from exec"):
            check(f"kushexec output {line!r}", line in out, out[-800:])
        m = re.search(r"fails (\d+)", out)
        check("kushexec all assertions pass", m and m.group(1) == "0",
              out[-800:])
        # shell persistence: write + sync typed over sendkeys, then a
        # second boot of the SAME disk reads the files back through cat.
        # The initrd supplies /bin; the volume holds what sync commits.
        kp2 = os.path.join(d, "kup.elf")
        rc = build_xkernel(os.path.join(ROOT, "kernel", "kushpersist.holy"), kp2)
        check("kushpersist build clean", rc == 0)
        pimg = os.path.join(d, "kushvol.img")
        with open(pimg, "wb") as f:
            f.write(bytes(1 << 20))
        if rc == 0 and QEMU is not None:
            out = shboot(["write /note persisted123", "sync", "exit"], 25,
                         kern=kp2, disk=pimg)
            check("kushpersist populate finished",
                  "kushpersist-populate-done" in out, out[-800:])
            check("kushpersist populate clean", "EXC " not in out, out[-800:])
            # the sync line reports the committed image and generation now,
            # so the oracle pins that shape instead of the bare word
            check("kushpersist sync acked", "\nsynced " in out and ", generation 1\n" in out,
                  out[-800:])
            out = shboot(["cat /note", "write /second two456", "sync",
                          "exit"], 25, kern=kp2, disk=pimg)
            check("kushpersist verify finished",
                  "kushpersist-verify-done" in out, out[-800:])
            check("kushpersist verify clean", "EXC " not in out, out[-800:])
            check("kushpersist cat persisted", "persisted123" in out, out[-800:])
            m = re.search(r"fails (\d+)", out)
            check("kushpersist all assertions pass", m and m.group(1) == "0",
                  out[-800:])
    # exceptions
    for prog, vec in (("kxexc_pf.holy", "EXC 14"), ("kxexc_de.holy", "EXC 0")):
        kx = os.path.join(d, "kx.elf")
        rc = build_xkernel(os.path.join(ROOT, "kernel", prog), kx)
        check(f"{prog} build clean", rc == 0)
        if rc == 0 and QEMU is not None:
            out = boot(kx, timeout=8)
            check(f"{prog} reports {vec}", vec in out, out[-800:])
    # raise-halt hardening (C15): the pre-restructure kxhci raises an
    # unknown-variable error on the second init. Before the data/fill
    # alignment fix, the descending qword poison fill could straddle an
    # unaligned global and slip 0x0B<<32 past the guard, ending in a wild
    # deref (CR2=RAX=0x0000000b00000000) with no message. The kernel must
    # print `error:` and halt instead.
    fixd = os.path.join(d, "raisehalt_fix")
    os.mkdir(fixd)
    shutil.copyfile(os.path.join(HERE, "xkernel", "xkernel_raisehalt_kxhci.holy"),
                    os.path.join(fixd, "kxhci.holy"))
    old_hspath = os.environ["HSPATH"]
    os.environ["HSPATH"] = (fixd + os.pathsep + os.path.join(ROOT, "kernel")
                            + os.pathsep + old_hspath)
    try:
        kr = os.path.join(d, "kraisehalt.elf")
        rc = build_xkernel(os.path.join(HERE, "xkernel", "xkernel_raisehalt.holy"), kr)
    finally:
        os.environ["HSPATH"] = old_hspath
    check("raisehalt build clean", rc == 0)
    if rc == 0 and QEMU is not None:
        out = boot(kr, timeout=20, until=("error:", "P6B DONE"),
                   qargs=["-machine", "q35",
                          "-device", "qemu-xhci,id=xhci",
                          "-device", "usb-kbd,bus=xhci.0",
                          "-device", "usb-mouse,bus=xhci.0"])
        # The stale-global read that raises under the IR backend resolves
        # silently under the retained-AST reference (pre-existing backend
        # difference test_kernel_ir.py re-runs this file through), so the
        # strict poison-guard discrimination is IR-only; the AST leg just
        # proves the boot does not fault.
        if getattr(build_xkernel, "__name__", "") == "build_xkernel":
            check("raisehalt reported error", "error:" in out, out[-800:])
            check("raisehalt did not complete", "P6B DONE" not in out,
                  out[-800:])
            check("raisehalt did not fault", "EXC " not in out, out[-800:])
        else:
            check("raisehalt (ast) completed", "P6B DONE" in out, out[-800:])
            check("raisehalt (ast) did not fault", "EXC " not in out,
                  out[-800:])
    if QEMU is None:
        print("skip boot tests: missing qemu-system-x86_64")
        if ql.required():
            raise SystemExit("FAIL xkernel: the boot tests did not run, "
                             "qemu-system-x86_64 is missing")

print(f"{total - fails}/{total} passed")
sys.exit(1 if fails else 0)
