# exit codes

What a program leaves behind when it stops, and what the host does with it.

## The rule

An uncaught runtime error exits 70, except the tagged-Int overflow trap which keeps exiting 97 as its own documented code. Both are runtime failures and a driver can treat 70 and 97 together as "died rather than said it failed", while 0-255 minus those two are the program's to use.

A program that exits 70 on purpose is indistinguishable from one that crashed. The shell says which it thinks happened and a driver should read the code, not the annotation.

70 covers every error the language itself reports, whether the program died at runtime or never started because the source does not parse. That is deliberate: the native route compiles through an hs-written compiler that reports a parse failure and a codegen failure the same way, so a driver cannot be told "this file is broken" apart from "this program died" without inventing a distinction the implementations do not have.

The rest of the numbers belong to the driver rather than the program: 1 when it cannot read or use the source at all (a missing file, a corrupt bundle, a tool like `hs check` or `hs test` reporting its own outcome), 2 for usage. Nothing else is reserved.

## A name nothing defines

An undefined name is a static error, on every route. `hs check` and `hs build` refuse it, and so do `hs run` (before it picks a backend) and the reference interpreter (before it executes anything): the driver prints the same message, naming the file, the line, the name and what was looked at, and exits 1 - the source was refused, so the program never started and the language never reported anything.

That is one rule rather than a per-backend one on purpose. A try block does not make a name exist; it only says the program is prepared to handle a failure there, so carving out try bodies would put the hole exactly where error handling lives. The run-time `unknown variable` message still exists and still exits 70, for the two cases it really covers: a name that is defined in the file but was never assigned on the path taken, and a repl session, where a name may legitimately arrive on a later line.

The JIT and x64 backends have their own drivers, so invoking the bootstrap seed directly bypasses the check. Everything the `hs` CLI offers is covered.

## Contract failures

A failed `requires` or `ensures` clause ([contracts.md](contracts.md)) exits
70. It is an error the language reports, so it falls under the rule above and
gets no number of its own: the program ran and the language stopped it, and
the message on stderr says which clause failed and with which values.

## `exit(code)`

```holy
print "before"
exit(3)
print "never runs"
```

`exit(code)` takes an Int in 0..255 and stops the program immediately, from anywhere, including a nested call:

```holy
def inner(c):
  exit(c)

def outer():
  inner(2)

outer()      # the process leaves with 2
```

It is a builtin like any other, so it can be passed around (`f = exit; f(7)`), and it cannot be caught: an `exit` is not a language error, so no `try` block and no internal handler sees it. `try: exit(5) except: print "caught"` prints nothing and exits 5.

A code outside 0..255, or something that is not an Int, is a language error like any other:

```
error: exit code 256 outside 0..255 at line 1
error: exit wants exit(code) with an Int in 0..255 at line 1
```

## Where it runs

The same rule is implemented on every execution path. Six of them run Holy programs, and a change to what the language does with a program's exit status is not finished until all six agree:

| # | Path | What runs it | Where it is gated |
|---|------|--------------|-------------------|
| 1 | Tree-walking interpreter | `interp.py` | the `reference` side of `test_unbound_read_routes.py`, `test_irinterp.py`, `test_ir.py`, `test_ir_params.py`, `test_ir_unbox.py` |
| 2 | IR interpreter | `ir.run_module` in `ir.py` | the `reference-ir` side of `test_unbound_read_routes.py`, `test_ir.py` |
| 3 | IR-lowered x64 | `x64gen.build_x64` on an `irx64.py` module, the default for `hs run` | `ir-x64` in `test_unbound_read_routes.py`, `test_irx64_text_errors.py`, `test_native_cc.py`, `test_run.py`, `test_run_auto_fallback.py`, `test_native_bundle.py`, `test_program_exit.py` |
| 4 | AST x64 | `x64gen.build_x64_ast`, the front end that skips the IR | `ast-x64` in `test_unbound_read_routes.py`, `test_program_exit.py`, `test_utf8_decode.py`, `test_rawbytes.py`, `test_jsonbytes.py` |
| 5 | Self-hosted interpreter | `selfhost/be/irinterp.holy`, built by `scripts/mkbe.sh` and run from the pinned seed `bootstrap/hs-hosted-x86_64` | `test_irinterp.py`, which compares its exit codes against `interp.py` program by program, `hs-interpreter` in `test_unbound_read_routes.py`, `test_native_interp_command.py`, and the `arm64-port` job, which boots the same binary under QEMU |
| 6 | JIT driver | `selfhost/be/jit_run.holy`, the `jit` backend of `hs run` | `test_golden.py`, which freezes exit code, stdout and stderr byte for byte, and `test_jitrun.py` |

The parity suites are what make the six a rule rather than an intention: `test_unbound_read_routes.py` runs the same program on six labelled routes and diffs exit code, stdout and last stderr line, and `test_irinterp.py` diffs the interpreter against the self-hosted one. A path that is not in a parity suite drifts silently, which is how the self-hosted interpreter kept reporting an unreadable source as 70 after the rest of the tree settled on 1.

Two more surfaces see language behaviour but are not among the six. The optional gcc-backed `hs run --backend native` route is compared as `gcc-native` in `test_unbound_read_routes.py` when gcc and `gc.h` are present. A freestanding kernel build refuses the builtin by name, because a kernel has no process to exit:

```
error: exit not in x64 subset: a freestanding kernel has no process to exit at line 3
```

That is the same subset refusal `scall` and `argv` get, and it is a compile error rather than a runtime surprise.

## What the shell says

The kernel shells print `program exit NAME CODE` when a program started with `run` comes back, and append ` (runtime error)` when the code is 70:

```
sh> run /bin/ex1
program exit /bin/ex1 1
sh> run /bin/crash
before the crash
error: division by zero at line 2
program exit /bin/crash 70 (runtime error)
```

The line is not the only way to read it. `run` replaces the shell, so the code survives into the shell that starts next: it asks once, before the first prompt, through the additive `SYS_LASTEXIT` (101), and seeds `$status` with the answer. A driver can therefore ask the next prompt what happened instead of scraping the line, and `$status` is 70 there exactly when the program died rather than said it failed. One case is lost on the way: a program that exits 3 reads as having said nothing, because 3 is what falling off the end leaves behind.

## The gates

`tests/test_program_exit.py` boots one session per backend with four programs in `/bin` and asserts the four lines against each other:

```
program exit /bin/ex0 0
program exit /bin/ex1 1
program exit /bin/exn 2
program exit /bin/crash 70 (runtime error)
```

It also asserts that a program that exited did not run its next line, that the `1` line carries no annotation, and that the freestanding build refuses `exit()`. `tests/test_irinterp.py` compares seven exit-code programs between the interpreter and the self-hosted one, and `tests/test_std_list.py`, `test_std_str.py`, `test_std_fmt.py`, `test_irbuild.py` and `test_iropt_hs.py` run their failure paths at 70.

## The observable change

A program that ran and died exits 70 where it exited 1 before, and so does a source that does not parse. Anything that classified a program's failure by `rc == 1` needs `rc == 70`. Only the driver's own failures (it cannot read the source, the bundle is corrupt, a tool is reporting its own result) still exit 1, and the overflow trap still exits 97.
