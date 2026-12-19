# contracts: `requires` and `ensures` (B61)

A function can state what it expects and what it promises, and the language
checks both at the function boundary:

```holy
def mean(total, n) requires n > 0 ensures result >= 0:
  return total / n

print mean(6, 3)     # 2.0
print mean(6, 0)     # contract failed: mean requires n > 0 (n=0) in prog.holy at line 1
```

Both clauses are optional, in this order, written in the language's own
expression language. There is no separate specification language, no
quantifiers, no proofs, and nothing here can fail a build for an unproven
claim: a contract is a runtime check, and it costs one comparison per call.

## The failure is the instruction

The point of the unit is the message. When a clause is false, the program
stops with an error that names everything needed to fix the call without
opening anything else:

```
error: contract failed: mean requires n > 0 (n=0) in prog.holy at line 1
error: contract failed: mean ensures result >= 0 (result=-1, n=2) in prog.holy at line 1
```

- the function, then `requires` or `ensures`;
- the clause as written (canonical spelling, the same text `hs fmt` prints);
- every name the clause actually read, with the value it had: the parameters
  for `requires`, plus `result` for `ensures`. Values are shown the way
  `print` shows them, cut at 80 characters with no ellipsis - a slice on every
  route rather than a formatter's idea of one, because an ellipsis added by one
  backend and not another is a different message for the same failure;
- the file the clause lives in, and the clause's line as the usual
  ` at line N` tail. The line number appears once.

The same string is built by every route: the tree-walk interpreter, the IR
interpreter, IR-lowered x86-64, the AST x86-64 path, the gcc/native backend,
and kernel builds. A route that says something different is a bug.

A clause that cannot be evaluated at all - `requires n > 0` called with a
`Str`, or an `ensures` that reads a `Null` result - reports the language's
own error at the clause line, identically on every route:

```
error: cannot compare Str and Int at line 1
```

That is deliberate. Catching the error to re-label it as a contract failure
would need a try frame around every clause on the compiled routes, and the
message would then differ between routes that have one and routes that do
not. The line still points at the clause, so the reader is not lost.

## What a clause may contain

Comparisons, arithmetic, `and` / `or` / `not`, `in`, literals (numbers,
strings, lists, dicts) and the function's own names. Not calls, not
indexing, not slicing, not module attributes. Calls are out on purpose: a
clause that calls user code can recurse, and the failure would arrive as a
stack overflow instead of a contract message. Everything else is out because
its errors read like language bugs, not like a broken contract.

```holy
def f(a, b) requires len(a) > 0:    # error: a requires clause cannot call 'len'
  return a
```

The rules, all reported by the parser or by `hs check`:

| what | message |
|---|---|
| a call inside a clause | `a requires clause cannot call 'len' (contracts hold comparisons and arithmetic only)` |
| indexing/slicing/attributes | `a requires clause cannot use indexing (contracts hold comparisons and arithmetic only)` |
| `result` in `requires` | `'result' is only available in an ensures clause` |
| the body assigns `result` | `the body assigns 'result', which an ensures clause already uses` |
| a parameter named `result` | `'result' is reserved in a function with a contract (name the parameter something else)` |
| a clause reads a global | `requires clause reads 'g', which is not a parameter of 'f' (parameters: a)` |

That last rule is `hs check`'s: a clause is checked at the boundary, so every
name it reads has to be a parameter (or `result`), otherwise the check would
depend on state the caller cannot see. The runners do not re-enforce it -
`hs check` is where a project finds out.

## `result`

`ensures` reads the returned value as `result`. It is threaded through every
way out of the function: each `return`, the value a `finally` block returns,
and falling off the end of the body (where `result` is `Null`, so a clause
that compares it with a number reports `cannot compare Null and Int`). A
function that raises does not run its `ensures`: it never returned.

## Exit code

A contract violation exits **70**, the same as every other error the
language reports (see [exit codes](exit-codes.md)): the program ran and the
language stopped it. It is not the driver failing to read or use the source
(1) or a usage mistake (2), and it is not the overflow trap (97). No new
number is added for contracts.

## Cost

One comparison per call, plus one `str()` per value named in the clause on
the failure path only. The clause is evaluated at the top of the function
before the body runs, and `ensures` at each return, so nothing is checked
twice and nothing is checked lazily.

## Where it runs

| route | requires | ensures |
|---|---|---|
| tree-walk interpreter (`interp.py`) | yes | yes |
| IR interpreter (`ir.py`) | yes | yes |
| IR-lowered x86-64 (`hs run`, `xbuild`) | yes | yes |
| AST x86-64 (`build_x64_ast`) | yes | yes |
| gcc/native (`hs build`, `hs run --backend native`) | yes | yes |
| kernel (`xkernel`) | yes | yes |
| self-hosted interpreter (`selfhost/be/irinterp.holy`) | not yet | not yet |

## Open: self-hosting (named follow-up, B61.1)

Full self-hosting is a stated goal, so a program with a contract being
un-self-hostable is a hole, not a footnote. Today the self-hosted route
refuses such a program loudly rather than mis-running it:

```
$ /tmp/irp.bin prog.holy          # the self-hosted interpreter
error: expected :, got 'requires' at line 1
```

Exit 70, at the clause's line. That is the right failure mode - it is not a
silent skip - but it is still a refusal, and the parity gate sees it as a
failure rather than a pass.

What B61.1 needs:

1. `requires` / `ensures` in the hs-written front end (the parse of a `def`
   header in `selfhost/`, which is where the `expected :, got 'requires'`
   comes from today), carrying the same clause fields the Python parser
   attaches.
2. The `contract` op in `selfhost/be/irinterp.holy` - both the IR-text
   parser (`IR: bad op 'contract'` is what it says once the front end knows
   the syntax) and its executor: evaluate the condition, and on false build
   the same message from (fn, kind, text, names, values, file, clause line)
   and raise it.
3. Seed regeneration (`scripts/mkbe.sh`) so `bootstrap/hs-hosted-x86_64` and
   the pinned seed include the new op.

Until then, `tests/test_contracts.py` runs the five hosted routes and the
self-hosted route is the known exception, listed here rather than assumed.

## For tooling

- `hs check` reports clause mistakes with the usual
  `--json {file,line,message}` shape; `hs explain` knows both messages
  (`E013` for a failed clause, `E014` for a name a clause cannot read).
- LSP hover on a `def` shows its clauses, and signature help at a call site
  shows them before the call is written - the reason a model can see the
  precondition without opening the callee.
- The IR carries one `contract` op per clause: condition, kind, function,
  clause text, file, clause line and the values it read. `verify_module`
  rejects a malformed one, so a backend cannot quietly drop a check.
