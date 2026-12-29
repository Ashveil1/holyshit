# stdlib - `std/` (written in pure hs)

`import std.str` needs `std/` visible as a directory on `HSPATH`
(the program's own directory always comes first, then `HSPATH`, colon-separated):

```sh
# from the repo directory: point HSPATH at the repo (which contains std/)
HSPATH=/path/to/holyshit python3 interp.py prog.holy
# or copy std/ next to your program and import directly with nothing set
```

An example that really runs in the tests:

```hs
import std.str
import std.list

def add(a, b):
  return a + b

print std.str.trim("  hi  ")
print std.list.fold(add, 0, [1, 2, 3])
print std.str.starts_with("holyshit", "holy")
# => hi
# => 6
# => true
```

## std.str - text

| Function | What it does |
|---|---|
| `trim(s)` | strip surrounding whitespace (`" \t\n\r`) |
| `pad_left(s, w)` / `pad_right(s, w)` | pad with spaces to width `w` |
| `starts_with(s, pre)` / `ends_with(s, suf)` | prefix/suffix check |
| `lines(s)` | split into a List of lines (`split(s, "\n")`) |
| `lower(s)` / `upper(s)` | ASCII case mapping; every other character passes through byte-identical on every backend |
| `replace(s, old, new)` | non-overlapping replacement, left to right; an empty `old` raises |
| `count(s, sub)` | non-overlapping occurrences; an empty `sub` raises |
| `find_from(s, sub, start)` | `find` with a start index; a negative start counts from the end; -1 when absent |
| `rfind(s, sub)` | index of the last occurrence; `len(s)` for an empty `sub`, -1 when absent |
| `rfind_from(s, sub, start)` | `rfind` with a start index; a negative start counts from the end; -1 when absent |
| `rfind_between(s, sub, start, end)` | `rfind` inside `s[start:end]`; the bounds follow Python's slice clamping, an empty `sub` returns the clamped end |
| `split_n(s, sep, maxsplit)` | `split` with a split limit (negative = no limit, 0 returns `[s]`); an empty separator raises |
| `strip(s, chars)` / `lstrip(s, chars)` / `rstrip(s, chars)` | strip any character in `chars` (printable ASCII plus `\t` `\n` `\r`); an empty `chars` strips nothing |

Runs on x64 (xbuild/xkernel) - uses only slice/index/while/len.

Backend note: the reference interpreter indexes strings per character,
while the compiled x64 backends index per byte (a known language-level
divergence for non-ASCII text). These helpers give the same result under
both models: `lower`/`upper` only transform ASCII bytes, which never
appear inside multi-byte UTF-8 sequences, and `replace`, `count`,
`split_n` and the `strip` family rebuild their output from original
slices. Inputs whose answer would depend on the indexing model raise
instead of silently diverging: an empty `old` in `replace`, an empty
`sub` in `count`, and non-ASCII `chars` in the `strip` family. Like the
builtin `find`, the index returned by `find_from` and by the `rfind` family
counts characters on the reference interpreter and bytes on compiled x64; the
models agree on plain ASCII text.

```hs
import std.str
print std.str.replace("a-b-c", "-", "+")
print std.str.upper("mix Ed 123")
print std.str.split_n("a,b,c,d", ",", 2)
print std.str.strip("..hi..", ".")
# => a+b+c
# => MIX ED 123
# => [a, b, c,d]
# => hi
```

## std.fmt - string formatting

`format(template, args)` substitutes sequential `{}` placeholders from the
List `args` using `str()` conversion. Extra arguments are ignored (like
Python); a `{}` with no argument left raises. `{{` and `}}` are literal
braces. Anything else inside braces raises: there are no positional `{0}`,
named `{name}` or format-spec fields, and a lone `}` raises.

All scanning looks for the ASCII tokens `{` and `}` and rebuilds the output
from original slices, so the reference interpreter (per-character indexing)
and the compiled x64 backends (per-byte indexing) agree for every template
and argument.

```hs
import std.fmt
print std.fmt.format("{} + {} = {}", [2, 3, 5])
print std.fmt.format("{{{}?}}", ["no"])
print std.fmt.format("{} and {}", ["hi", [1, true]])
# => 2 + 3 = 5
# => {no?}
# => hi and [1, true]
```

## std.path - lexical POSIX paths

All arguments are Str. Only `/` is a separator; backslashes and drive letters
are ordinary text. These helpers never access the filesystem. They do not
resolve symlinks, check existence or permissions, or prove a path stays inside
a directory. In particular, lexical `..` removal can change a symlinked path's
meaning. Do not use it as a sandbox or containment check.

| Function | What it does |
|---|---|
| `isabs(path)` | true when the first character is `/` |
| `join(base, path)` | join two paths; an absolute right argument replaces the base; an empty right argument preserves/adds a trailing slash |
| `basename(path)` | last component; empty for a trailing slash |
| `dirname(path)` | directory component; drops trailing slashes except when the head is all slashes |
| `splitext(path)` | `[root, extension]`, extension includes its dot; leading dots alone do not count |
| `normpath(path)` | collapse repeated separators, `.` and lexical `..`; empty becomes `.`; preserve exactly two initial slashes, reduce three or more to one |

`normpath` preserves unresolved leading `..` in relative paths and never climbs
above an absolute root. It removes trailing separators except at roots.
These are POSIX string rules, not Windows path rules. `join` takes exactly two
strings, and does not normalize its result.

```hs
import std.path
print std.path.join("cache", "runs/model.json")  # cache/runs/model.json
print std.path.normpath("//cache/a/../b/")       # //cache/b
print std.path.basename("cache/")               # empty string
print std.path.dirname("report.txt")            # empty string
print std.path.splitext(".cache.tar.gz")         # [.cache.tar, .gz]
```

The installed native bundle supplies the library search path automatically,
including after relocation. `hs run`, `hs build`, `hs interpret` and `hs repl`
can import `std.path` without a checkout or Python. In the REPL, import and
use the module in the same submission (for example, one multiline block);
module-name parsing does not persist between submissions. The corpus tests compare
with Python's `posixpath` on edge cases, deterministic random paths, Unicode,
control characters and long paths across reference, IR and native routes.

## std.list - functional list helpers

| Function | What it does |
|---|---|
| `map(f, xs)` | new List of `f(x)` for each element |
| `filter(f, xs)` | only elements where `f(x)` is true |
| `fold(f, acc, xs)` | accumulate `acc = f(acc, x)` |
| `any(f, xs)` / `all(f, xs)` | whether any/every element is true |
| `reverse(xs)` | new List in reverse order |
| `sort(xs)` | new List, stable mergesort over `<`; homogeneous Int/Float/Str (mixed Int/Float compares numerically) |
| `sort_by(xs, key)` | stable sort on `key(x)`; the key is called once per element, and equal keys keep their original order |
| `zip(a, b)` | List of `[a[i], b[i]]` pairs, stopping at the shorter input |
| `enumerate(xs)` | List of `[index, element]` pairs from 0 |
| `index_of(xs, v)` | position of the first `v`, or -1 when absent; `==` compares Int/Float numerically and is false between different kinds |
| `sum(xs)` | `0 + xs[0] + ...`; Int stays Int, Float promotes like `+` |
| `min(xs)` / `max(xs)` | smallest/largest element over `<`; an empty list raises |

Runs on x64 (demonstrates closures too)

String ordering in `sort`/`min`/`max` follows the builtin `<`: the
reference interpreter orders by Unicode codepoint while the compiled x64
backends order bytes as signed (a pre-existing language-level divergence).
ASCII text sorts identically on every backend.

```hs
import std.list
print std.list.sort([3, 1, 2, 1])
print std.list.zip([1, 2, 3], ["a", "b"])
print std.list.enumerate(["x", "y"])
def second(row):
  return row[1]
print std.list.sort_by([[1, "b"], [2, "a"], [1, "c"]], second)
# => [1, 1, 2, 3]
# => [[1, a], [2, b]]
# => [[0, x], [1, y]]
# => [[2, a], [1, b], [1, c]]
```

## std.math - arithmetic

`/` is always Float, so a whole-number division needs `int(...)` by hand; these
are the helpers to pair with it. Every function takes an Int or a Float and
returns an Int where the answer is whole, the way Python's `math` does.

| Function | What it does |
|---|---|
| `floor(x)` / `ceil(x)` | the whole number below / above `x` (Int) |
| `round(x)` | nearest whole number, halves away from zero (not Python's banker's rounding) |
| `clamp(x, lo, hi)` | `x` held inside `[lo, hi]`; raises when `lo > hi` |
| `sign(x)` | -1, 0 or 1 |
| `gcd(a, b)` | greatest common divisor of two Ints, sign ignored |
| `pow(x, n)` | `x` to an Int power `n`; a negative `n` gives a Float |
| `sqrt(x)` | Float square root by Newton; raises on a negative argument |

```hs
import std.math

print std.math.floor(7 / 2)
print std.math.round(2.5)
print std.math.clamp(15, 0, 10)
print std.math.gcd(12, 18)
# => 3
# => 3
# => 10
# => 6
```

## std.dir - directory listings and walks

The language lists a directory with `ls(path)` and nothing else: no stat, no
recursive walk, no suffix match. These are the helpers for that, all built on
`ls` and all returning sorted lists so two runs agree.

| Function | What it does |
|---|---|
| `entries(path)` | every name in `path`, sorted (`ls` itself) |
| `files(path)` / `dirs(path)` | the names that are files / directories |
| `is_dir(path)` | true when `ls` can list it |
| `walk(root)` | every file under `root`, paths relative to it, sorted |
| `walk_suffix(root, suffix)` | the files under `root` whose name ends with `suffix` |
| `find(root, name)` | the files under `root` whose name is exactly `name` |

There is no `stat`, so a path is a directory exactly when `ls` can list it, and
a symlink to a directory is followed like a directory. A walk is therefore
bounded at 32 levels (`MAX_DEPTH`) and raises rather than following a cycle
forever.

The IR runtime has no filesystem builtins at all, so a program that lists
directories runs on the interpreter, the native seed, both x64 backends and the
gcc route, but not on the reference IR executor.

The executable evidence for all of it is tests/test_std_dir.py, which builds a
real tree (nesting, an empty directory, a dotfile, one non-ASCII name, a chain
deeper than the cap) and checks every function against os.walk on every route
that has a filesystem.

## std.map - Dict helpers

A Dict in hs is keyed by a Str or an Int, reading a key it does not have
raises, and it is a reference value. These are the helpers that make those
three facts less annoying: everything that changes a Dict returns a copy, and
everything that returns an order returns it by key.

| Function | What it does |
|---|---|
| `get_or(d, k, fallback)` | `d[k]`, or `fallback` when the key is missing |
| `sorted_keys(d)` | the keys, sorted |
| `items(d)` | `[[key, value], ...]` in key order |
| `from_items(pairs)` | the inverse: pairs to a Dict, last value wins for a repeated key |
| `copy(d)` | a new Dict with the same pairs |
| `put(d, k, v)` / `without(d, k)` | a copy with the key set / removed; the argument is untouched |
| `merge(a, b)` | a new Dict of both, `b`'s value winning a shared key |
| `pick(d, keys)` | a new Dict of the pairs whose key is in `keys` |
| `invert(d)` | values to keys; a value has to be a Str or an Int |
| `counts(values)` | how many times each value appears |

`invert` does not check the value itself: a Dict key is a Str or an Int, the
runtime refuses anything else with "dict key must be Str or Int", and a module
has no type predicate to check it with - `type_name` is a private hook of the
runtime's `<json>` module and does not resolve anywhere else, and `str(v) == v`
cannot tell an Int from a Float. Inverting `{"a": 1}` gives `{1: "a"}`.

Ordering is by the language's string comparison, so the tests keep their keys
ASCII: non-ASCII ordering differs between the interpreter and the compiled
backends, as it does for `std.list.sort`. `sorted_keys` and `items` sort the
keys, which is defined for a Dict whose keys are all Str or all Int; a Dict
mixing the two has no defined order. The executable evidence is
tests/test_std_map.py, 75 corpus cases on all seven routes including the reference IR
executor, which this module can use because it never touches the filesystem, plus the
Int-key and refusal checks in the same program.
## std.time - durations

The language has one clock, `ticks()`, which counts milliseconds and nothing
else: no wall clock, no dates. So this is a toolkit for a span of milliseconds -
splitting it, rebuilding it, printing it - which is what a log line or a
benchmark needs and every program was writing for itself.

| Function | What it does |
|---|---|
| `humanize(ms)` | the shortest form that still says what the span is: `850ms`, `1.2s`, `3m04s`, `2h05m`; a negative span gets a leading `-` |
| `parts(ms)` | `{"h": .., "m": .., "s": .., "ms": ..}`, the magnitude of the span split into units |
| `from_parts(h, m, s, ms)` | the same span back as milliseconds |
| `seconds(ms)` | whole seconds, truncated towards zero: `999` is 0, `-1234` is -1 |
| `rate(count, ms)` | whole units per second, and 0 for a zero span instead of a division by zero in the middle of a report |

Nothing here calls `ticks()` itself, not even a `since(start)` wrapper: the
ast-x64 backend has no `ticks` in its builtin subset, so a module that mentions
it anywhere cannot be compiled for that route at all. Measure your own span
with `ticks() - start` where `ticks` exists.

```hs
import std.time

print std.time.humanize(1234)
print std.time.humanize(184000)
print std.time.rate(250, 2000)
# => 1.2s
# => 3m04s
# => 125
```

The executable evidence is tests/test_std_time.py: 75 cases on all seven
routes, the reference IR executor included, since the module is pure.
## std.set - sets over Dicts

The only container with a fast membership test is a Dict, so a set is a Dict
whose keys are the members and whose values are `true`. Members follow the Dict
key rule: a set holds Strs or Ints, and a Bool is refused because `true` would
alias the Int member `1`. Everything that changes a set returns a new one.

| Function | What it does |
|---|---|
| `from_list(xs)` | a set of the members of `xs`, each one once |
| `to_list(s)` | the members in order |
| `has_member(s, x)` | whether `x` is in `s` |
| `size(s)` / `is_empty(s)` | how many members / whether there are none |
| `add(s, x)` / `remove(s, x)` | a copy with `x` in it / without it |
| `union(a, b)` | every member of either |
| `intersect(a, b)` | the members of both |
| `difference(a, b)` | the members of `a` that `b` does not have |
| `subset(a, b)` / `equals(a, b)` | every member of `a` is in `b` / same members, any order |

`to_list` sorts, so it is defined for a set of Strs or a set of Ints and has no
defined order for a set that mixes the two, the same limit `std.map` states for
`sorted_keys`. The executable evidence is tests/test_std_set.py: 65 cases on all
seven routes, the reference IR executor included, since the module is pure, plus
the Bool-member refusal.

## std.json - JSON files

| Function | What it does |
|---|---|
| `load_or(path, fresh, valid)` | the value in `path`, or `fresh` when the file is absent, is not JSON, or fails `valid`; `valid` may be null |

`json_load`/`json_save` are builtins. This module holds the policy every caller
was writing for itself: a missing or damaged file is a first run, not an error.

Two things it deliberately does not do. It does not rebuild the value from a
schema, so keys the file carries that the caller never mentions come back
untouched - dropping what a newer writer added is how a downgrade loses work.
And it does not treat an empty value as a missing one: a key holding null, "" or
[] is what the file says, and only absence and failure are replaced.

```hs
import std.json

def ok(v):
  return has(v, "items")

print std.json.load_or("missing.json", {"items": []}, ok)
print std.json.load_or("missing.json", {"other": 1}, ok)
# => {items: []}
# => {other: 1}
```

## std.bitmap - bit set over bytes (for frame allocators, GDT/IDT slots)

bit `i` lives at byte `i / 8` mask `1 << (i % 8)` - every function takes the
base as an Int address (from `alloc()`) and uses only `load8/store8`, so it
runs on every backend

| Function | What it does |
|---|---|
| `bit_get/set/clear/toggle(base, i)` | read/write/flip a single bit |
| `bit_reserve(base, start, count)` / `bit_release(...)` | mark a bit range |
| `bit_count_used(base, nbits)` | count used bits |
| `bit_find(base, nbits)` / `bit_find_from(..., start)` | first free bit, `-1` when full |
| `bit_run_free(base, start, want)` | number of consecutive free bits from `start` |
| `bit_alloc_run(base, nbits, want, start)` | find a free run of `want`, `-1` when short |
| `bit_take(base, nbits, start, want)` | `alloc_run` + mark immediately |
| `bitmap_bytes(nbits)` | number of bytes needed |

> x64 note: module-level names are resolved statically - **a called function
> must be defined before its caller** (order the file accordingly)

## std.heap - malloc/free over unsafe (K&R style)

| Function | What it does |
|---|---|
| `heap_init(nbytes)` | prepare the region (call once) |
| `malloc(nbytes)` | allocate -> address (Int), `0` when full |
| `free(p)` | release (coalesces neighbors) |
| `heap_free()` / `heap_nblocks()` | free space / block count |

Addresses are plain Ints (`as_int`/`as_ptr` cross the boundary), single-threaded.
Usable on x64 when the whole program stays inside the `unsafe:` subset.

## Software graphics: std.gfx

A hardware-independent RGB24 drawing foundation. Import `std.gfx`, allocate
`s = std.gfx.surface(width, height, color)`, then use `pixel(s,x,y,color)`,
`rect(s,x,y,width,height,color)`, `blit(dst,src,x,y)` and `sample(s,x,y)` through
the module. Colors are packed `0xRRGGBB`; rectangles are half-open and clipped.
Writes outside the surface are ignored; reads outside it raise. Self-blits
snapshot their source. Dimensions/pixel-list storage must remain intact.

Surface storage is `[width,height,pixels]`, limited to 1,048,576 pixels and
4096 per dimension. Coordinates/extents are Ints within ±1,048,576. This module
has no framebuffer mapping, fonts, input events or windows. The software
preview in `examples/gfx_surface.holy` prints dimensions and a deterministic pixel checksum; it is not a
running desktop. Kernel execution is checked with serial output in full CI.
