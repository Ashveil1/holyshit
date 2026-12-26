# Shell-first boot

The default image boots straight into an interactive text shell, Arch-style:
no boot menu, no desktop, GRUB hands the kernel to the ring3 shell (`uush`)
and the boot framebuffer is its console. What you type echoes on screen,
output renders on screen, and the serial line keeps the raw byte log.

    scripts/build-gui-iso.sh out.iso            # shell is the default app
    scripts/build-gui-usb.sh out.img            # same, as a UEFI USB image
    scripts/build-gui-iso.sh out.iso desktop    # the desktop, explicitly

Supported here:

- the `shell` app mode of both packaging scripts, and it is the default when
  no app argument is given; the desktop modes (`scratchpad|desktop|
  desktop-disk|desktop-usb`) are unchanged and remain explicitly selectable;
- `help CMD` prints that command's one-line usage (`help: no such command NAME`
  otherwise), and `help` alone still lists every command; an unknown option is
  refused by name (`ls: unknown option -a`) rather than being looked up as a
  path; a failure names the path it failed on (`ls: no such dir PATH`,
  `cat: is a directory PATH`); `mkdir DIR...` makes every argument and reports
  each one (`made PATH`), so a second directory is never dropped silently;
  `write FILE TEXT...` reports `wrote PATH` like every other mutating command
  (B43). Gate: `tests/test_shell_messages.py` (QEMU);
- commands: `help echo cat ls mkdir rm write append cp mv edit run sync df mem head tail grep sh exit`, served by the
  kernel syscall layer over the ramdisk VFS (`run` execs an ELF from the VFS
  and is one-shot: the new program replaces the shell until it exits);
- every command line is tokenized quote-aware: text between double quotes is
  one argument and the quotes are dropped; an unterminated quote takes the
  rest of the line. `write /f "a b"` stores `a b` (inner spacing is
  preserved: `write /g "x  y"` stores `x  y`), `append` adds quoted text
  the same way, and `cat "my file"` addresses one file whose name has a
  space. Two limits stay: `run` re-joins its argument words before
  SYS_EXEC, so a quoted multi-word arg does not survive as one argv word,
  and `edit`'s dot-commands keep plain splitting. `echo TEXT...` prints its
  arguments joined by single spaces, and quoting composes with `>`/`>>`
  redirection: a `>` inside quotes stays text (`echo "a > b"` prints
  `a > b`), and a quoted word before a standalone `>` is written whole
  (`echo "x y" > /qq` writes `x y`) (QEMU sendkey gate
  `tests/test_shell_quote.py`);
- `cd [DIR]`, `pwd` and relative paths (B32): the shell keeps a working
  directory, starting at `/`. `cd DIR` enters it (`cd` alone returns to `/`;
  a missing or non-directory target prints `cd: no such dir PATH` and keeps
  the current directory); `pwd` prints it. Every path word of cat, ls, mkdir,
  rm, write, append, cp, mv, edit, `echo >` targets and the `run` program
  name is resolved against it: `.` and empty parts vanish, `..` goes up (and
  stays at `/` at the root), an absolute path means itself. `ls` with no
  argument lists the working directory. Messages show the resolved absolute
  path. `run` arguments are passed through unchanged (they are not paths).
  The working directory is remembered by the kernel, not only by the shell
  process (B40): `cd` writes it through `SYS_SETCWD` and a fresh shell reads
  it back through `SYS_GETCWD` at startup, so `run` (which replaces the shell
  until the program exits) and `exit` come back to the same directory instead
  of resetting to `/`. The kernel only remembers a path that is a directory
  when it is set, and on read it falls back to `/` if the remembered
  directory no longer exists, so a shell never respawns into a dead path; a
  fresh boot starts at `/` because nothing has been set yet. This VFS has no
  permission bits, so "unreadable" cannot happen: a removed directory is the
  only way the saved path stops being usable (QEMU sendkey gates
  `tests/test_shell_cd.py` and `tests/test_shell_cwd.py`);
- `rm PATH` removes one file and prints `removed PATH`. A directory is
  refused without `-r` (`rm: is a directory PATH`), a path that is not there
  prints `rm: no such file PATH`, and an unlink the kernel refuses prints
  `rm: cannot remove PATH`. `rm -r PATH` (B35) removes a tree bottom-up,
  children first and the directory last, so a non-empty directory is never
  handed to unlink; a tree deeper than the shell's 6-level walk limit is
  refused whole (`rm: too deep PATH`) and nothing is removed, which is the
  same limit and the same pre-check `cp -r` uses. Gate:
  `tests/test_shell_rm.py` (QEMU, two parts);
- `cp SRC DST` copies one file. It never overwrites: SRC must be a regular
  file (a missing path prints `cp: cannot read SRC`; a directory prints
  `cp: is a directory SRC` unless `-r` is given), and the final DST must not
  exist as a file or a directory (`cp: destination exists DST`, nothing
  changed, including `cp f f`). A DST whose parent directory is missing
  prints `cp: cannot write DST` and leaves no partial file. Bytes are copied
  exactly, so `cp /bin/hi /hi2` yields a program that runs;
- directory operands (B34): when DST is an existing directory, `cp` and `mv`
  put SRC inside it as `DST/<last name of SRC>` (`cp /a/f /c` copies to
  `/c/f`), and an existing final path is still refused. `cp -r SRC DST`
  copies a whole tree: DST is created and everything under SRC is copied into
  it, files byte for byte and nested directories made as they are found. A
  tree is walked at most 6 directory levels below its start (`cp: too deep
  SRC`, nothing created), because the runtime stack is 16 KiB with no guard
  page. A failed tree copy removes what it made and prints
  `cp: cannot write DST`. `mv SRC DST` with a directory SRC copies the tree,
  checks the copy against the source (names, directories, file bytes), and
  only then removes the source bottom-up (`mv: cannot write DST` or
  `mv: cannot remove SRC` on failure, the source left intact when the copy
  check fails). Gate: `tests/test_shell_dirs.py` (QEMU, three parts);
- `append FILE TEXT...` adds TEXT and a newline to the end of FILE, creating
  it when missing; when FILE is non-empty and does not end in a newline, one
  is inserted first. A directory or a missing parent prints
  `append: cannot write FILE` and changes nothing. Neither command is atomic:
  the kernel's write open truncates first, so `append` rebuilds the file
  (old text plus the new line) and, if the write is short, rewrites the old
  text once; a failure in between could still lose it. That short-write
  restore branch is defensive and untested: the shell's VFS is the RAM
  filesystem, which never writes short, and the 128 KiB KVOL cap refuses
  at `sync`, so no typed input reaches it (the kernel-level refusals are
  gated by `kernel/kvolsafety.holy`); `cp` only ever
  writes a new file and removes it again if the write is short; `write` still replaces the
  whole file. `CMD ... > FILE` creates or truncates FILE and `CMD ... >> FILE`
  appends (a newline is inserted first when FILE does not end with one), for the
  commands whose output is a whole file rather than a stream: `cat`, `head`,
  `tail`, `grep`, `echo`, and since B48 the printers `ls`, `df`, `help` and
  `pwd`, so a listing, the volume line and the command list can be collected
  as files instead of read off a screen. This is shell-level redirection to a file, not
  a file-descriptor model: there is no `<`, no `2>`, no stderr capture and no
  pipes, and a command with no file output refuses by name
  (`ls: no file output to redirect`) instead of quietly printing to the console.
  The operator must be its own word (`a>b` stays text, and a quoted `>` stays
  text) and exactly one target word must follow it: `redirect: missing redirect
  target`, `redirect: one redirect target only` (extra words or a second
  redirect) and `redirect: cannot write FILE` (directory or missing parent)
  change nothing; a failed write restores the old text or removes the file it
  just created. A line holding `|` refuses before anything runs:
  `pipes are not supported; write the output to a file and read it back`.
  Every source is read before the target is touched, which is what makes a
  failed source write nothing (`cat /nope > /x` leaves no /x) and `cat /f > /f`
  safe; `grep` that matches nothing writes nothing either, so a failed search
  never leaves an empty file behind. `cat` copies bytes as they are, so it adds
  no newline; `head`, `tail`, `grep` and `echo` write the lines they would have
  printed. Redirection is only typeable on the USB-keyboard shell image. The USB-keyboard
  shell image (kshellusb, xHCI) now types Shift: uppercase letters, `! @ # $ % ^ & * ( )`,
  `_ + : ? " ~ { }` and `> < |`, plus unshifted `= [ ] \ ; ' ` and the existing set
  (QEMU sendkey gate `tests/test_shell_shift.py`). The default PS/2 shell image types Shift too (left or right): uppercase letters and
  `! @ # $ % ^ & * ( ) _ + : ? " ~ { } > < |` come from a shifted half of the `kbdmap_`
  table that `x64gen.py` emits (language lane); the unshifted half is unchanged, so
  `= [ ] \ ; ' `` stay unmapped on PS/2 (QEMU sendkey gate `tests/test_ps2_shift.py`,
  QEMU-only, no hardware claims);
- `edit FILE` is a line editor: typed text appends a line; `.list`,
  `.del N`, `.save` and `.quit` (discard) are the commands. It loads an
  existing file's lines, and save rewrites the whole file;
- `run PROG [args...]` replaces the shell until PROG exits; the kernel then
  prints `[PROG exited CODE]` and respawns the shell (same line on serial as
  `program exit PROG CODE`, naming the path that was actually exec'd). The
  words after PROG reach the program through `argv()` (argv[0] is PROG itself
  and is skipped, hosted semantics). The vector is bounded to 16 words of at
  most 255 bytes, 2048 bytes total; a line past the bound fails with
  `exec failed` before anything is replaced;
- `run` resolves a bare program name through `/bin` (B33): a PROG word with
  no `/` that is not a file in the working directory is looked up as
  `/bin/PROG`, so `run hi` starts `/bin/hi` and the exit line says
  `program exit /bin/hi 0`. A file of that name in the working directory
  still wins (the cwd-relative path is tried first, and a file there that is
  not a program fails there), a name with a `/` is only ever a path, and a
  name that exists nowhere prints `exec failed`. `/bin` is the only lookup
  directory: there is no PATH variable and no search list. Gate:
  `tests/test_shell_runpath.py` (QEMU);
- `exit` respawns the shell getty-style, so a fresh prompt follows normal exit;
- PS/2 keyboard input with echo and backspace on the framebuffer console
  (48 columns x 16 retained lines, scrolling), 640x480 and up; backspace
  line editing (correct, erase to an empty line, no-op at an empty
  prompt) is gated end to end on both the PS/2 and USB shells by
  `tests/test_shell_backspace.py`;
- the `shell-usb` variant (`scripts/build-gui-iso.sh out.iso shell-usb`)
  takes keyboard input from a USB keyboard over xHCI instead of PS/2 (the
  kernel never reads PS/2 in this mode); the default image stays the PS/2
  shell.

- the `shell-disk` variant (`scripts/build-gui-iso.sh out.iso shell-disk`,
  ISO only) mounts a KVOL volume from the primary IDE disk at boot and
  restores its files before the packaged `/bin` is loaded; `sync` reports
  what it committed (B42): `synced N bytes, generation G`, where N is the
  image that was written and G the generation after the commit, a counter
  that only moves on success, so two syncs in a row report 1 then 2. A
  refusal names the cause and says nothing was written:
  `sync failed: no disk; nothing written`,
  `sync failed: image is N bytes, over the 131072 cap; nothing written`, or
  `sync failed: volume is read-only (corrupt mount); nothing written`. Gate:
  `tests/test_shell_sync.py` (QEMU, `disk` and `nodisk` parts). `sync` saves
  them back (`/bin` is never written to the volume in any mode, so the
  128 KiB cap counts user files only). It reports `volume: restored files`, `blank` or
  `no disk` on the console. QEMU disposable disks only: `sync` writes sector
  0 of the primary IDE disk, is not an atomic commit, and there is no
  real-hardware disk support. The default image never touches a disk;
- `df` (B39) reports the persistent volume without touching the disk:
  `volume: used N B of 128 KiB, generation G`, where N is the KRFS image size
  the current tree would sync to, 128 KiB is the KVOL cap and G the
  generation counter. Since B41 the packaged `/bin` is never serialized in
  any mode (it is reloaded from the ramdisk every boot), so N measures user
  files everywhere and a fresh image sits far under the cap; when the image
  does exceed the cap it adds ` (over cap: sync would refuse)`.
  A corrupt mount that latched the volume read-only adds
  ` (read-only: corrupt volume)`. The facts come from the additive `SYS_VOL`
  syscall, one selector per value (0 bytes, 1 cap, 2 generation, 3 latch).
  Gate: `tests/test_shell_df.py` (QEMU, both backends) and the `sys_vol`
  assertions in `kernel/kiotest.holy`;
- `mem` (B75) reports what the kernel allocator holds: `pmm: total=N used=N
  avail=N regions=N base=N image=N module=N`, one selector per value over the
  additive `SYS_MEM` syscall so no struct crosses the boundary, then a second
  line saying what the numbers mean. total is the largest single usable region
  of the bootloader's map, not the machine's RAM, and the pool excludes the
  image, low memory, the bitmap and the modules, which the line prints beside
  it. `total - used == avail` by definition, and the used frames cover the
  image and the modules. The trial prints the first line at boot, so a
  photograph of the screen answers the RAM question; the sentence stays on the
  screen only here, because the console keeps 16 rows and the boot report
  already fills them. Gate: `tests/test_trial_image.py` (QEMU, both backends)
  reads the boot line and the command's answer and asserts they describe the
  same pool, and `tests/test_trial_pixels.py` asserts the boot line is drawn;
- `cat` and `ls` end their output with a newline so the next prompt starts
  on its own line. `ls` marks a directory with a trailing slash and leaves a
  file bare (`bin/` and `motd` in `/`), one entry per line, since the VFS has
  no mode bits to show anything else (B33).
- `ls -l [DIR]` (B38) lists with the size: `SIZE NAME` for a file (bytes,
  from the VFS through the additive `SYS_STAT`, which answers the size, -3 for
  a directory and -2 for a missing path) and `- NAME/` for a directory, one
  entry per line. Plain `ls` is unchanged, and a path that is not a directory
  still prints `no such dir`. Gate: `tests/test_shell_lssize.py` (QEMU) and
  the `stat` assertions in `kernel/kiotest.holy`;
- a listing is never truncated (B36): the shell reads one entry at a time
  through the kernel's `SYS_LSNAME` (the name at a position, 0 past the end,
  -2 when the path is not a directory) and pages until the kernel says there
  are no more, instead of reading the whole listing into one 1024-byte buffer
  and losing whatever did not fit. `cp -r`, `rm -r` and the depth check walk
  directories through the same helper, so a big directory is copied and
  removed whole. `SYS_LS` is unchanged for its other callers. A single name
  longer than 256 bytes is still cut at the buffer, which no path in the
  image comes near. Gates: `tests/test_shell_lsbig.py` (400 names, QEMU) and
  the `lsname` assertions in `kernel/kiotest.holy`.
- `head [-N] FILE` and `tail [-N] FILE` (B44) print the first or last N lines
  of a file, 10 when `-N` is left out, and a file shorter than N prints whole.
  A count that is not a positive integer is refused by name
  (`head: bad line count -x`), a directory is `head: is a directory PATH` and
  a missing file `head: no such file PATH`. Gate:
  `tests/test_shell_slices.py` (QEMU, both backends);
- `grep [-n] PATTERN FILE...` (B44) prints the lines of each named file that
  contain PATTERN as a literal substring, not a regular expression; `-n`
  prefixes each line with its 1-based line number, and with more than one file
  every line is prefixed with the path it came from, resolved against the
  current directory (`/pat.txt:needle one`), so two files of the same name in
  different directories stay apart. A file that does not match prints
  nothing and the search carries on, a missing file prints
  `grep: no such file PATH` while the remaining files are still searched, and
  when nothing matched at all it ends with `grep: no match for "PATTERN"` so a
  silent success is never ambiguous. `head`, `tail`, `grep` and the pager all
  take a line from the same helper, so they agree on what a line is. Gate:
  `tests/test_shell_slices.py` (QEMU, both backends);
- every line has a code and the next line can read it (B48): 0 did what it
  said, 1 refused, 2 was `exit`. After the line runs, the shell stores the code
  as `$status`, so `cat /nope` then `echo $status` prints 1 without anything
  matching English. `status` is a reserved name: an assignment to it is
  overwritten by the next line. `sh -k FILE` keeps going past a failing line
  and counts them in the closing line (`script /f.txt: 2 commands, 1 failed`),
  which is what lets a script read `$status` on the line after a failure;
  without -k the script stops there and the next line never runs. A program
  started with `run` is different: it replaces the shell, so the code it exits
  with is what the fresh shell reads at startup, through the additive
  `SYS_LASTEXIT` (101), and `$status` shows it before the first line runs.
  70 means the program died instead of saying it failed, and a program that
  exits 70 deliberately is indistinguishable from one that crashed; a program
  that exits 3 is read as having said nothing, because 3 is the value the
  runtime uses for "no code" when a program falls off the end. Gate:
  `tests/test_shell_status.py` (QEMU, both backends, status, capture, reserved,
  program and result parts);
- every script also reports itself in one machine-shaped line, printed on every
  path a script can take, with the English sentence still printed beside it for
  people (B50):
  `script: result ran=N total=N failed=N code=N name=PATH`. The field names and
  their order are the contract. `ran` is how many command lines the script
  started, including the one that stopped it, because a line that refused did
  run; `total` is how many the file holds; `failed` is how many refused; `code`
  is 0 when every line did what it said, 1 when a line refused (with `-k`, at
  least one did), and 2 when a line was `exit`. `name` is the script resolved
  against the working directory, and it comes last and unquoted because a path
  may contain spaces: the value runs to the end of the line, so a parser never
  has to know where a name stops. A script that never started - missing, a
  directory, over the size cap - still prints it, with
  `ran=0 total=0 failed=0 code=1`, so a reader never has to guess whether a
  missing result means failure or nothing to report. The machine line counts
  lines started and the English stop line counts lines that completed, so a run
  that stopped on its first line reads `ran=1 failed=1` beside "0 commands ran":
  subtract `failed` from `ran` for what finished, and read `ran` for how far the
  script got;
- `sh FILE` (B45) runs a file's lines as commands, one per line, through the
  same dispatch a typed line uses, so a script cannot drift from the prompt.
  A blank line and a line whose first non-space character is `#` are skipped
  and do not count as commands. A full run ends with
  `script /s.txt: 4 commands, 0 failed`. A line that refuses stops the script
  and names itself, `script: stopped at line 2 of 4; 1 command ran`, and the
  success sentence is never printed for a stopped run, so a half-run cannot be
  read as a full one. `exit` inside a script stops the script
  (`script: line 2: exit`) and leaves the shell alive. `sh`, `run` and `edit`
  are refused inside a script (`script: line 2: sh cannot run inside a
  script`) because a script has nobody to type, and `cat` of a long file
  inside a script prints the whole file instead of waiting for Enter. A script
  over 64 KiB is refused by name
  (`sh: script too large PATH (limit 65536 bytes)`), a missing file is
  `sh: no such file PATH` and a directory `sh: is a directory PATH`. This is
  not a language: no conditionals, no loops, no exit status, no pipes and no
  nested scripts. A script line can redirect to a file and can use variables,
  because a line is a command. Gate:
  `tests/test_shell_script.py` (QEMU, both backends);
- variables and script arguments (B47): `NAME=value` as a whole line sets a
  variable, and `$NAME` in any word is replaced with its value. The table is
  one Dict in the shell process, so this is the language's own storage and not
  a second language; there is no parser, no grammar and no new way to split a
  line. `$1`..`$9` are the arguments of the script that is running, and
  `sh FILE ARG...` passes them. Substitution runs after the pipe and operator
  parse, so a value can never become an operator: `T=a>b` then `echo $T` prints
  `a>b` and creates no file, and a value holding `|` is never seen as a pipe.
  A `$` that does not name a set variable is left exactly as typed, so a
  literal `$` needs no escape (`echo $NOPE` prints `$NOPE`) and `$$` is one
  `$`. There is no field splitting: a value with spaces stays one word. The
  table dies with the shell, so `exit` and `run` both lose it, and `help`
  says both things too. Gate:
  `tests/test_shell_vars.py` (QEMU, both backends, vars, args and safety
  parts);
- whether a line failed is recorded, not guessed (B45): every command that
  refuses calls one `bad()` helper that prints the message and marks the line
  failed, so a script can stop on the line that refused instead of reading the
  text it just printed. The dispatch itself moved out of the prompt loop into
  `runline`, which both a typed line and a script line go through, and which
  answers 0 (did what it said), 1 (refused) or 2 (exit);
- `cat <file>...` (B27) prints each named file in argument order. A missing
  file prints `no such file <path>` and the files after it are still printed.
  A directory counts as a missing file. Gate: tests/test_shell_cat.py (QEMU).
- a file longer than one screen is paged (B37): `cat` prints 14 lines, then
  `--- more (Enter to continue, q to quit) ---` and waits for one keyboard
  line. Enter prints the next page, a line starting with `q` stops with
  `cat: stopped`. A file of 14 lines or fewer prints exactly as before with
  no marker and no key read, so scripts and the existing gates are unaffected.
  An empty line arrives as zero bytes from SYS_READ, which the pager treats as
  a plain Enter rather than as a lost key. The page size is fixed at 14
  because the console keeps 16 lines. Gate: tests/test_shell_pager.py (QEMU,
  a 40-line file staged into the ramdisk).
- `run` bare-name lookup through `/bin` and the `ls` directory marker are
  gated by `tests/test_shell_runpath.py` (B33, QEMU sendkeys, both kernel
  backends).
- Command-history recall (up/down arrows) is not available and is parked on
  the language lane: the shell's readline is kernel-side and simple
  (single-character keys plus backspace), and the PS/2 scancode-to-character
  table that would deliver arrow keys is emitted by `x64gen.py`'s `kbdmap_`.
  Until that map carries arrow keys, the shell has no history navigation.
- `mv <src> <dst>` (B28) copies the file, checks the copy is byte-identical,
  then removes the source. It never overwrites an existing file or directory,
  refuses a missing source and a missing destination parent, and leaves the
  source intact after every refusal. A directory source takes the B34
  copy-check-remove path above instead. Gate: tests/test_shell_mv.py (QEMU).

## Messages and settings a program may read

Two kinds of output, kept apart on purpose. The English stays good for people
and may be improved; the machine-shaped lines below are a contract, and
changing one of them requires a `VERSION` bump and a note here.

Load-bearing, safe to rely on:
- `script: result ran=N total=N failed=N code=N name=PATH` - every script run,
  every path, field names and order fixed, `name` last so a path with a space
  cannot break the line (B50).
- `program exit NAME CODE` - printed by the kernel when a program started with
  `run` ends, `CODE` being 0..255, with ` (runtime error)` appended when the
  program died instead of saying it failed (code 70).
- `$status` - the shell's number for the previous line, 0 / 1 / 2, and after a
  `run` the code the program exited with (0..255, 70 when it died). This is the
  supported way to read success or failure; matching the sentences below is
  not.
- `$quiet` - the one setting here rather than a message: a driver writes it
  instead of reading it. `0` or an empty value turns the banner and the prompt
  on, anything else turns them off, and reading it gives the value in force,
  including in the shell that `run` starts, because the kernel holds it (B51).
  It is decoration only: refusals, the English result lines and every machine
  line above still print, which is what makes it safe to leave on while a
  driver reads the output.

Three sets of numbers meet here and they are not interchangeable. A line's code
is the shell's own 0 / 1 / 2, and so is `code=` on the result line, where 2
means a line was `exit` rather than anything going wrong. A program's exit code
is its own 0..255, and that is the number in `program exit NAME CODE`. The
driver's codes are a third set: 1 when it cannot read or use the source, 2 for
usage, 70 for an error the language reported, 97 for the overflow trap, as
`docs/exit-codes.md` has it. A `code=2` on a script result never means the
driver was called wrong.

English, for people, not a contract: every refusal (`<command>: <what
happened> PATH`), `grep: no match for "PAT"`, the pager prompt, `(empty)`, the
banner. They name what happened and they may change when the wording improves,
which it did three times in one week.

This does not provide a USB keyboard at the shell (the desktop's xHCI path
is a separate target), a scripting language, pipes, a file-descriptor model
or redirection of anything but a command's own file output, disk writes
beyond the existing kvfs semantics, networking, or any claim about specific
machines. The desktop stays in the tree and its gates unchanged.

Verified by `tests/test_shell_boot.py` on both kernel backends: the
packaging script's no-argument default build is proven byte-identical to the
reference kernel/user builds, then the image boots as a BIOS El Torito ISO
and as OVMF USB mass storage, a typed session (help, ls, cat, write, rm,
exit) is asserted on the serial log, the framebuffer screendump proves the
console rendered it, and `exit` is followed by a fresh shell prompt.
