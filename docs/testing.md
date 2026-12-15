# Running the suites locally

`tests/run_all.py` discovers `tests/test_*.py`; a suite that boots QEMU is in
`QUICK_SKIP`, so the quick run never covers it and only the full run does.

## QEMU from an unpacked prefix

When QEMU and GRUB are unpacked into a private prefix instead of installed
(`apt-get download` plus `dpkg-deb -x`, which is how the sandbox runs them),
two exports decide whether a suite can boot at all:

- `QEMU_MODULE_DIR` must point at the extracted module directory, for example
  `<prefix>/usr/lib/x86_64-linux-gnu/qemu`. Without it QEMU aborts before the
  guest starts with `accel_init_ops_interfaces: assertion failed: (ops != NULL)`,
  because the accelerator module is not on the path it was built with.
- `HS_TEST_GRUB_DIR` must point at `<prefix>/usr/lib/grub/i386-pc`, the
  directory that holds `modinfo.sh`, not at its parent. Pointing at the parent
  makes `grub-mkrescue` exit with
  `modinfo.sh doesn't exist. Please specify --target or --directory`.

Both failure modes are quiet in the way that costs an afternoon: the second one
produces an ISO with no El Torito record, so QEMU runs, the serial stays empty
and the suite reports a missing shell prompt instead of a bad image. If a boot
suite fails with an empty serial and QEMU is still alive, check the ISO first:

    xorriso -indev shell.iso -report_el_torito plain | grep -i 'el torito'

No El Torito line means the image was never bootable.

## One suite at a time

Run one suite per log file, named after the suite. Two suites writing to the
same log interleave their output and none of it can be attributed to a suite,
so it is not evidence.

## Generated files

Three documentation artifacts are generated from the sources that describe
them. `tests/test_generated_current.py` runs each generator, compares the
output with the committed file, and restores the tree, so a stale file fails
on every run rather than passing on the second one:

- `docs/errors.md` from `scripts/gen_errors.py`
- `docs/api.json` and `docs/builtins.md` from `scripts/gen_api.py`
- `selfhost/lspdata.holy` from `scripts/gen_lspdata.py`

`selfhost/be/be.holy` is generated in the same way but is deliberately not in
that gate. It is the Holy translation of `x64gen.py` and `irx64.py`, produced
by `scripts/mkbe.sh`, and `tests/test_mkbe_pipeline.py` is what enforces it.
Regenerating a 15k-line file on every gate run costs more than the check
buys, and a suite already runs the whole pipeline.

So: any change to `x64gen.py` or `irx64.py` has to regenerate `be.holy` in
the same pull request, even a change that emits identical machine code,
because the file tracks the source text. When that is missed the suite fails
with rejected hunks and offsets rather than a message naming the cause; run
`sh scripts/mkbe.sh` and commit the result.

`selfhost/be/postport.patch` is in the same boat and is easy to miss. It is the
maintained adaptation patch `mkbe.sh` applies after the translation, and its
hunk context carries pygen's generated temporary names (`_t14997` and the
like), so adding or removing code anywhere above them renumbers the context and
the patch stops applying. The symptom is the same unhelpful one: `2 out of 115
hunks FAILED -- saving rejects to file selfhost/be/be.holy.rej`, with no
message naming the patch or the cause. Regenerate it against the new
translation rather than hand-editing temporary numbers:

    sh scripts/mkbe.sh                       # translates, formats, fails to patch
    # apply the pipeline's steps by hand up to the format step, then:
    diff -u <formatted-but-unpatched> selfhost/be/be.holy

then confirm `sh scripts/mkbe.sh` leaves `be.holy` byte-identical with no
rejects, which is what `tests/test_mkbe_pipeline.py` checks.

Reproducing the file is necessary but not sufficient, which is why
`tests/test_mkbe_pipeline.py` does both: it regenerates `be.holy` and compares
bytes, then builds the compiler from it with the same command the arm64-port
job runs. A be.holy that regenerates perfectly can still be broken - a
duplicated method once left the module uncompilable while a bytes-only check
stayed green - so if you want the check without the suite:

    HSROOT=$PWD HSPATH="$PWD:$PWD/kernel:$PWD/selfhost:$PWD/selfhost/be" \
      bootstrap/hs-hosted-x86_64 selfhost/be/kernel_ir.holy /tmp/compiler-check
