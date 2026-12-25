#!/usr/bin/env python3
"""run_all registration gate: the append_bytes x64 suite is registered exactly
once in run_all.SUITES and selected on both the quick and full runner paths."""
import os
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run_all

names = [script for script, _ in run_all.SUITES]
# discovery gate: a suite on disk is either registered or deliberately
# excluded, so a new test_*.py cannot sit in the tree without running, and an
# exclusion cannot outlive the file it names
import glob
_discovered = {os.path.basename(p) for p in glob.glob(os.path.join(HERE, "test_*.py"))}
_excluded = set(run_all.SUITE_EXCLUDE)
assert not (_discovered & _excluded & set(names)), "a suite cannot be both excluded and registered"
_unregistered = sorted(_discovered - set(names) - _excluded)
assert not _unregistered, f"test_*.py not registered and not excluded: {_unregistered}"
_stale_exclude = sorted(n for n in _excluded if not os.path.isfile(os.path.join(HERE, n)))
assert not _stale_exclude, f"SUITE_EXCLUDE names missing on disk: {_stale_exclude}"
_missing_extra = sorted(n for n in run_all.SUITE_EXTRA if n not in set(names))
assert not _missing_extra, f"SUITE_EXTRA names not registered: {_missing_extra}"
_unknown_skip = sorted(n for n in run_all.QUICK_SKIP if n not in set(names))
assert not _unknown_skip, f"QUICK_SKIP names not registered: {_unknown_skip}"
assert len(names) == len(set(names)), "SUITES has a duplicate"
assert all(label.strip() for _, label in run_all.SUITES), "every suite needs a label"
print(f"1/1 run_all discovery covers all {len(_discovered)} test_*.py files ({len(_excluded)} excluded), "
      f"{len(names)} suites registered, {len(run_all.QUICK_SKIP)} pinned to the full path")
assert names.count("test_append_bytes_x64.py") == 1, "append_bytes suite must be registered exactly once in SUITES"
quick_selected = [script for script in names if script not in run_all.QUICK_SKIP]
assert "test_append_bytes_x64.py" in quick_selected, "append_bytes suite must run on the --quick path"
assert "test_append_bytes_x64.py" in names, "append_bytes suite must run on the full path"
assert os.path.isfile(os.path.join(HERE, "test_append_bytes_x64.py")), "registered suite file must exist on disk"
print("1/1 run_all registers test_append_bytes_x64.py exactly once; selected on quick and full paths")

assert names.count("test_std_path.py") == 1
assert "test_std_path.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_std_path.py"))
print("1/1 run_all registers std.path exactly once on quick and full paths")

assert names.count("test_std_str.py") == 1
assert "test_std_str.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_std_str.py"))
print("1/1 run_all registers std.str helpers exactly once on quick and full paths")

assert names.count("test_std_fmt.py") == 1
assert "test_std_fmt.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_std_fmt.py"))
print("1/1 run_all registers std.fmt formatting exactly once on quick and full paths")

assert names.count("test_std_list.py") == 1
assert "test_std_list.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_std_list.py"))
print("1/1 run_all registers std.list helpers exactly once on quick and full paths")

assert names.count("test_agent_fetch.py") == 1
assert "test_agent_fetch.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_fetch.py"))
print("1/1 run_all registers agent fetch semantics exactly once on quick and full paths")

assert names.count("test_agent_fetch_timeouts.py") == 1
assert "test_agent_fetch_timeouts.py" in names
assert "test_agent_fetch_timeouts.py" not in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_fetch_timeouts.py"))
print("1/1 run_all registers agent fetch bounded transport exactly once on the full path (quick-skipped)")

assert names.count("test_json_str_routes.py") == 1
assert "test_json_str_routes.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_json_str_routes.py"))
assert names.count("test_utf8_decode.py") == 1
assert "test_utf8_decode.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_utf8_decode.py"))
assert names.count("test_floatovf_seed.py") == 1
assert "test_floatovf_seed.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_floatovf_seed.py"))
assert names.count("test_str_cmp_routes.py") == 1
assert "test_str_cmp_routes.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_str_cmp_routes.py"))
assert names.count("test_unbound_read_routes.py") == 1
assert "test_unbound_read_routes.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_unbound_read_routes.py"))
print("1/1 run_all registers json_str 7-route parity exactly once on quick and full paths")

assert names.count("test_shell_disk.py") == 1
assert "test_shell_disk.py" in names, "shell-disk suite must run on the full path"
assert "test_shell_disk.py" in run_all.QUICK_SKIP, "shell-disk boots QEMU; pinned to the full path like test_shell_boot"
assert os.path.isfile(os.path.join(HERE, "test_shell_disk.py"))
print("1/1 run_all registers shell-disk exactly once on the full path, quick-skipped with the other QEMU suites")

assert names.count("test_agent_lineage_fetch.py") == 1
assert "test_agent_lineage_fetch.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_lineage_fetch.py"))
print("1/1 run_all registers agent lineage-fetch exactly once on quick and full paths")

assert names.count("test_agent_corpus_benchmark.py") == 1
assert "test_agent_corpus_benchmark.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_corpus_benchmark.py"))
print("1/1 run_all registers the A19.1 benchmark gate exactly once on quick and full paths")

assert names.count("test_agent_corpus_preprocess.py") == 1
assert "test_agent_corpus_preprocess.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_corpus_preprocess.py"))
print("1/1 run_all registers the A19.1 preprocessing gate exactly once on quick and full paths")

assert names.count("test_agent_corpus_driver.py") == 1
assert "test_agent_corpus_driver.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_corpus_driver.py"))
print("1/1 run_all registers the A19.1 driver gate exactly once on quick and full paths")

assert names.count("test_shell_edit.py") == 1
assert "test_shell_edit.py" in names, "shell-edit suite must run on the full path"
assert "test_shell_edit.py" in run_all.QUICK_SKIP, "shell-edit boots QEMU; pinned to the full path like test_shell_boot"
assert os.path.isfile(os.path.join(HERE, "test_shell_edit.py"))
print("1/1 run_all registers shell-edit exactly once on the full path, quick-skipped with the other QEMU suites")
assert names.count("test_shell_run.py") == 1
assert "test_shell_run.py" in names, "shell-run suite must run on the full path"
assert "test_shell_run.py" in run_all.QUICK_SKIP, "shell-run boots QEMU; pinned to the full path like test_shell_boot"
assert os.path.isfile(os.path.join(HERE, "test_shell_run.py"))
print("1/1 run_all registers shell-run exactly once on the full path, quick-skipped with the other QEMU suites")
assert names.count("test_shell_run_args.py") == 1
assert "test_shell_run_args.py" in names, "shell-args suite must run on the full path"
assert "test_shell_run_args.py" in run_all.QUICK_SKIP, "shell-args boots QEMU; pinned to the full path like test_shell_boot"
assert os.path.isfile(os.path.join(HERE, "test_shell_run_args.py"))
print("1/1 run_all registers shell-args exactly once on the full path, quick-skipped with the other QEMU suites")

assert names.count("test_claims_review_adapter.py") == 1
assert "test_claims_review_adapter.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_claims_review_adapter.py"))
print("1/1 run_all registers claims review adapter exactly once on quick and full paths")

assert names.count("test_l0_report_card.py") == 1
assert "test_l0_report_card.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_l0_report_card.py"))
print("1/1 run_all registers L0 report card exactly once on quick and full paths")
assert names.count("test_shell_recycle.py") == 1
assert "test_shell_recycle.py" in names, "shell-recycle suite must run on the full path"
assert "test_shell_recycle.py" in run_all.QUICK_SKIP, "shell-recycle boots QEMU; pinned to the full path like test_shell_boot"
assert os.path.isfile(os.path.join(HERE, "test_shell_recycle.py"))
print("1/1 run_all registers shell-recycle exactly once on the full path, quick-skipped with the other QEMU suites")
assert names.count("test_trader.py") == 1
assert "test_trader.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_trader.py"))
print("1/1 run_all registers trader v1 self-tests exactly once on quick and full paths")

assert names.count("test_lexth.py") == 1
assert "test_lexth.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_lexth.py"))
print("1/1 run_all registers lexth lexicon boundary exactly once on quick and full paths")
assert names.count("test_agent_whsubject.py") == 1
assert "test_agent_whsubject.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_whsubject.py"))
print("1/1 run_all registers wh-subject regression exactly once on quick and full paths")
assert names.count("test_shell_files.py") == 1
assert "test_shell_files.py" in names, "shell-files suite must run on the full path"
assert "test_shell_files.py" in run_all.QUICK_SKIP, "shell-files boots QEMU; pinned to the full path like test_shell_boot"
assert os.path.isfile(os.path.join(HERE, "test_shell_files.py"))
assert names.count("test_shell_cat.py") == 1
assert "test_shell_cat.py" in names, "shell-cat suite must run on the full path"
assert "test_shell_cat.py" in run_all.QUICK_SKIP, "shell-cat boots QEMU; pinned to the full path like test_shell_files"
assert os.path.isfile(os.path.join(HERE, "test_shell_cat.py"))
assert names.count("test_shell_slices.py") == 1
assert "test_shell_slices.py" in names, "shell-slices suite must run on the full path"
assert "test_shell_slices.py" in run_all.QUICK_SKIP, "shell-slices boots QEMU; pinned to the full path like test_shell_cat"
assert os.path.isfile(os.path.join(HERE, "test_shell_slices.py"))
assert names.count("test_shell_script.py") == 1
assert "test_shell_script.py" in names, "shell-script suite must run on the full path"
assert "test_shell_script.py" in run_all.QUICK_SKIP, "shell-script boots QEMU; pinned to the full path like test_shell_cat"
assert os.path.isfile(os.path.join(HERE, "test_shell_script.py"))
assert names.count("test_shell_redirect_files.py") == 1
assert "test_shell_redirect_files.py" in names, "redirect-files suite must run on the full path"
assert "test_shell_redirect_files.py" in run_all.QUICK_SKIP, "redirect-files boots QEMU; pinned to the full path like test_shell_cat"
assert os.path.isfile(os.path.join(HERE, "test_shell_redirect_files.py"))
assert names.count("test_shell_vars.py") == 1
assert "test_shell_vars.py" in names, "shell-vars suite must run on the full path"
assert "test_shell_vars.py" in run_all.QUICK_SKIP, "shell-vars boots QEMU; pinned to the full path like test_shell_cat"
assert os.path.isfile(os.path.join(HERE, "test_shell_vars.py"))
assert names.count("test_shell_status.py") == 1
assert "test_shell_status.py" in names, "shell-status suite must run on the full path"
assert "test_shell_status.py" in run_all.QUICK_SKIP, "shell-status boots QEMU; pinned to the full path like test_shell_cat"
assert os.path.isfile(os.path.join(HERE, "test_shell_status.py"))
assert names.count("test_shell_mv.py") == 1
assert "test_shell_mv.py" in names, "shell-mv suite must run on the full path"
assert "test_shell_mv.py" in run_all.QUICK_SKIP, "shell-mv boots QEMU; pinned to the full path like test_shell_files"
assert os.path.isfile(os.path.join(HERE, "test_shell_mv.py"))
print("1/1 run_all registers shell-files exactly once on the full path, quick-skipped with the other QEMU suites")
assert names.count("test_shell_shift.py") == 1
assert "test_shell_shift.py" in names and "test_shell_shift.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_shift.py"))
assert names.count("test_ps2_shift.py") == 1
assert "test_ps2_shift.py" in names and "test_ps2_shift.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_ps2_shift.py"))
print("1/1 run_all registers shell-shift exactly once on the full path, quick-skipped")
assert names.count("test_shell_redirect.py") == 1
assert "test_shell_redirect.py" in names and "test_shell_redirect.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_redirect.py"))
print("1/1 run_all registers shell-redirect exactly once on the full path, quick-skipped")
assert names.count("test_shell_quote.py") == 1
assert "test_shell_quote.py" in names and "test_shell_quote.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_quote.py"))
print("1/1 run_all registers shell-quote exactly once on the full path, quick-skipped")
assert names.count("test_shell_cd.py") == 1
assert "test_shell_cd.py" in names and "test_shell_cd.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_cd.py"))
print("1/1 run_all registers shell-cd exactly once on the full path, quick-skipped")
assert names.count("test_shell_runpath.py") == 1
assert "test_shell_runpath.py" in names and "test_shell_runpath.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_runpath.py"))
print("1/1 run_all registers shell-runpath exactly once on the full path, quick-skipped")
assert names.count("test_shell_dirs.py") == 1
assert "test_shell_dirs.py" in names and "test_shell_dirs.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_dirs.py"))
print("1/1 run_all registers shell-dirs exactly once on the full path, quick-skipped")
assert names.count("test_shell_rm.py") == 1
assert "test_shell_rm.py" in names and "test_shell_rm.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_rm.py"))
print("1/1 run_all registers shell-rm exactly once on the full path, quick-skipped")
assert names.count("test_shell_lsbig.py") == 1
assert "test_shell_lsbig.py" in names and "test_shell_lsbig.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_lsbig.py"))
print("1/1 run_all registers shell-lsbig exactly once on the full path, quick-skipped")
assert names.count("test_shell_pager.py") == 1
assert "test_shell_pager.py" in names and "test_shell_pager.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_pager.py"))
print("1/1 run_all registers shell-pager exactly once on the full path, quick-skipped")
assert names.count("test_shell_lssize.py") == 1
assert "test_shell_lssize.py" in names and "test_shell_lssize.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_lssize.py"))
print("1/1 run_all registers shell-lssize exactly once on the full path, quick-skipped")
assert names.count("test_shell_df.py") == 1
assert "test_shell_df.py" in names and "test_shell_df.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_df.py"))
print("1/1 run_all registers shell-df exactly once on the full path, quick-skipped")
assert names.count("test_shell_cwd.py") == 1
assert "test_shell_cwd.py" in names and "test_shell_cwd.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_cwd.py"))
print("1/1 run_all registers shell-cwd exactly once on the full path, quick-skipped")
assert names.count("test_shell_sync.py") == 1
assert "test_shell_sync.py" in names and "test_shell_sync.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_sync.py"))
print("1/1 run_all registers shell-sync exactly once on the full path, quick-skipped")
assert names.count("test_shell_messages.py") == 1
assert "test_shell_messages.py" in names and "test_shell_messages.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_messages.py"))
print("1/1 run_all registers shell-messages exactly once on the full path, quick-skipped")
assert names.count("test_shell_backspace.py") == 1
assert "test_shell_backspace.py" in names and "test_shell_backspace.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_shell_backspace.py"))
print("1/1 run_all registers shell-backspace exactly once on the full path, quick-skipped")
assert names.count("test_agent_negation_polarity.py") == 1
assert "test_agent_negation_polarity.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_negation_polarity.py"))
print("1/1 run_all registers negation polarity guard exactly once on quick and full paths")
assert names.count("test_agent_relenum.py") == 1
assert "test_agent_relenum.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_relenum.py"))
print("1/1 run_all registers RE forward relation enumeration exactly once on quick and full paths")
assert names.count("test_kfont_ext.py") == 1 and "test_kfont_ext.py" in run_all.QUICK_SKIP
assert os.path.isfile(os.path.join(HERE, "test_kfont_ext.py"))
print("1/1 run_all registers kernel font ext exactly once on the full path, quick-skipped")
assert names.count("test_serialwait.py") == 1
assert "test_serialwait.py" in names and "test_serialwait.py" not in run_all.QUICK_SKIP, "serialwait unit test has no QEMU and runs on the quick path"
assert os.path.isfile(os.path.join(HERE, "test_serialwait.py"))
assert names.count("test_agent_pron2.py") == 1
assert "test_agent_pron2.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_pron2.py"))
print("1/1 run_all registers PRON2 experimental suite exactly once on quick and full paths")

assert names.count("test_agent_kindlist.py") == 1
assert "test_agent_kindlist.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_kindlist.py"))
print("1/1 run_all registers KL reverse is-a listing exactly once on quick and full paths")
assert names.count("test_agent_relrev.py") == 1
assert "test_agent_relrev.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_relrev.py"))
print("1/1 run_all registers RV reverse relation enumeration exactly once on quick and full paths")
assert names.count("test_agent_relin.py") == 1
assert "test_agent_relin.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_relin.py"))
print("1/1 run_all registers RI reverse is-in listing exactly once on quick and full paths")
assert names.count("test_agent_thaiq.py") == 1
assert "test_agent_thaiq.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_thaiq.py"))
print("1/1 run_all registers TH Thai question-ack suite exactly once on quick and full paths")
assert names.count("test_agent_readacc.py") == 1
assert "test_agent_readacc.py" in quick_selected
assert os.path.isfile(os.path.join(HERE, "test_agent_readacc.py"))
print("1/1 run_all registers ACC reading-acceptance suite exactly once on quick and full paths")

# The pinned hosted seed is a Linux x86-64 ELF. On an arm64 host it cannot run,
# and a suite that drives it would fail for a reason that is not a defect in the
# suite. run_all detects that from the ELF header and reclassifies only the
# failures that name the seed, so a real arm64 regression stays visible.
import platform
import struct
import tempfile

_real_seed = run_all.SEED
assert run_all.seed_blocker() == "" or "seed" in run_all.seed_blocker(), run_all.seed_blocker()
_host = platform.machine().lower()
if _host in ("x86_64", "amd64"):
    assert run_all.seed_blocker() == "", ("x86-64 host must not block on the seed", run_all.seed_blocker())

with tempfile.TemporaryDirectory() as _t:
    import os as _os
    _fake = _os.path.join(_t, "hs-hosted-x86_64")
    with open(_fake, "wb") as _f:
        # e_machine lives at offset 18: 4 magic + 3 ident + 9 ident tail + 2 version
        _f.write(b"\x7fELF" + b"\x02\x01\x01" + b"\x00" * 9 + b"\x00\x00" + struct.pack("<H", 183))
    run_all.SEED = _fake
    if _host in ("x86_64", "amd64"):
        assert run_all.seed_blocker() != "", "an aarch64 ELF must block on an x86-64 host"
        assert "x86-64" in run_all.seed_blocker(), run_all.seed_blocker()
    with open(_fake, "wb") as _f:
        _f.write(b"not an elf")
    assert run_all.seed_blocker() != "", "a non-ELF seed must block"
    _os.unlink(_fake)
    assert run_all.seed_blocker() != "", "a missing seed must block"
run_all.SEED = _real_seed

# sharding gate: the full job runs the whole gate as two interleaved shards
# because one job outgrew the 6-hour limit a hosted runner enforces (run
# 49639151013 was cancelled at 6h00m with two suites left). A sharded gate is
# only as strong as the partition, so the partition is asserted here rather
# than trusted: every suite in exactly one shard, none missing, none doubled.
_two = [run_all.shard_suites(names, k, 2) for k in (1, 2)]
assert all(_two), "a shard of the full gate cannot be empty"
assert len(_two[0]) + len(_two[1]) == len(names), (len(_two[0]), len(_two[1]), len(names))
assert sorted(_two[0] + _two[1]) == sorted(names), "the two shards must cover every suite"
assert len(set(_two[0] + _two[1])) == len(names), "a suite cannot be in both shards"
assert not (set(_two[0]) & set(_two[1])), "the shards must not overlap"
_three = [run_all.shard_suites(names, k, 3) for k in (1, 2, 3)]
assert sorted(sum(_three, [])) == sorted(names), "shards must partition for any N"
assert run_all.shard_suites(names, 1, 1) == names, "one shard is the whole gate"
for _bad in ("0/2", "3/2", "1/0", "x/2", "2", ""):
    try:
        run_all.parse_shard(["--shard", _bad])
    except SystemExit as _e:
        assert _e.code not in (0, None), f"--shard {_bad!r} must exit non-zero"
    else:
        raise AssertionError(f"--shard {_bad!r} must be refused")
assert run_all.parse_shard([]) is None
assert run_all.parse_shard(["--shard", "2/2"]) == (2, 2)

assert run_all.target_cannot_run(
    "OSError: [Errno 8] Exec format error: '/w/holyshit/bootstrap/hs-hosted-x86_64'")
assert run_all.target_cannot_run("OSError: [Errno 8] Exec format error: '/tmp/tmpabc/hsxbin'")
assert run_all.target_cannot_run("FAIL bundle build Native install requires Linux x86-64; use the development tools on other hosts.")
assert not run_all.target_cannot_run("AssertionError: 3 != 4")
assert not run_all.target_cannot_run("bootstrap/hs-hosted-x86_64 exited 1")
print("1/1 run_all seed guard: an unexecutable hosted seed is named, counted, and never a silent pass")
print(f"1/1 run_all shard gate: {len(_two[0])}+{len(_two[1])} of {len(names)} suites, "
      f"every suite in exactly one shard, bad --shard values refused")

# the arm64 lane's explicit skip list. Every name must be a registered suite and
# every entry must carry the reason it is skipped, or the lane goes red for a
# reason nobody can read - which is what put it behind continue-on-error.
_unknown_host = sorted(n for n in run_all.HOST_X86_ONLY if n not in set(names))
assert not _unknown_host, f"HOST_X86_ONLY names not registered: {_unknown_host}"
assert all(str(r).strip() for r in run_all.HOST_X86_ONLY.values()), "every HOST_X86_ONLY entry needs a reason"
_real_machine = run_all.platform.machine
try:
    run_all.platform.machine = lambda: "aarch64"
    assert run_all.host_is_x86_64() is False, "aarch64 is not an x86-64 host"
    run_all.platform.machine = lambda: "x86_64"
    assert run_all.host_is_x86_64() is True, "x86_64 is an x86-64 host"
finally:
    run_all.platform.machine = _real_machine
print(f"1/1 run_all skips {len(run_all.HOST_X86_ONLY)} x86-64-only suite(s) off x86-64, "
      f"by name and reason, and host_is_x86_64() follows the machine")

# and the skip really fires: a run whose only suite is one of those, on a host
# that is not x86-64, prints the reason and exits 0 instead of running it. A
# list that is checked but never exercised is the same trap as a test that
# cannot fail.
_saved_suites, _saved_machine = run_all.SUITES, run_all.platform.machine
try:
    run_all.SUITES = [(n, l) for n, l in _saved_suites if n in run_all.HOST_X86_ONLY]
    assert run_all.SUITES, "no HOST_X86_ONLY suite is registered"
    run_all.platform.machine = lambda: "aarch64"
    _rc = run_all.main(["--quick"])
    assert _rc == 0, "an x86-64-only suite must be skipped, not failed, off x86-64"
finally:
    run_all.SUITES, run_all.platform.machine = _saved_suites, _saved_machine
print("1/1 run_all skips that suite on a non-x86-64 host and still exits 0")
