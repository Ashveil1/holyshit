# exit codes

What a program leaves behind when it stops, and what the host does with it.

## The rule

An uncaught runtime error exits 70, except the tagged-Int overflow trap which keeps exiting 97 as its own documented code. Both are runtime failures and a driver can treat 70 and 97 together as "died rather than said it failed", while 0-255 minus those two are the program's to use.

A program that exits 70 on purpose is indistinguishable from one that crashed. The shell says which it thinks happened and a driver should read the code, not the annotation.

70 covers every error the language itself reports, whether the program died at runtime or never started because the source does not parse. That is deliberate: the native route compiles through an hs-written compiler that reports a parse failure and a codegen failure the same way, so a driver cannot be told "this file is broken" apart from "this program died" without inventing a distinction the implementations do not have.

The rest of the numbers belong to the driver rather than the program: 1 when it cannot read or use the source at all (a missing file, a corrupt bundle, a tool like `hs check` or `hs test` reporting its own outcome), 2 for usage. Nothing else is reserved.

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

The same rule is implemented on every execution path: the interpreter, the IR interpreter, the IR-lowered x64 build (`hs run` uses it by default), the legacy AST x64 build, and the self-hosted interpreter the parity suites compare against. A freestanding kernel build refuses the builtin by name, because a kernel has no process to exit:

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
