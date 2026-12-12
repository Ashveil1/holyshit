#!/usr/bin/env python3
"""Run every holyshit suite: python3 tests/run_all.py [--quick]

--quick skips test_xkernel.py (needs qemu-system-x86_64 and boots 24 kernels).

Suites:
  test.py         51  interpreter (reference semantics)
  test_native.py  52  gcc native backend, byte-identical to interp
  test_fmt.py      4  formatter canonical + idempotent + same behavior
  test_x64.py    102  x86-64 backend, static ELF, no gcc
  test_ir.py     141  IR: build/verify/exec byte-identical to interp
  test_irx64.py   44  IR->x64 ELF agrees with AST-path ELF
  test_xkernel.py 291 freestanding kernel booting on QEMU
  test_examples.py 17  every examples/*.holy still runs (interp + native)
  test_lsp.py     25  language server over stdio
  test_docs.py    41  doc examples really run, links + api.json stay in sync
  test_selfhost.py 808 self-hosted lexer/parser/formatter (hs) match the Python ones on every repo .holy
  test_run.py     45  `hs run` backend choice, fallback, overrides
  test_asm.py      1  selfhost/asm.holy (assembler in hs) == x64.py byte for byte (17.8k instrs)
  test_elf.py      1  selfhost/elf.holy (ELF writer in hs) == x64.py pack() byte for byte
  test_irlib.py    1  selfhost/irlib.holy (IR loader in hs) == ir.parse_module on every lowerable repo program
  test_gcrt.py     1  selfhost/gcrt.holy (allocator/GC emitter in hs) == gcrt.py byte for byte
  test_be.py      58  selfhost/be (irx64 + x64gen runtime translated to hs) == irx64.py images
  test_cc.py      79  selfhost/cc.holy (compiler written in hs) emits ELFs equal to interp
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

SUITES = [
    ("test_holy_native.py", "x64/native hosted .holy import bridge"),
    ("test.py", "interpreter"),
    ("test_native_strings.py", "UTF-8 literals and embedded-NUL display/key bytes"),
    ("test_native.py", "native (gcc)"),
    ("test_fmt_controls.py", "formatter preserves every ASCII control byte"),
    ("test_fmt.py", "formatter"),
    ("test_x64.py", "x64 backend"),
    ("test_holy_bridge.py", "reference/GCC/LSP .holy compatibility stage"),
    ("test_ir_profile.py", "bounded opt-in IR execution profiling, not JIT"),
    ("test_ir.py", "IR (build/verify/exec)"),
    ("test_write_bytes_x64.py", "x64 write_bytes matches interp output and validation"),
    ("test_std_path.py", "pure-hs POSIX lexical paths across reference/IR/native routes"),
    ("test_std_str.py", "pure-hs std.str text helpers across reference/IR/native routes"),
    ("test_std_fmt.py", "pure-hs std.fmt string formatting across reference/IR/native routes"),
    ("test_std_list.py", "pure-hs std.list everyday helpers across reference/IR/native routes"),
    ("test_agent_core.py", "pure-hs local agent core vs Python oracle across reference/IR/native routes"),
    ("test_agent_lineage_fetch.py", "A19 corpus-lineage labels: mixed corpus+HTTP collapse, pinned transcript, interp+native"),
    ("test_agent_patgen.py", "A20 offline pattern-candidate generator vs Python oracle (interp + native)"),
    ("test_agent_proposals.py", "A20 proposal store, repl patterns commands, reader isolation"),
    ("test_agent_shadow.py", "A21 shadow matching, review packets, reader isolation"),
    ("test_agent_review.py", "A21.2a delegated review gate, attestations, lineage"),
    ("test_agent_learned.py", "A21.2b activation, fail-closed loader, core learned matcher"),
    ("test_agent_integrity.py", "A22.0 strace/network-namespace audit of the learned-pattern lifecycle"),
    ("test_agent_registry.py", "A22.1 predicate/type registry: verified-only TYPE_MISMATCH, reader isolation"),
    ("test_agent_tripwire.py", "A22.2 tripwires: T1/T2 quarantine state machine, fail-closed, event classes"),
    ("test_agent_reviewers.py", "A22.3 reviewer budgets, suspension and isolated canaries"),
    ("test_agent_leakage.py", "A22.4 leakage guard: cutoffs, pre-shadow exclusion, held-out, circular learning"),
    ("test_agent_selfeval.py", "A23.0 self-eval harness: deterministic report, ledger, isolation, contamination"),
    ("test_agent_selfeval_baseline.py", "A23.2 baselines: frozen/rolling, comparability, regression reporting, ops snapshot"),
    ("test_agent_selfeval_thai.py", "A23.3 Thai dataset format: owner path + thai-core AI-authored evidence rules"),
    ("test_agent_thai_correct.py", "A25.2 shape-scoped Thai correction through the real native repl"),
    ("test_agent_thai_pron.py", "A25.3 Thai pronoun clarification through the real native repl"),
    ("test_agent_relenum.py", "RE forward relation enumeration: what does X have / what can X do (native repl + Oracle + base differential)"),
    ("test_agent_thaiq.py", "TH Thai question-ack + capability answer (native repl + Oracle + base differential)"),
    ("test_agent_pluralq.py", "PLURAL-Q are-questions and copula glue (native repl + Oracle)"),
    ("test_agent_cortex.py", "CTX deterministic planner: move choice, confidence gate, trace"),
    ("test_agent_readacc.py", "TH2 accept reading (explicit owner acceptance) + extraction precision/recall smoke measurement (native + Oracle + base differential)"),
    ("test_agent_relrev.py", "RV reverse relation enumeration: what has X / what can V (native repl + Oracle + base differential)"),
    ("test_agent_relin.py", "RI reverse is-in listing: list things in X (native repl + Oracle + base differential)"),
    ("test_agent_pron2.py", "PRON2 EXPERIMENTAL opt-in stateful Thai pronoun clarification (native repl + Oracle, default off)"),
    ("test_agent_kindlist.py", "KL reverse is-a listing: which/list <kind> (native repl + Oracle + base differential)"),
    ("test_agent_fetch.py", "A18.1 EXPERIMENTAL read-url semantic transcript vs fixture server (interp + native)"),
    ("test_agent_fetch_timeouts.py", "A18.2 read-url bounded transport: idle/deadline/caps vs fixture server (interp + native)"),
    ("test_claim_view_contract.py", "A24.0a claim-view contract: reference model + shared fixtures (spec only)"),
    ("test_claim_view_0b_oracle_selfcheck.py", "A24.0b DRAFT Oracle self-conformance (not a production test)"),
    ("test_claim_view_0b_relindex.py", "A24.0b slice 1: exact-keyed relation index lifecycle vs Oracle model (standalone, not wired)"),
    ("test_claim_view_0b_relindex_routes.py", "A24.0b slice 1: relation index on all 7 execution routes (standalone)"),
    ("test_claim_view_0b_holy_parity.py", "A24.0b slice 2a: Holy view full-result parity vs Oracle (standalone, not wired)"),
    ("test_claim_view_0b_holy_readonly.py", "A24.0b slice 2a: Holy view read-only, no lazy init (standalone)"),
    ("test_claim_view_0b_holy_routes.py", "A24.0b slice 2a: Holy view on all 7 execution routes (standalone)"),
    ("test_claim_view_0b_epoch.py", "A24.0b slice 2 step 1: cvgen invalidation epoch soundness through real core respond()"),
    ("test_claim_view_0b_wire.py", "A24.0b slice 2: repl-only wire over real core states, fail-closed rebuild, identity (not activated)"),
    ("test_claim_view_0b_wire_routes.py", "A24.0b slice 2: wire on all 7 execution routes (not activated)"),
    ("test_claim_view_0b_cvsort.py", "A24.0b slice 1c: byte-wise stable merge sort vs Python bytes order (standalone)"),
    ("test_agent_bench.py", "agent hosted resource benchmark quick gate and held-out dialogue check"),
    ("test_agent_corpus_benchmark.py", "A19.1 preflight dict benchmark boundedness and stop-reason gate (tiny scale)"),
    ("test_agent_corpus_preprocess.py", "A19.1 corpus preprocessing: golden NDJSON fixture, redirect resolution, identity sidecar"),
    ("test_agent_corpus_driver.py", "A19.1 bounded corpus driver: injection boundary, skips, resume, generation-commit durability, ceiling refusals"),
    ("test_append_bytes_x64.py", "x64 append_bytes incremental append, parity and validation"),
    ("test_run_all_suites.py", "run_all SUITES registration gate for stage suites"),
    ("test_parselib_builtins.py", "parselib BUILTINS reserved-name sync with interp"),
    ("test_mkverify_semantics.py", "disposable mkverify semantic differential and exact adaptation guards"),
    ("test_mkverify_atomic.py", "mkverify failure-atomic maintainer output plumbing"),
    ("test_py2hs_comp_preflight.py", "py2hs comprehension subset preflight"),
    ("test_py2hs_corpus.py", "py2hs frozen corpus byte-exact goldens and fail-closed diagnostics"),
    ("test_pylex.py", "C2 pylex hs Python-subset lexer vs CPython tokenize byte-exact"),
    ("test_pyparse.py", "C2 pyparse hs Python-subset parser vs CPython ast byte-exact"),
    ("test_pygen.py", "C2 pygen hs py2hs translator port vs py2hs.py byte-exact"),
    ("test_pygen_native.py", "C2 pygen xbuild-compiled translator vs py2hs.py byte-exact"),
    ("test_pygen_seed_build.py", "C2 hosted-seed translator build identical + smoke"),
    ("test_mkbe_pipeline.py", "C2 Python-free mkbe regenerates be.holy byte-identically"),
    ("test_py2hs_slice_step.py", "py2hs explicit slice steps fail closed"),
    ("test_py2hs_builtins.py", "py2hs HS_BUILTINS/HS_RESERVED cover interp builtins; nm collision renaming"),
    ("test_byteops.py", "byte_len/byte_find/byte_at parity and errors on interp/native/x64"),
    ("test_utf8_decode.py", "utf8_decode CPython-exact replace/strict on interp/native/x64/AST (C17)"),
    ("test_json_chunks.py", "JSON shared-chunk encoder byte and depth boundaries"),
    ("test_jsonbytes.py", "JSON non-ASCII byte offsets, escaping and error surfaces"),
    ("test_json_str_routes.py", "json_str CPython ensure_ascii contract byte-identical on all routes"),
    ("test_floatovf_seed.py", "overflowing float literals: seed compiles without hanging, exact values on 3 routes"),
    ("test_str_cmp_routes.py", "C24 string compare (6 ops) unsigned UTF-8 order byte-identical on all routes"),
    ("test_claims_review_adapter.py", "claims review adapter advisory-only: export/ingest validation, never promotes to fact"),
    ("test_unbound_read_routes.py", "C16 unbound global/local read raises unknown variable on all routes"),
    ("test_l0_report_card.py", "L0 measurement harness: held-out P/R/F1 + leakage pins vs baseline report card"),
    ("test_trader.py", "trader v1 self-tests: ingest/backtest/ledger units, pure python, no broker or money path"),
    ("test_lexth.py", "L1.1 Thai lexicon boundary check: carrier list integrity + CC0 license presence"),
    ("test_agent_whsubject.py", "wh-word subject inputs: known fact answered, never taught, no fact written; oracle == hosted interpreter"),
    ("test_agent_negation_polarity.py", "polarity guard: positive reading whose subject ends in the negator abstains for the whole sentence; oracle == hosted interpreter"),
    ("test_rawbytes.py", "read_mem raw-byte path pins current per-backend divergence"),
    ("test_bytes_type.py", "Bytes stage 1: read_bytes and byte_* on Bytes (interp only)"),
    ("test_irx64_text_errors.py", "IR direct text errors keep source lines; alias/arity/native gaps pinned"),
    ("test_irx64.py", "IR->x64 differential"),
    ("test_xkernel.py", "kernel on QEMU"),
    ("test_keycode_native.py", "native keyboard integer code image and finite polling allocations"),
    ("test_keyboard_queue.py", "deterministic keyboard FIFO/overflow/IF/readkey on QEMU"),
    ("test_mouse_packet.py", "PS/2 mouse packet decode/FIFO and real IRQ12 injection on QEMU"),
    ("test_mouse_syscalls.py", "pointer-event syscalls to ring 3: decode pins + injected delivery on QEMU"),
    ("test_winevents.py", "compositor-routed window events to ring 3: chrome policy + injected delivery on QEMU"),
    ("test_winlifecycle.py", "ring-3 window create/close lifecycle + blocking routed reads on QEMU"),
    ("test_winkeys.py", "focused-window keyboard routing + ring-3 injected delivery on QEMU"),
    ("test_winpaint.py", "ring-3 window body fills, clipping, cleanup and compositor pixels on QEMU"),
    ("test_winpresent.py", "ring-3 present and close/exit repaint into kernel-bound targets on QEMU"),
    ("test_mbmodules.py", "bounded MB2 module decoding and malformed-chain pins"),
    ("test_winkey_any.py", "any-window keyboard recipient identity and fair queues"),
    ("test_notebuf.py", "bounded cursor note editor and independent edit oracle on both x64 backends"),
    ("test_uefi_desktop.py", "OVMF UEFI GRUB low-module desktop and untouched disk"),
    ("test_desktop_disk.py", "explicit disposable-disk note saves and full reboot restores"),
    ("test_desktop_session.py", "GRUB multi-window notes and persistent launcher"),
    ("test_gui_session.py", "GRUB ring3 scratchpad focus/edit/drag/exit framebuffer"),
    ("test_winscale.py", "ring3 scaled body text1x..4x and clipped pixel oracle"),
    ("test_wintext.py", "ring-3 clipped body text and user span validation on QEMU"),
    ("test_timer_irq.py", "deterministic timer IRQ GPR preservation"),
    ("test_kernel_ir.py", "retained AST kernel reference on QEMU"),
    ("test_kernel_default.py", "public kernel IR selection"),
    ("test_ast_import_cycle.py", "AST backend survives package-cycle imports (std.font)"),
    ("test_font.py", "bitmap label font independent pixel oracle"),

    ("test_lineedit.py", "bounded ASCII state and actual keyboard edits"),

    ("test_gfx.py", "software RGB surface pixel oracle and QEMU execution"),

    ("test_fbinfo.py", "strict direct RGB framebuffer tag decoding"),
    ("test_kfont_bytes.py", "raw-byte framebuffer font spans and finite allocation proof"),
    ("test_kfont.py", "direct framebuffer font guarded RGB24/32 QEMU oracle"),
    ("test_kfont_ext.py", "kernel console font draws the extra typeable ASCII symbols exactly (QEMU)"),
    ("test_owned_space.py", "owned frame/table rollback and 100-cycle reclamation"),
    ("test_low_elf.py", "bounded ELF load and ring3 execution in private root"),
    ("test_owned_elf.py", "owned ELF load/run/exit/cleanup 100-cycle lifecycle"),
    ("test_address_space.py", "private low virtual mapping CR3 round trips"),
    ("test_linux_static.py", "experimental separate static Linux write/exit personality"),
    ("test_kcommand.py", "bounded shared OS command API on QEMU"),
    ("test_command_console.py", "separate command console actual GRUB/PS2 result pixels"),
    ("test_console_buffer.py", "fixed OS console storage and repeated edits"),
    ("test_console_state.py", "bounded display-only multi-line transcript model"),
    ("test_console_fixed.py", "fixed byte console actual GRUB keyboard/display"),
    ("test_console_render.py", "integrated fixed console redraw allocations and pixels"),
    ("test_console_session.py", "GRUB multi-submission transcript and text pixels"),
    ("test_console_kernel.py", "GRUB keyboard console actual text pixels"),
    ("test_framebuffer_kernel.py", "GRUB framebuffer native image and guest pixels"),
    ("test_ksurface.py", "GRUB double-buffered surface full and partial flush pixels"),
    ("test_ahci.py", "opt-in AHCI read-only DMA, high LBA, UEFI, EIO/timeout and immutable disks"),
    ("test_nvme.py", "opt-in NVMe read-only DMA, high LBA, UEFI, EIO/timeout and immutable disks"),
    ("test_serialwait.py", "serial wait helper: complete footer line, partial prefix rejected, timeout and exit loud"),
    ("test_xhci.py", "opt-in USB HID over xHCI, QMP-injected reports, stall terminal and refusals"),
    ("test_usb_desktop.py", "opt-in USB xHCI desktop input routing, QMP typing and window drag in pixels"),
    ("test_usb_boot.py", "GPT/ESP USB image booted as usb-storage under OVMF, packaging identity, no writes"),
    ("test_shell_boot.py", "shell-first default boot: typed sh> session, framebuffer console pixels, respawn, BIOS+USB media"),
    ("test_shell_disk.py", "persistent shell-disk: KVOL survives reboot, /bin excluded from saves, RAM-only refusal"),
    ("test_shell_edit.py", "shell edit line editor: load, change, save, persistence across reboot (QEMU)"),
    ("test_shell_run.py", "shell run reports exited program status, shell respawns (QEMU)"),
    ("test_shell_run_args.py", "run PROG args: argv reaches the program, oversized vector refused before exec"),
    ("test_shell_files.py", "shell cp/append: exact copy, no overwrite, refusals leave files intact (QEMU)"),
    ("test_shell_shift.py", "USB keyboard shift: uppercase, shifted symbols > < |, no sticky shift (QEMU)"),
    ("test_shell_redirect.py", "shell echo > and >> on the USB shell: create, truncate, append, refusals leave files intact (QEMU)"),
    ("test_shell_cat.py", "shell cat with several files: argument order, missing file named, rest still printed (QEMU)"),
    ("test_ps2_shift.py", "PS/2 keyboard shift (x64gen kbdmap_): uppercase, shifted symbols, left+right Shift, no sticky shift, unshifted unchanged (QEMU)"),
    ("test_shell_mv.py", "shell mv: moves exact bytes, no overwrite, refusals leave the source intact (QEMU)"),
    ("test_shell_quote.py", "shell-wide double-quote grouping: quoted arg is one word, quotes stripped, write/append/cat take quoted text and paths, quoted > stays text (QEMU)"),
    ("test_shell_cd.py", "shell working directory: cd/pwd, relative paths for cat/ls/mkdir/rm/write/cp/mv, .. and ., cd to a missing dir refused (QEMU)"),
    ("test_shell_runpath.py", "shell run bare name via /bin and ls directory markers (QEMU)"),
    ("test_shell_dirs.py", "shell directory operations: cp -r tree copy, mv of a directory as copy-check-remove, cp/mv into an existing directory (QEMU)"),
    ("test_shell_rm.py", "shell rm: one file, a directory refused without -r, rm -r removes a tree bottom-up, too-deep tree refused whole (QEMU)"),
    ("test_shell_lsbig.py", "shell big directory: 400 names listed in full, no 1024-byte truncation (QEMU)"),
    ("test_shell_pager.py", "shell cat pager: 14 lines then a marker, Enter continues, q stops, short files unchanged (QEMU)"),
    ("test_shell_backspace.py", "shell line editing: Backspace corrects, erases and is a no-op at an empty prompt, PS/2 and USB shells (QEMU)"),
    ("test_shell_recycle.py", "user-session frame recycling: 20 run+exit cycles, no per-start frame leak"),
    ("test_pci.py", "QEMU PCI config-space enumeration pinned vs monitor topology"),
    ("test_kcomp.py", "QEMU compositor window/z-order/cursor pixels on mock framebuffer"),
    ("test_examples.py", "examples"),
    ("test_lsp.py", "language server"),
    ("test_lsp_native.py", "native language server differential vs lsp.py"),
    ("test_repl_native.py", "native repl session differential vs interp.py --repl"),
    ("test_netguard.py", "outbound private-network guard and bounded recv timeouts on interp and native"),
    ("test_docs.py", "docs"),
    ("test_selfhost.py", "self-hosted lexer/parser/fmt vs Python"),
    ("test_selfhost_fmt_comments.py", "optional hs formatter comments vs Python oracle"),
    ("test_run.py", "hs run backend selection"),
    ("test_klink.py", "multiboot linker in hs vs Python kernel ELF"),
    ("test_asm32.py", "boot assembler in hs vs x64.Asm32"),
    ("test_asm.py", "assembler written in hs vs x64.py"),
    ("test_elf.py", "ELF writer written in hs vs x64.py"),
    ("test_irlib.py", "IR loader written in hs vs ir.py"),
    ("test_gcrt.py", "allocator/GC emitter written in hs vs gcrt.py"),
    ("test_normalize.py", "normalized parser AST in hs vs interp.py"),
    ("test_pipeline.py", "source-to-optimized-CFG pipeline in hs vs Python"),
    ("test_iropt_hs.py", "CFG optimizer in hs vs iropt.py (interp + x64)"),
    ("test_verify_hs.py", "CFG verifier in hs vs ir.py (valid + malformed modules)"),
    ("test_irbuild_diagnostics.py", "IR builder exception evidence preserves original failure details"),
    ("test_irbuild.py", "AST-to-IR builder in hs vs ir.py (interp + x64)"),
    ("test_zlib.py", "real zlib roundtrip through typed C bridge on four routes"),
    ("test_ffi_variadic.py", "typed C variadic declaration and promoted ABI arguments"),
    ("test_ffi_u64.py", "negative U64 extern conversion before C side effect"),
    ("test_ffi_stack.py", "SysV stack arguments beyond integer and float registers"),
    ("test_ffi_registers.py", "independent SysV mixed FFI register banks"),
    ("test_call0.py", "unsafe zero-argument C ABI entry invocation"),
    ("test_native_interp_command.py", "Python-free hs interpreter command"),
    ("test_native_jit_command.py", "Python-free eager JIT command"),
    ("test_jitsections.py", "unpacked JIT sections relink to identical ELF"),
    ("test_jitextern.py", "eager in-process dynamic symbol binding"),
    ("test_cold_list.py", "cold interpreter-owned flat-list aliases and budgets"),
    ("test_cold_native.py", "explicit cold/native immediate-scalar boundary"),
    ("test_cold_text_list.py", "cold text elements and lazy ternaries with flat Lists"),
    ("test_cold_text.py", "bounded cold ASCII text values and accounting"),
    ("test_cold_text_slice.py", "bounded cold text slices with clamped bounds and byte accounting"),
    ("test_cold_iterseq.py", "bounded cold iteration over text and flat Lists"),
    ("test_cold_search.py", "bounded cold text find and contains over text and flat Lists"),
    ("test_cold_split_join.py", "bounded cold split/join over text and flat Lists"),
    ("test_cold_convert.py", "bounded cold str/int conversions with byte accounting"),
    ("test_cold_range.py", "bounded cold range Lists with creation/slot budgets"),
    ("test_cold_print.py", "bounded cold multi-value print with scalar display forms"),
    ("test_cold_dict.py", "bounded cold flat Dicts with creation/slot budgets"),
    ("test_cold_list_slice.py", "bounded cold flat List slices with copy semantics and slot accounting"),
    ("test_cold_equality.py", "bounded cold List/Dict equality with value semantics"),
    ("test_cold_intops.py", "bounded cold Int30 modulo/bitwise/shift operators"),
    ("test_cold_raise.py", "bounded cold raise/assert without exception objects"),
    ("test_cold_parity.py", "cold/reference parity audit over the documented subset"),
    ("test_cold_scalar.py", "self-hosted cold scalar IR execution, no target code generation"),
    ("test_jit_dynamic.py", "runtime scalar arguments through one native global shim"),
    ("test_jit_dispatch.py", "dynamic target global/closure scalar invocation"),
    ("test_jit_function.py", "repeated exact-key scalar native calls with retained target state"),
    ("test_jit_sequence.py", "sequential independent native runtime/error teardown"),
    ("test_jit_status.py", "isolated native exception outcome and post-error heap teardown"),
    ("test_jit_owned.py", "normal-return target heap mapping destruction"),
    ("test_jit_return.py", "one-shot native module return, not mixed tiers"),
    ("test_jitrun.py", "experimental eager in-process hs JIT"),
    ("test_jit_corpus.py", "JIT-vs-interp byte parity on the full tests/ corpus"),
    ("test_golden.py", "JIT-vs-frozen-golden corpus parity without a live interpreter"),
    ("test_a64asm.py", "A64 assembler written in hs vs a64shim.py"),
    ("test_a64compiler.py", "hs source compiler AArch64 complete-image oracle and execution"),
    ("test_arm64_asm.py", "A64 assembler + ELF writer, run under qemu-aarch64 or natively"),
    ("arm64_corpus.py", "IR backend -> arm64 ELF under qemu-aarch64, differential vs interp (69/85, pinned)"),
    ("test_hotleaf.py", "opt-in x64 hot pure-leaf threshold, guard and ownership checks"),
    ("test_irprofile_hs.py", "bounded opt-in hs interpreter function/block counters"),
    ("test_irinterp.py", "hs-written IR interpreter tier: byte parity vs interp.py, pinned refusals"),
    ("test_irinterp_ffi.py", "opt-in hosted IR FFI: fixed SysV scalar calls, checked conversions and W^X adapters"),
    ("test_jit_startup.py", "JIT startup: <50ms driver gate + launcher verification memoization"),
    ("test_ir_unbox.py", "raw-Int unboxed arithmetic parity: outputs, errors, exit codes"),
    ("test_ir_params.py", "raw-ABI direct-call parity: outputs, errors, exit codes"),
    ("test_jitimage.py", "relocated RX code and RW data in hs"),
    ("test_jitmem.py", "executable-memory groundwork, W^X and generated code"),
    ("test_native_bundle.py", "relocated native directory without checkout/Python/gcc"),
    ("test_native_check.py", "native hs check differential vs python3 hs.py check"),
    ("test_native_test.py", "native hs test differential vs python3 hs.py test"),
    ("test_native_explain.py", "native hs explain differential vs python3 hs.py explain"),
    ("test_native_cc.py", "native hs cc differential vs python3 hs.py cc"),
    ("test_native_ir.py", "native hs ir differential vs python3 hs.py ir"),
    ("test_run_auto_fallback.py", "hs run auto chain survives a broken gcc"),
    ("test_evals.py", "AI-coding eval reference suite stays green"),
    ("test_native_run.py", "one-command native source runner without Python/gcc"),
    ("test_hosted_seed.py", "verified seed + Python-free bootstrap"),
    ("test_native_kernel.py", "native kernel compiler complete ELF images"),
    ("test_native_kernel_ir.py", "native IR kernel compiler complete ELF images"),
    ("test_native_kernel_command.py", "Python-free native IR kernel command"),
    ("test_native_compiler.py", "native hs compiler image equality + full hosted fixed point"),
    ("test_compile_hs.py", "source-to-ELF compiler in hs vs Python backend"),
    ("test_be.py", "x64 backend written in hs vs irx64.py"),
    ("test_cc_holy.py", "small cc .holy bridge and self-repeat"),
    ("test_cc.py", "compiler written in hs (selfhost/cc.holy)"),
]


QUICK_SKIP = ("test_netguard.py", "test_agent_fetch_timeouts.py", "test_ahci.py", "test_nvme.py", "test_xhci.py", "test_usb_desktop.py", "test_usb_boot.py", "test_shell_boot.py", "test_shell_disk.py", "test_shell_edit.py", "test_shell_run.py", "test_shell_run_args.py", "test_shell_recycle.py", "test_shell_files.py", "test_shell_shift.py", "test_ps2_shift.py", "test_shell_mv.py", "test_shell_quote.py", "test_shell_cd.py", "test_shell_runpath.py", "test_shell_dirs.py", "test_shell_rm.py", "test_shell_lsbig.py", "test_shell_pager.py", "test_shell_backspace.py", "test_shell_redirect.py", "test_shell_cat.py", "test_uefi_desktop.py", "test_desktop_disk.py", "test_winscale.py", "test_winkey_any.py", "test_desktop_session.py", "test_mbmodules.py", "test_gui_session.py", "test_xkernel.py", "test_kernel_ir.py", "test_timer_irq.py", "test_keyboard_queue.py", "test_kfont.py", "test_kfont_ext.py", "test_mouse_packet.py", "test_mouse_syscalls.py", "test_winevents.py", "test_winlifecycle.py", "test_winkeys.py", "test_winpaint.py", "test_winpresent.py", "test_wintext.py", "test_ksurface.py", "test_pci.py", "test_kcomp.py")


def main(argv):
    quick = "--quick" in argv
    failed = []
    for script, label in SUITES:
        if quick and script in QUICK_SKIP:
            print(f"skip {script:18s} ({label}) -- quick mode")
            continue
        p = subprocess.run([sys.executable, os.path.join(HERE, script)],
                           capture_output=True, text=True)
        last = [ln for ln in p.stdout.strip().split("\n") if ln][-1:]
        summary = last[0] if last else f"exit {p.returncode}"
        mark = "ok  " if p.returncode == 0 else "FAIL"
        print(f"{mark} {script:18s} ({label}): {summary}")
        if p.returncode != 0:
            failed.append(script)
            # failure lines first: the tail of a long suite can hide them
            fl = [ln for ln in p.stdout.split("\n") if ln.startswith("FAIL")]
            if fl:
                print("\n".join(x[:1500] for x in fl[:30]))
            print(p.stdout[-4000:])
            print(p.stderr[-2000:])
    if failed:
        print(f"\n{len(failed)} suite(s) failed: {', '.join(failed)}")
        return 1
    print("\nall suites passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
