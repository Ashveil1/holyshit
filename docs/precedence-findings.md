# Operator precedence: what the tree does, and what matching C would cost

Measured 2026-12-23 on master `3192b4c`. This page records a measurement, not a
decision: the parser, both formatter tables and SPEC §15.9 are unchanged.

## What the tree does

`interp.py` parses, loosest first: `or`, `and`, `not`, comparison (`== != < > <=
>= in`, chained), `+ -`, then `<< >> & | ^` at one level, then `* / %`, then
unary. `selfhost/parselib.holy` has the same chain. So bitwise binds tighter
than `+ -` and looser than `* /`, and `parse_bits` says so in its own comment.

```hs
print 12 & 7 == 4
# => true
```

That is `(12 & 7) == 4`, the reading a person writing a mask test intends.

SPEC-v1.md §15.9 says bitwise binds tighter than `+ -` "(matching C)", which is
wrong about C. C orders `* / %`, `+ -`, `<< >>`, relational, equality, `&`,
`^`, `|`, `&&`, `||`.

```hs
print 5 & 3 + 1
# => 2
```

That is `(5 & 3) + 1`. C reads the same line as `5 & (3 + 1)`, which is 4.

## What matching C would cost

C's order was applied to `interp.py` alone in a scratch tree, then every `.holy`
file in the repo was parsed under both chains and the two trees were diffed.

- 214 operator positions in 43 files change grouping: 147 in `kernel/`, 43 in
  `tests/`, 19 in `selfhost/`, 4 in `ai/`, 1 in `std/`.
- 152 of them are `&` moving below `==` `!=` `<` `>`: the `x & 7 == 4` mask
  idiom. Under C that is `x & (7 == 4)`, and `&` refuses a Bool, so the program
  stops with `operator '&' needs Ints, got Int and Bool`. Loud, not wrong.
- 62 are `+ - << >>` moving into a bitwise operand, like `5 & 3 + 1` above. Both
  sides stay Int, so these change value silently.
- Programs with an `.expected` file: 2 change, and they are the same program
  twice (`tests/t_bits.holy` and `tests/x64/bits.holy`). `7 & 3 == 3` prints
  `true` today and becomes the `&` type error. No program changes to a different
  value. `tests/test.py` goes from 97/97 to 96/97.
- The seed is the expensive part. Master's seed is byte-reproducible
  (`scripts/verify-hosted-seed.py` passes, `6b73013d…`, 10,931,224 bytes). Built
  with C precedence the seed is the same size and different bytes
  (`28ebc1c1…`), and it cannot compile `selfhost/be/compile.holy`:
  `operator '&' needs Ints, got Int and Bool at line 65`, which is
  `selfhost/asm.holy:65`, `elif bb & 7 == 4:`. The master seed compiles that same
  file to itself, byte for byte.

## What that means

The tree, including the seed's own assembler, is written against the current
order. A reader and a code generator both read `x & 7 == 4` as a mask test, which
is what the current order gives them. The line in §15.9 claiming C agreement is
the outlier, not the parser.

## Reproducing it

Patch the precedence chain in `interp.py` to C's order, then in each tree: parse
every `.holy` file and diff the trees, run `python3 tests/test.py`, build
`selfhost/be/compile.holy` into a scratch seed, and run
`python3 scripts/verify-hosted-seed.py` against the committed one. The
`.expected` comparison needs a small harness that runs each program through
`interp.parse_program` with the builtins env, because 29 of the 126 programs need
args, stdin or FFI and cannot be run that way.
