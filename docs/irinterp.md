# IR interpreter tier (written in holyshit)

`selfhost/be/irinterp.holy` executes the IR from `irbuild` directly, in hs, with no
code generation and no Python. Program values are plain hs values, and the
structure follows the Python reference executor in `ir.py`. Runtime errors are
re-lined to the failing instruction, so stderr matches `interp.py`.

`selfhost/be/irinterp_run.holy SOURCE [args]` is the driver. Build it with the
pinned seed: `bootstrap/hs-hosted-x86_64 selfhost/be/irinterp_run.holy OUT`.

`selfhost/repl.holy` is a native read-eval-print session built on the same
executor. Build it with `python3 hs.py xbuild selfhost/repl.holy -o hs-repl`
(or the pinned seed). On a non-tty stdin it runs the same protocol as
`python3 interp.py --repl` (multi-line defs, one shared context across
statements, display of non-null results, errors reported then the session
continues) with byte-identical stdout; on a tty it shows the `hs>`/`...`
prompts and a banner.

Supported: the dynamic core (variables, closures, calls, lists, dicts, slices,
iteration, try/except/finally, raise, print), `import` (including dotted module
paths and package shells) with `attr`/`setattr` on modules, and the builtins
`len str int float range append split find join has contains keys values`,
plus the file (including `write_bytes`), env, argv, input, json and system builtins.
`unsafe` blocks execute too: struct declarations, the `s*` IR ops, pointer
arithmetic and the memory builtins (`alloc`, `load8`/`load32`/`load64`,
`store8`/`store32`/`store64`, plus the `as_int`/`as_ptr` casts) run
against a 1 MiB guest memory arena with the same bounds and null checks as
`interp.py`. Unsafe words follow the native boxing boundary: guest I64/U64
values wrap as host 64-bit words inside unsafe code, and boxing one into a
safe Int truncates to the 62-bit signed range (`2^61-1 + 1` boxes to
`-2^61`), where `interp.py` keeps exact big integers. Outputs inside the
62-bit range are byte-identical. The import graph is
walked statically at preflight (parse + irbuild only, no execution), so modules
using unsupported ops are still refused before any output; missing, broken or
circular imports reproduce interp.py's rc-1 errors at runtime.

Refused up front (rc 3, `error: irinterp: unsupported ...`, before any output):
`ffi`, and builtins outside the
subset when the program uses one without binding it. These are the next steps.

`tests/test_irinterp.py` runs every `tests/*.holy` through `interp.py` and the
driver and compares exit code, stdout and stderr byte for byte (87 programs
match; 11 are pinned as refused; `t_load64` is a documented 62-bit vs 64-bit
Int divergence).

Callable values now use opaque host closures, not guest Dict records. Ordinary
guest Dicts containing `hs_ir_fn` or `hs_ir_builtin` remain Dicts. Module values
also use opaque handles rather than tagged guest Dicts. This
is not a sandbox or a claim of full callable display/container-operation parity.

On arm64, the test builds a native driver with `a64build.py` as stage0,
then executes each program in the hs interpreter. The driver uses the shared
Linux syscall exit path, with no dynamic libc dependency. On x86-64, test the
same AArch64 path explicitly with:

```sh
python3 tests/test_irinterp.py --arm64-qemu /path/to/qemu-aarch64
```

Both paths must preserve all 85 corpus classifications (including refusals and
the documented Int-width divergence). Neither route introduces a JIT.

## Python-free source command

On Linux x86-64, `scripts/run-interp-native.sh SOURCE [args...]` checks the
pinned compiler seed, builds the hs interpreter in a temporary directory and
executes the source through it. No Python/gcc is used. Source paths/arguments
may contain spaces; imports resolve from the source directory and HSPATH.
The command preserves stdout, program arguments, environment and exit status,
and removes its temporary driver on controlled success/error. Unsupported
programs refuse up front with rc 3, without switching to Python or AOT.
This rebuilds the interpreter per launch; it is not a cached or JIT command.
The shell launcher currently uses the x86-64 seed, while native arm64
interpreter execution remains available through its tested stage0 build path.

## Builtin argument counts

The hs interpreter checks all 32 supported builtin argument counts before
indexing the guest argument list or invoking a host builtin. It no longer
ignores extra arguments, reports host index errors for missing arguments, or
accepts a prompt for the no-argument `input()` builtin. Errors retain the
source call line and match the reference for caught and uncaught calls.

The parity gate includes 124 wrong-count cases through builtin aliases,
covering too few/too many arguments and both exception paths, in addition to
the existing 85 corpus classifications. This is argument-count parity, not a
claim that every builtin type/error edge case is covered.

Float conversion rejects nonnumeric, nonstring guest values before entering
the host conversion helper. Null/List/Dict/callable errors retain their guest
type names instead of accidentally converting the host error text. Twenty
additional alias conversion cases cover caught/uncaught failures and existing
valid Bool/Int/Float/Str conversions, for 229 total parity classifications.

Executed module frames and synthetic package shells belong to each interpreter
state. Two states importing the same module now initialize independent guest
globals and function registrations. Imports repeated within one state still
reuse that state's module. The regression interleaves two states and checks
counter results 2, 2, 3. Parsed-module metadata remains a process cache; this
change does not promise source reload, concurrent execution or a sandbox.

## Variable binding state

Frame binding metadata is now separate from guest values. A guest string equal
to the former `u0004IRUNBOUNDu0004` marker is an ordinary string in assignments,
parameters, globals and containers. Unbinding an exception name clears its
binding flag instead of storing a guest-visible sentinel. All interpreter-owned
frame writes use the same binding helper. The parity gate adds five focused
cases, including exception-name cleanup, for 235 total classifications. Existing
hot-leaf 53/53, profiling 11/11 and native interpreter command 5/5 gates remain.
Callable/module collision fixes are described below; binding metadata alone
does not establish a sandbox.

Module attribute reads also consult binding metadata. An exception name cleared
at module scope is absent through `module.name`, rather than exposing its stale
stored value; explicit later attribute assignment binds it again. Two further
caught/uncaught parity cases cover the missing-attribute error and rebinding,
for 237 total classifications. This closes the module-attribute path of the
binding-state fix, independent of the handle representation described below.

## Opaque callable handles

Guest function and builtin metadata is held behind interpreter-owned host
closures. Only the interpreter unwraps these handles. A guest Dict cannot gain
call authority by naming an internal key, and indexing or assigning into a
handle reports the guest Func/Builtin error rather than exposing metadata.
Closures, aliases, container-held callables and hot dispatch retain their existing
behavior. Eighteen focused cases compare key-shaped guest Dict calls, display,
conversion, equality and length, plus valid captured calls and attempted handle
index/mutation, for 255 parity classifications. Native arm64 is a required CI
gate. Broader callable/module display and operations remain separate work.

## Opaque module handles

Imported modules and synthetic package shells now keep their metadata behind
interpreter-owned host closures too. Guest Dicts with `hs_ir_mod` stay ordinary
Dicts. Attribute reads/writes unwrap only recognized module handles; index or
mutation attempts cannot expose their internal frame. Module aliases, display,
explicit attributes, dotted packages and independent-state imports retain parity.
Fourteen focused cases cover shaped Dict operations and actual module handles,
including invalid calls/index/mutation, conversion and alias attribute writes,
for 269 total classifications. This is not a sandbox or full operation parity.

## Callable and module display

`print` and `str()` now use guest display rules for opaque handles: functions
show `<func name>`, builtins `<builtin name>` and modules `<module name>`.
Nested List/Dict display walks their guest contents in order rather than
printing host closure objects or internal metadata. Function handles retain
the source display name when created. Eight focused cases cover direct and
nested handles, closures, aliases and ordinary tag-shaped Dicts, for 277 parity
classifications. Cyclic containers, deep recursion and other handle operations
are not new guarantees of this change.

`len()` and `int()` errors now use the guest handle's kind rather than the host
closure's Func kind. Builtin and Module errors retain their names and source
lines, with twelve caught/uncaught cases across Func/Builtin/Module, for 289
parity classifications. Valid conversions and other operation limits are
unchanged; this does not claim all handle error edges are covered.

Slicing Func/Builtin/Module handles now rejects them before evaluating implicit
length bounds, preserving `cannot slice <guest kind>` for all four bound forms.
Twelve focused caught-error cases bring parity to 301 classifications. This
closes a reproduced host-Func/len error leak, not all slicing edge cases.

Failed arithmetic, bitwise, comparison and unary operations now translate opaque
handle errors to guest Func/Builtin/Module kinds. Checks run only after a host
operation raises, leaving normal scalar and equality/truth paths unchanged.
Three programs compare 102 operator expressions, including both operand orders,
negation, complement, truth and equality controls, for 304 parity classifications.
This is bounded handle-error coverage, not all operand combinations.

`contains()` rejects handle containers and handle needles in Str containers
with their guest Func/Builtin/Module kind. Twelve caught/uncaught errors plus
one List-handle identity and valid Str/Dict control program bring parity to 317
classifications. This fixes membership error names, not JSON serialization or
all remaining builtin type edges.

JSON serialization checks guest values before the host encoder sees opaque
handles. Direct and nested Func/Builtin/Module failures retain their guest
kind; Dict key validation precedes values, and the existing depth limit stops
cyclic input. `json_save` checks valid-path values before writing, leaving an
existing file unchanged on handle failure. Twenty-seven error/order/depth/save
and valid-value control programs bring parity to 344 classifications. Encoding
still uses the host JSON builtin; this does not claim all JSON formatting or
numeric edges match the reference.

`write_bytes(path, bytes)` is now available directly and through guest aliases.
It validates path/List shape and every Int byte (0..255, excluding Bool) before
opening the output. Seventeen value/error/file-content programs check empty
output, embedded zero/high bytes, alias calls, argument counts, invalid paths
and preservation of an existing file on validation failure, for 361 parity
classifications. Network builtins remain refused; this is
binary file output, not FFI support.

Modulo checks numeric guest kinds before calling the host helper. Invalid
Bool/Null/Str/List/Dict/Func/Builtin/Module operands now report `%` and the
correct guest type names, instead of leaking a malformed division error.
Thirty-three caught/uncaught, operand-order and numeric/zero-divisor control
programs bring parity to 394 classifications. Valid Int/Float modulo still
uses the existing host helper; this is a type-error fix, not new arithmetic.

Slice instructions distinguish omitted bounds from explicit Null values and
validate each supplied bound as Int before rejecting the object's kind.
Non-List/Str objects report `cannot slice <kind>` rather than an implicit len
error. Ten programs compare 56 caught expressions plus three uncaught bound
errors, including callable/module, scalar and valid List/Str controls, for 404
parity classifications. This covers bound typing/error precedence, not every
slice value or width edge.

Subtraction, multiplication and division now share modulo's guest numeric-kind
check. Invalid operands keep the source operator and guest kinds instead of
host helper errors naming a different operator with a corrupted left kind.
Seven programs compare 48 caught type errors, three uncaught errors and valid
numeric/zero-divisor controls, for 411 parity classifications. Numeric execution
and the ordinary addition path are unchanged.

`range()` now accepts Int/Float endpoints like the reference interpreter,
truncating Float endpoints toward zero before building the range. Both endpoint
kinds are checked before conversion; Bool and other non-numeric values retain
the existing error. Twelve direct/alias, positive/negative/fractional, mixed-kind
and rejection programs bring parity to 423 classifications. This does not claim
unbounded ranges or Float conversions beyond the hosted Int width.

Index reads reject non-container values before checking the index kind, matching
the reference's `cannot index <kind>` error for Null/Bool/Int/Float and opaque
Func/Builtin/Module values. Nine programs cover 56 caught combinations, an
uncaught error and valid Str/List/Dict controls, for 432 parity classifications.
Container indexing and index assignment behavior are unchanged.

Index assignment now rejects values other than List/Dict before checking index
kind, preserving `cannot assign into <kind>` for Str and scalar/opaque values.
Eleven programs cover 64 caught combinations, an uncaught error, valid mutations
and RHS evaluation before the error, for 443 parity classifications. List/Dict
mutation rules and expression evaluation order are unchanged.

## Opt-in hosted foreign calls

`selfhost/be/irinterp_ffi_run.holy SOURCE [args...]` adds real fixed-signature and typed variadic
C calls on Linux x86-64/SysV. Build it with the hosted seed, using the same
`HSPATH` as the portable driver. The portable driver, native bundle and REPL
keep their existing no-FFI behavior. This is a separate, explicit entry point.

The hosted driver accepts `I64`, `U64`, `F64`, `Ptr`, `Str` and `U0` returns;
arguments accept the same types except `U0`. It checks all argument types
before loading a library or making the call. It supports both register banks
and stack arguments, libc, libm, and shared-library paths relative to the
module declaring the function. Strings cross as rooted UTF-8 C-string copies;
valid UTF-8 string returns are copied back, and a null string returns Null.
Returned pointers are opaque integer addresses that can be passed to another
foreign function. They do not turn the portable guest memory arena into host
memory. Int returns outside the safe 62-bit range exit 97 rather than silently
losing high bits.

`selfhost/irffi.holy` emits only small foreign-call adapters, not guest program
code. Adapters are writable during construction, executable only after W^X
publication, and unmapped after each call, including error paths. Loaded
libraries remain open for the process lifetime. The x86-64 adapter uses the
hosted String/Float layouts; its ABI tests cover UTF-8, exact Float payloads,
signed bounds, register/stack arguments and cleanup. This is not a sandbox:
foreign code has the process's normal native-code access and can crash it.

C-source compilation, callbacks, aggregate-by-value signatures and
more than 256 arguments stay refused at preflight, including in imports,
before guest output. Library and symbol lookup is lazy at the call site.
This first hosted path is not enabled on arm64 or in freestanding kernels.
It does not claim all library discovery or foreign-error wording matches the
Python reference. `tests/test_irinterp_ffi.py` checks the supported calls and
conversion errors against the reference and pins the unsupported boundaries.

Typed variadic declarations use the existing `..., TYPE name` syntax: every
argument, including the tail, has a declared ABI type and an exact argument
count. The hosted driver checks all arguments before foreign effects and sets
the SysV vector-register count for Float arguments. Register and stack overflow
arguments preserve declaration order across the integer/Float banks. Supported
types are already full-width ABI values, so there are no small-integer or Float32
promotion rules to infer. This is not an untyped/open-ended varargs interface or
format-string validation. Portable/default interpreter and REPL still refuse
all FFI. The native adapter remains Linux x86-64 only.

Wrong argument counts are rejected by the existing IR function wrapper before
foreign code runs. Its diagnostic says `NAME wants N args, got M`, whereas the
Python reference prefixes that message with `ffi 'NAME'`. This existing wording
gap also applies to fixed-signature foreign functions; no wrapper semantics are
changed by variadic support.
