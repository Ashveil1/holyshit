# Running the suites locally

`tests/run_all.py` discovers `tests/test_*.py`; a suite that boots QEMU is in
`QUICK_SKIP`, so the quick run never covers it and only the full run does.

## The CI gate, and why the full run is two shards

CI runs the gate as three jobs: `quick` (every suite except the pinned QEMU
ones), `full` (the required QEMU pre-steps), and `full-suites`, which is the
whole gate in two shards. A merge gate is **every shard green**, not "the full
job green".

The split exists because one job outgrew what a hosted runner allows. GitHub
cancels a job at 6 hours; run 49639151013 on 2026-12-16 was cancelled at 6h00m
with `test_xkernel.py` and `test_zlib.py` still to go, after 5.4 hours of
measured suite time. A cancelled job is neither a pass nor a failure, so it
cannot gate anything, and the gate had been sitting at 5h18m on the last green
run before that. `--shard K/N` takes the K-th of N interleaved slices (index
mod N) of whatever the invocation would otherwise run, so the slow pinned QEMU
suites at the end of the order spread across the shards instead of piling into
the last one.

What keeps a sharded gate as strong as one run:

- `tests/test_run_all_suites.py` asserts the partition: every discovered suite
  in exactly one shard, none missing, none doubled, for N = 2 and N = 3, and a
  `--shard` value that selects nothing exits non-zero instead of reporting a
  green run over zero suites.
- The shard counts are in each job's log line (`shard 1/2: 132 of the suites
  this run would otherwise have taken`) and in the closing line.
- On the timings from run 49639151013 the two shards are 2.9 h and 2.4 h, so
  each has better than two hours of headroom under the limit. If a shard ever
  gets close to 6 hours, say so and rebalance; do not add a third shard quietly.

Locally, run the gate whole: `python3 tests/run_all.py`. Sharding is only for
fitting the CI limit, and a local single run is the stronger evidence.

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
