# Experimental window input syscalls

The compositor router binds one scene for the single active ring-3 program.
This is a BIOS/QEMU experiment, not a process-isolated desktop or a scheduler.

| Number | Name | Arguments | Result |
| --- | --- | --- | --- |
| 92 | SYS_WIN_EVENT_READ | window id | packed pointer event, or 0 |
| 93 | SYS_WIN_CREATE | x, y, width, height, color | window id, -22 for nonpositive size, -1 without a bound router |
| 94 | SYS_WIN_CLOSE | window id | 0 on removal, -22 if missing |
| 95 | SYS_WIN_KEY_READ | window id | keyboard code, or 0 |
| 96 | SYS_WIN_FILL | window id, x, y, width, height, RGB24 | 0, -22 for invalid arguments, -12 for unavailable body storage |
| 97 | SYS_WIN_PRESENT | none | full scene pixel count, -19 without a bound target |
| 98 | SYS_WIN_TEXT | window id, x, y, byte address, byte length, RGB24 | 0, -22 for invalid drawing arguments, -14 for an unreadable span, -12 for body storage failure |

Exit closes windows created through SYS_WIN_CREATE and drops their input queues.
Window ids are scene-local, not permission tokens. There is no multi-process
ownership enforcement in this interface yet.

## Keyboard policy

A left press on a window focuses it. Hover does not change focus. A desktop
press or removal of the focused window clears focus. Keyboard input goes only
to the live focused window; no-focus input is dropped. Queued keys stay with
the window that had focus when the router accepted them, even after a later
focus change. Closing the window drops that queue.

SYS_WIN_KEY_READ returns the oldest accepted key for the requested window,
not necessarily the window currently focused. It returns 0 for a missing
window, no bound router, or a wait that expires with no key. Codes follow
[the ordered keyboard stream](keyboard-events.md): ASCII byte codes and
Up=128 / Down=129 / Left=130 / Right=131 / Home=132 / End=133 /
Delete=134 / Escape=135. They are translated make events, not raw scancodes or
key-up events. Each window queue holds 64 keys and drops newest on overflow.
Pointer events use separate queues and keep their existing packed format.

Both read syscalls open a ring-0 interrupt window and pump both hardware
FIFOs while waiting, for at most 400 timer ticks per call. This is a bounded
busy wait, not a sleeping task or a guarantee about wall-clock latency.
Pointer batches run before keyboard batches so pending clicks update focus
before pending keys. The hardware FIFOs have no shared timestamp; this does
not guarantee total ordering between simultaneous mouse and keyboard input.
The unified keyboard stream is consumed by the router while either window
read is waiting, so another consumer must not also drain that stream.

`tests/test_winkeys.py` checks focus, hover, no-focus, stale-focus, overflow,
queue isolation and cleanup in ring 0, then uses QMP clicks and keys while a
ring-3 app waits on its two app-created windows. It checks the exact sequence
window 1: a / Up / Enter, window 2: b / Down, on IR and AST kernels.
It does not claim hardware, Unicode, shift, USB, or multi-process validation.

## Persistent app-drawn bodies

SYS_WIN_FILL paints an opaque RGB24 rectangle in the window's body, with
(0,0) immediately below the title bar. Rectangles clip to the body, so an
app cannot paint over title chrome or another window. Colors must be
0..16777215 and coordinates/dimensions must be within -1048576..1048576.
An unknown window or an out-of-range argument returns -22. Nonpositive or
fully clipped rectangles are successful no-ops with no allocation.

The first visible fill lazily allocates a body buffer and initializes it to
the window's original background color. Buffers are limited to 4096 pixels
per dimension and 4194304 pixels total; an oversized body or failed heap
allocation returns -12. Moving or raising a window preserves its body;
removal or app exit frees the body buffer. Creation without drawing remains
lazy and uses the original solid-color body path.

Drawing changes stored content, not the hardware framebuffer directly.
The app can request composition and flush through SYS_WIN_PRESENT after
the kernel binds a framebuffer target.
This interface does not add a display server, automatic repaint loop,
user-mapped pixel buffers, text rendering, alpha blending or resizing.
Direct callers of kcomp.compose still own scene-background clearing; the
presentation path described below clears it automatically.

`tests/test_winpaint.py` tests body clipping, title protection, retained
content on raise/move, errors, failed allocation and heap reclamation.
A ring-3 app creates two overlapping windows and sends four fill syscalls.
A test-only exit observer captures the live scene before normal exit
cleanup, composing and flushing to a mock RGB32 framebuffer. Python checks
every one of its 3072 RGB pixels against a separate raster oracle, on IR
and AST kernels. This is not a physical-display or real-hardware test.

## Explicit scene presentation

The kernel calls `kwinroute.bind_frame(router, descriptor, background)`
with its own mapped framebuffer descriptor and desktop RGB24 color.
The descriptor must match the scene dimensions, use 3 or 4 bytes per pixel,
have enough row pitch, and have three distinct channel offsets inside a
pixel. Invalid binds return false without changing an existing binding.
The kernel is responsible for the descriptor's mapped, writable memory
and lifetime; structural checks are not address-space validation.

Ring 3 supplies no framebuffer pointer. SYS_WIN_PRESENT processes pending
pointer and key input, clears the whole back buffer to the desktop color,
composes all windows and the cursor, then flushes the complete scene to the
bound target. It returns width times height, or -19 if no router or target
is bound. Every present is a full repaint, not incremental damage tracking.
This clears stale window/cursor pixels after movement and removal. Closing
a window also presents the remaining scene when a target is bound, including
close calls made by normal app-exit cleanup. Without a target, old headless
routing/drawing behavior is unchanged.

This is still cooperative: drawing and queued input do not repaint until
present or close runs. There is no background display task, resize event,
frame timing guarantee or physical-display validation in this milestone.
`tests/test_winpresent.py` uses a kernel-bound mock framebuffer. It checks
padded RGB24 rows and guards, descriptor failures, movement/cursor clearing,
and preservation of unused RGB32 bytes. A ring-3 app paints two windows,
presents, closes the top window, and exits. All 9216 RGB pixels across those
three target states are compared to a separate Python oracle on IR and AST.
The test observer only reads target memory; it does not compose or flush.

## Byte text in window bodies

SYS_WIN_TEXT draws transparent-background 5x7 bitmap labels at fixed scale 1,
using body-local coordinates. ASCII lowercase folds to uppercase, newline
moves down 8 pixels and returns to the call's original x, and unsupported
bytes draw '?'. UTF-8 is treated as individual bytes, not Unicode glyphs.
The horizontal advance is 6 pixels. Every glyph pixel clips to the body,
including negative origins and the right/bottom edges. Existing pixels are
preserved wherever the glyph has no set bit. Present is still explicit.

Calls accept at most 256 bytes. Before copying the span, the new syscall
checks the lower canonical user range and present/user bits at every page
level touched. Missing or supervisor mappings and spans that cross into an
absent page return -14 without reading memory. Huge-page spans are rejected
by this initial interface. A zero-length span still needs a canonical user
address but does not require a mapped page or allocate a body. This check
is local to this new syscall, not a retrofit of older pointer syscalls.
Coordinates must be -1048576..1048576 and colors RGB24; invalid drawing
arguments or length return -22. Body allocation uses the same limits and
cleanup as fills. Text is copied before drawing, so changes to the source
later do not affect stored content. The current single-app model has no
concurrent page-table mutation or multi-process memory ownership guarantee.

`tests/test_wintext.py` exercises page-boundary and ancestor/leaf permission
rejection, empty text, drawing errors, allocation cleanup, and a ring-3 app
using text/present syscalls. An independent raster oracle checks all 3072
pixels for lowercase, newlines, fallback glyphs and clipping on both kernels.

## Window titles (103)

`SYS_WIN_TITLE=103(wid,address,length)` sets the text the desktop chrome
draws in a window's title bar. It uses the same canonical, present and
user-permission span check as `SYS_WIN_TEXT`; an unreadable span returns
-14, an unknown window -22, and a span longer than 64 bytes -22 rather
than a silent cut. An empty span clears the title and still needs a valid
span start.

Two bounds hold on either side of the syscall. The compositor stores at
most `kcomp.TITLE_MAX` (48) bytes, so a kernel-side caller cannot grow the
copy past the bar, and `kcomp.win_title` returns the number of bytes it
kept. The chrome then clips what it draws to the room between the traffic
lights and the right edge, ending a shortened title with two dots. A title
is therefore bounded twice: at the syscall and at the store.

Titles are byte text like the rest of the GUI, not Unicode: lowercase
folds to uppercase and an unsupported byte draws the fallback glyph.

## One frame at a time (104)

`SYS_WIN_TICK=104` takes no arguments. It pumps pending pointer and key
input, presents the scene, and returns the next queued key as
`wid * 256 + code`, or 0 when none is waiting. It never blocks.

Without it an app's only way to wait for input is `SYS_WIN_KEY_ANY`, which
sleeps up to 400 ticks and therefore repaints about once every four
seconds. A desktop needs the opposite: a frame per call, with input
applied on the next one. Keys are served by the same rotation and the same
per-window FIFO as 99, so mixing the two does not duplicate or reorder
input. Returns -19 without a bound frame target.

## Sleeping between frames (105)

`SYS_WIN_WAIT=105(limit)` pumps input, presents anything damaged, and
returns at once if there is work; otherwise it halts the CPU until the next
interrupt and re-checks, up to `limit` timer ticks. It returns the next
queued key like 104, or 0. Without a bound a caller could sleep forever, so
the limit is clamped to 1..200 and an app with nothing to wait for still
gets its frame back.

`halt_once` is `sti; hlt; cli`: interrupts are enabled only for the halt,
which is what stops a wakeup that arrives between the two from being lost.
Every pass re-checks the wake conditions after returning, so an early
wakeup costs one loop rather than a missed frame.

## Bootable session

`docs/gui-session.md` describes the single-app GRUB/ring-3 scratchpad.
Window input waits now repaint a bound target after a nonempty pointer
batch, so cursor/focus/drag changes are visible while an app waits for a
key. Without a target, the existing in-memory routing behavior is unchanged.
`pump` returns the number of pointer events processed; existing callers
may ignore it. Keyboard-only pumping does not trigger an extra repaint.

## Any-window keyboard wait (99)

`SYS_WIN_KEY_ANY=99` takes no arguments and returns zero after the existing
bounded four-second wait, or `wid * 256 + code` for an accepted key. Decode
with `wid = result >> 8` and `code = result & 255`. It pumps the same mouse
and keyboard FIFOs and repaints a bound frame on pointer batches. No router
returns zero. It never invents a recipient based on the focus at read time:
queued keys keep their original window id; closing drops that window's queue.

Each window remains FIFO. Nonempty queues are served round-robin, not in a
global cross-window timestamp order. Mixing the old per-window read and
this read consumes from the same queues, without duplicating keys. The
existing single-process ownership model still applies. Window ids stop at
9007199254740991, ensuring every encoded event fits exactly in a signed
62-bit hs Int; further creates return -12 without creating a window.
`tests/test_winkey_any.py` pins routing, rotation, old/new read interaction,
close cleanup and the largest representable event on both kernel backends.


## Scaled body text (100)

`SYS_WIN_TEXT_SCALED=100(wid,x,y,address,length,style)` preserves six
argument slots by packing RGB24 into `style` bits 0..23 and `scale-1`
into bits 24..25. Style must be 0..67108863, giving integer scales 1..4.
For example white at scale 2 is `0xffffff + 16777216`. Higher/negative
style values return-22. Coordinates and byte length have the same bounds
as syscall 98, and the entire user span goes through the same canonical,
present/user-permission checks before it is copied. Invalid spans return
-14. Empty text still requires a valid span start, but does not allocate
a body. Unknown windows, invalid coordinates/style/length return-22;
body allocation failure returns-12.

Text is transparent and body-local below the protected title strip.
Each font bit becomes a clipped `scale * scale` block. Character advance
is `6 * scale`, newline advance is `8 * scale`, and unsupported bytes
use the existing question-mark glyph. Lowercase still folds uppercase.
Every block clips before drawing, including partially visible scaled
glyphs at negative offsets or at the right/bottom body edges. No user
framebuffer pointer is accepted. Legacy 98 stays fixed-scale 1 and keeps
its existing result/validation behavior.


### Keyboard editing event codes

The backend decodes set-1 E0 make sequences `E0 4B` (Left), `E0 4D`
(Right), `E0 47` (Home), `E0 4F` (End), and `E0 53` (Delete) as ordered
input events 130..134. The normal unprefixed Escape make `01` is event 135.
These events do not enter the legacy ASCII or Up/Down navigation queues.
Up/Down retain both their event codes and legacy navigation values 1/2.
Break codes, unknown E0 sequences and E0 fake shifts are ignored. Repeated
E0 prefixes keep the next byte extended; an ordinary key after a complete
extended sequence is decoded normally. Unprefixed keypad codes are unchanged.
