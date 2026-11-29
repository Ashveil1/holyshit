# String semantics (C17 spec): Str, Bytes, and utf8_decode

Status: accepted for implementation (C17). Pins the Str/Bytes model per
route and the contract of the new `utf8_decode` builtin requested by the
agent lane in docs/gap-report-bytes-to-string-decode.md (R3).

## 1. The two types

- `Str` is Unicode text. It is the type of literals, I/O text, and every
  string builtin's result.
- `Bytes` is raw data: network reads (`tcp_recv`, `http_get`), binary file
  reads (`read_bytes`), and memory views (`read_mem`). `str(b)` on a Bytes
  value yields the debug repr, not decoded text.

## 2. Index model per route

`Str` has two index models, pinned here because they differ by route and
correct programs must know which one they are on:

| operation | interp (hosted Python) | native x64 / xkernel |
|---|---|---|
| `len(s)` | code points | bytes |
| `find(s, sub)` | code-point index | byte index |
| `s[i]` | code point at index | byte at index |
| `s[a:b]` | code-point slice | byte slice |
| `byte_len(s)` | bytes (UTF-8) | bytes |
| `byte_find(s, sub)` | byte index | byte index |
| `byte_at(s, i)` | byte value | byte value |

The `byte_*` family is the portable layer: it behaves identically on every
route (indexes into the UTF-8 encoding of a Str, or the raw content of
Bytes). Code that must give the same answers on every route uses `byte_*`
or works code-point-agnostically (split/join/iteration over known
delimiters).

Note: the generated builtins table describes `find` as "byte index"; that
is true on native routes only. On interp it is a code-point index. This
spec is the authoritative statement; the table entry is corrected with
C17.

## 3. utf8_decode

`utf8_decode(b)` -> Str
`utf8_decode(b, mode)` -> Str, mode is "replace" (default) or "strict"

Contract:

1. **Oracle.** The result is code-point-for-code-point identical to
   CPython `bytes(b).decode("utf-8", errors=mode)` on every route and for
   every input, valid or not. Full Unicode coverage: all planes, including
   non-BMP code points.
2. **Replace mode (default).** Never raises. Invalid sequences become
   U+FFFD with CPython's resynchronization (maximal-subpart replacement:
   one U+FFFD per maximal invalid subpart, not per byte and not per
   sequence start). Network data is always safe to decode.
3. **Strict mode.** Raises on the first invalid sequence. The error
   message names the failure and the byte offset:
   `utf8_decode: <reason> at byte <offset>`, where reason/offset match
   CPython's UnicodeDecodeError for the same input.
4. **Mode validation.** A mode other than "replace" or "strict" raises
   `utf8_decode mode must be "replace" or "strict"`. A non-Str mode or a
   non-Bytes/Str first argument raises
   `utf8_decode wants utf8_decode(bytes)` / `utf8_decode wants utf8_decode(bytes, mode)`.
   (Str is accepted as the first argument and decoded from its UTF-8
   bytes, matching the byte_* family's Str-or-Bytes convention.)
5. **Result.** The content (sequence of code points) is identical on
   every route. `len`/`find`/indexing/slicing of the result follow the
   route's index model in section 2.
6. **Performance.** Interp decodes via CPython (memmove-class). Native
   decodes in one linear pass with allocation O(output); measured targets
   are pinned in the test, not here. Bulk text on the interpreter stops
   being a per-byte operation.

Out of scope: encoding Str to Bytes, other codecs, normalization, a `chr`
builtin. The agent lane's `agent/utf8.holy` workaround (ASCII/Latin-1/Thai
tables) is unaffected by C17; adopting the builtin there is a later
agent-lane change.

## 4. Implementation plan

- interp.py: `b_utf8_decode` over CPython's decoder (exact by
  construction).
- native + self-interpreter: a decoder in hs in the runtime, wired like
  runtime/json.holy (implicit-import module, call wrapper that raises at
  the caller's line in strict mode). Parts-list output building (the
  js_quote pattern) so the x64 arena allocator stays O(output).
- Name tables: hs.py, interp BUILTINS, backend builtin lists, lang_data,
  py2hs reserved names; regenerate docs/builtins.md, docs/api.json,
  docs/errors.md, selfhost/lspdata.holy.
- The runtime and backend changes move the hosted-compiler fixed point:
  regenerate the seed (scripts/bootstrap-hosted.sh, stage1==stage2==stage3,
  SHA256SUMS + bootstrap/README last).
- Tests: differential against CPython on a corpus covering every plane,
  overlongs, surrogates, truncation, invalid continuations, and
  maximal-subpart boundaries; strict-mode message pins; route parity
  (interp + native); registration in tests/run_all.py and
  tests/test_run_all_suites.py.
