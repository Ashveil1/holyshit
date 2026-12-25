# Running the suites locally

`tests/run_all.py` discovers `tests/test_*.py`; a suite that boots QEMU is in
`QUICK_SKIP`, so the quick run never covers it and only the full run does.

## The CI gate, and why the full run is two shards

CI runs the gate as three jobs: `quick` (every suite except the pinned QEMU
ones), `full` (the required QEMU pre-steps), and `full-suites`, which is the
whole gate in two shards. A merge gate is **every shard green**, not "the full
job green".

`quick` gates every pull request; the shards run on a push to master and on the
nightly, and a manual dispatch can ask for them on a pull request whose change
warrants it - which is defined in "Which changes need the shards before they
merge" below. Two pull requests that are each green on their own head are not a
statement about what is on master, so "master is green" means the post-merge
shards on the current head. They do not block the merge they follow; a red
post-merge shard is simply the top of the queue, and the fix is the gate or the
code, never switching the run off.

Because master is linear, a green post-merge run covers every merge beneath it:
the newest green run on master is the evidence for all of them, and a run that
a later merge has superseded is cancelled rather than kept to prove one merge on
its own. A red run on master stops the queue where it is, because the newest run
then no longer covers what is under it, and nothing in a red run says which
merge did it.

## Which changes need the shards before they merge

`quick` is a latency optimisation, not the gate. A suite pinned out of it is
covered by the shards only, so a pull request whose change reaches one of those
suites needs a dispatched full run on its own head before it merges - a green
`quick` says nothing about it. `gh workflow run ci.yml --ref <branch>` is how to
ask for one: the shards run on a push to master, the nightly, and a dispatch,
and a dispatch is the only one of the three available on a pull request.

The `full-evidence` job on the pull request is what enforces this, so the rule
is not something a person has to remember. It runs whenever
`scripts/ci-areas.py` says the changed paths can reach a pinned suite, asks the
API for the `full-suites` jobs on the exact head SHA, and fails the pull request
unless every one of them is `success`. The head SHA and not the branch, so a
push invalidates the evidence; `success` and not "ran", so a skipped or
cancelled shard cannot stand in for a green one. The job is a snapshot, so the
order is: dispatch the shards on the head, and when they are green re-run the
`full-evidence` job (`gh run rerun <run-id> --failed`). It does not wait for
them, because a job that waits holds a runner for hours to learn one bit.

The paths whose tests live in `QUICK_SKIP` today:

- `kernel/` - the kernel corpus (`test_xkernel.py`, `test_kernel_ir.py`) and
  the allocator gate (`test_kpm.py`), all of which boot QEMU
- `x64gen.py`, `irx64.py`, `ir.py`, `interp.py` - the compiler sources the
  corpus compiles through
- `selfhost/` - the backend that the port and seed gates build with

That list is a proxy for coverage, and a proxy rots: it is only right while it
matches `QUICK_SKIP`. When a suite is pinned out of quick, add its path in the
same commit, because from that commit the quick run is no longer evidence for
it and the merge rule is the only thing that would notice.

This is not hypothetical. `#639` gave the page allocator an allocation hint,
changed which frame `free` hands back, and went in green: its pull request ran
`quick`, which does not run the kernel corpus, while `kernel/kpmmtest.holy`
asserts the reuse contract. The failure showed up on the next push to master,
as `FAIL the freed frame comes back first` in both `test_kernel_ir.py` and
`test_xkernel.py`, and stopped the queue. The gate that decides whether a
change may land has to know what that change can break.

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

## Gates about gates

`tests/test_gate_selfcheck.py` exists because two gates in this tree stopped
testing what they claimed and stayed green while doing it. It checks two shapes:

- an embedded `.holy` program that defines `main()` and never calls it. The
  language does not call `main`, so such a program prints nothing on every
  route, and any assertion about its output fails for a reason unrelated to what
  the suite tests. `tests/test_ticks_x64.py` had exactly that in its control.
  A suite that legitimately embeds an uncalled program (one that must fail to
  compile, say) goes in the `ALLOW` table with a one-line reason, so the entry
  can be audited instead of inherited.
- a committed generated artifact with no gate that rebuilds it. The manifest
  maps each artifact to the command that regenerates it and the suite that must
  invoke that command; an artifact that says it is generated but has no entry
  fails, and so does an entry whose suite stops invoking the builder. This is
  how `selfhost/be/irbuild.holy` was found: `scripts/mkirbuild.py` generates it
  and no suite ran the generator.

Its limit, and this belongs with the gate: both checks are text-level. They
prove a suite mentions the builder, not that the built thing is what gets
asserted. A suite can pass this and still compare the wrong bytes. It catches
the two mechanical mistakes cheaply; it does not replace reading a gate before
trusting it.

### What the audit of 2026-12-16 found

Two classes of bad gate, both green while testing nothing:

1. a gate that compares an artifact it never builds or runs;
2. a gate whose own probe stopped testing what it claims.

Found and fixed: `tests/test_mkbe_pipeline.py` compared `be.holy` without
compiling it (it compiles it now); `tests/test_ticks_x64.py` ran a control that
could never print; `tests/test_run_auto_fallback.py` used `ticks()` as its
example of a program outside the x64 subset, so it stopped reaching the gcc arm
once ticks landed there; `bench/run.py` called `a19_dict_benchmark` DIFFERENT
because a19 had no `.py` twin and had only become buildable; `selfhost/be/irbuild.holy`
was generated and had no gate at all; and the AST path of the hs kernel linker
rested on two implementations agreeing byte for byte, with no boot of either.

Two questions to ask of any new gate, and of any gate you are about to trust:

- If the artifact this gate compares were wrong but consistent, would the gate
  still pass?
- If the gate's own probe or example were wrong, would the gate notice, or
  would it fail for a reason that points somewhere else?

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

## Probes

Two traps that cost real time on the shell lane:

- The suites boot `kernel/kshellusb.holy`, the USB-keyboard shell image. A
  probe built against `kernel/kshell.holy` (the PS/2 image) boots, prints its
  banner and then ignores every typed key, which reads exactly like a hang.
- A probe should print before and after the thing it tests. A program that
  only prints the result cannot be told apart from one that hung, and a
  failure then gets blamed on the wrong half of the code.

## Two rules for gates, paid for twice

- One assertion across every path a field appears on. A field that reports on
  more than one path gets a single case that runs every path and compares the
  field, so a meaning that drifts shows up as a disagreement. Asserting each
  path on its own is how `ran` meant "lines attempted" on a `-k` run and
  "lines completed" on a stopped one, with every test passing.
- A number only with the command that rederives it. "62 refusal messages"
  was measured once and wrong one commit later. Either state the shape without
  a count, or print the command that produces the number next to it, as here -
  at this commit, `rg -o 'bad\("' kernel/uush.holy | wc -l` gives 81 call sites
  and `rg -o 'bad\("[^"]*"' kernel/uush.holy | sort -u | wc -l` gives 63
  distinct literal messages. Both change whenever a refusal is added, which is
  the point.

## An enumeration assertion is a claim the set will not grow

Two gates went red on 2026-12-18 on runs where nothing was wrong with the code,
and both were assertions that enumerated cases instead of checking them:

- `opcode_refusals()` in `kernel/kahcicheck.holy` tries all 256 opcodes and
  requires `issue()` to refuse every one except IDENTIFY and READ DMA EXT.
  Adding WRITE DMA EXT did not break the driver; it broke the assertion, and
  the sweep then sent a real write of the payload to LBA 0 because it had no
  idea the new opcode existed.
- `tests/test_ahci.py` asserts the exact number of `ok` lines the check program
  prints - 31, 29 and 31 in three places. Three new expectations made them 34,
  and a run that ended `AHCI DONE 0` with every line ok failed anyway.

Assert the lines that must be there and the lines that must not. Where a count
is unavoidable - "every other opcode is refused" has no list to name - put the
reason next to it and the way to rederive it, as the section above says. And
when a commit adds an `expect()` to a kernel check program, grep the tests for
a count of that program's output before pushing: the three above were in the
same file as the program being edited.

## A report line that only reaches the serial port is not a report

Five kernel report lines were written with `print` in images that have a
screen - B55's four display lines, then B58's three usb and input lines - and
each one cost a review to find. The line existed, the log said it, and the
screen a person was looking at did not. On the trial laptop the photograph of
that screen is the only evidence we get, so this is not a cosmetic slip: a
machine whose keyboard bound but was ignored would photograph as a healthy
boot.

`put()` is the user console: the framebuffer when there is one, the serial port
otherwise. `say()` writes both, and it is what a kernel's own report line uses.
`tests/test_report_channel.py` checks the class statically in every kernel that
imports `kdisplay`: a `display:`, `disk:`, `usb:`, `acpi:`, `input:` or
`SHELL VOLUME` line may not reach `print`, whether it is a literal, a name
holding one, or a line returned by `kdisplay.line()`; and a report line that is
computed and never emitted fails too. It fails rather than skipping when it
cannot resolve a print, and a self-test proves it still catches each shape.

The same question applies to the other direction: an assertion that counts a
report line in the serial log needs to know which channel it is reading and
what else writes there. `say()` writes one copy to each channel, so a count of
`say` lines in the serial log is a count of lines, not of screens.

## The runner's QEMU is not your QEMU

CI runs on `ubuntu-latest`, which is Ubuntu 26.04 and QEMU 10.2; a developer
box on 6.2 is two major versions behind. `-no-acpi` was removed in QEMU 10, so
`tests/test_acpi_scan.py`'s absent leg - the one that proves a machine with no
ACPI tables still prints its line - was rejected at launch and had never run
in CI. It read as a boot failure because the suite discarded QEMU's stderr;
with the stderr kept, the answer was one line: `-no-acpi: invalid option`.

Two rules follow. A suite that starts QEMU reports QEMU's exit code and the
tail of its stderr on every failure path, so a launch failure cannot look like
a boot failure. And a green local run says nothing about a QEMU option that
exists on one version and not another: prefer the spelling that works on both,
and when a leg has never been seen green on the runner, treat it as unrun
rather than as passing.

## An assignment re-scopes every read in the function

The kernel backend decides a name is local if the function assigns it anywhere,
so adding one `frame_ = 0` to a function that had only ever read the module
global turned every earlier read of `frame_` into a read of an unassigned local:
`error: unknown variable 'frame_'`, raised before the boot reached anything. The
interpreter accepts the same function in silence - it makes the name local and
the write goes nowhere - so the first sign is three booted tests going red.
If a function assigns a module global, put a `global` line at the top of it, and
read the function for that before pushing rather than after.

## A typed command is a flake surface

The QEMU harness sends a command as individual key events with 0.6 s between
them, so every character is a chance for a loaded runner to drop or double a
keystroke. `echo quiet $quiet` reached the shell as `quiuiet` on #590: nothing
was wrong with the code, every line before it passed, and the gate went red
anyway. Keep a typed command short, and put anything with real content in a
script on the ramdisk (`sh /q2.txt`), where it is read from the disk image and
no keystroke can reach it. A typed line longer than a command name and one
argument is a flake waiting for a busy runner.

## A mechanical conversion needs a mechanical check of its own invariant

B62 moved 58 suites onto one launch helper. The diff looked uniform - each
suite lost its `Popen`, its wait loop and its teardown, and gained a `launch()`
and an `alive()` - and reading it file by file was the wrong instrument: three
suites built their argv starting with the QEMU binary and then handed the whole
list to `launch()`, which prepends the binary again. QEMU's answer was
`Could not open '/usr/bin/qemu-system-x86_64': Permission denied`, which reads
like a permissions problem on a path nobody meant to open. The first gate found
it, not the review.

Two things follow. When a change is mechanical, state the invariant it has to
satisfy and check it mechanically across the whole set - here, "every call
passes the arguments after the binary", which is one grep over every call site
and its assignment. A uniform-looking diff is exactly where the non-uniform
files hide, because the eye stops checking what it has already agreed with.
And put the invariant in the code rather than in the review: `launch()` now
refuses a doubled binary with a message naming the mistake and the fix, so the
next conversion cannot be written that way and pass.

## An intermittent failure is a named failure

`tests/test_agent_state_import.py` failed once on master and passed on the
re-run, and both halves are recorded here so the next red on it is the second
occurrence rather than the first:

- assertion: `a retried import exits 0: got 70 want 0`
- failed: run 51609749087, shard 2, job 159518815811, attempt 1, head f1b4f60,
  2026-12-24
- passed: the same run, attempt 2, job 159665619024, same head
- and it passed on the same tree in another branch's dispatch (run 51610003630,
  both shards), which is what made it safe to call intermittent rather than a
  regression from the merge underneath it

The suspect is the retry path in the import: the suite kills the repl while it
is moving the old state and then retries, and the retry exited 70 instead of 0.
That window is the one a real user hits after an upgrade that dies mid-import,
which is why this is worth naming rather than shrugging at - a crash there is
worse than a flaky assertion. If this suite goes red on that assertion again,
it belongs with the import_legacy work, not a fresh diagnosis.
