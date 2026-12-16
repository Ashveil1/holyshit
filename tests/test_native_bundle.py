#!/usr/bin/env python3
"""Moved native bundle operates with no checkout reference or Python/gcc PATH."""
from pathlib import Path
import json,os,shutil,subprocess,sys,tempfile,time
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
import fmt,interp as reference_interp
passed=failed=0
def check(ok,label):
    global passed,failed
    passed+=int(ok);failed+=int(not ok)
    print(('ok  ' if ok else 'FAIL'),label,flush=True)
with tempfile.TemporaryDirectory(prefix='hs bundle space ') as temp:
    d=Path(temp);bindir=d/'utilities';bindir.mkdir()
    for name in ['uname','dirname','sha256sum','mktemp','rm','mkdir','cp','chmod','mv','cmp','find']:
        (bindir/name).symlink_to(shutil.which(name))
    env=dict(os.environ,PATH=str(bindir));env.pop('HSPATH',None);env.pop('HSROOT',None)
    r=subprocess.run(['/bin/sh',str(ROOT/'scripts/install-native.sh')],env=env,capture_output=True,text=True,timeout=10)
    check(r.returncode==2 and 'usage:' in r.stderr,'installer requires explicit destination')
    r=subprocess.run(['/bin/sh',str(ROOT/'scripts/install-native.sh'),str(d/'absent'/'install')],env=env,capture_output=True,text=True,timeout=10)
    check(r.returncode!=0 and not (d/'absent').exists(),'missing parent does not create or change directories')
    if '--skip-failure-builds' not in sys.argv:
        # A second-driver build failure must not publish a partial installation.
        broken=d/'broken checkout'
        broken.mkdir()
        for name in ('scripts','bootstrap','selfhost','runtime','std','docs'):
            shutil.copytree(ROOT/name,broken/name)
        shutil.copyfile(ROOT/'VERSION',broken/'VERSION')
        (broken/'selfhost/be/irinterp_run.holy').write_text('def broken(:\n')
        failed_install=d/'failed install'
        r=subprocess.run(['/bin/sh',str(broken/'scripts/install-native.sh'),str(failed_install)],env=env,capture_output=True,text=True,timeout=240)
        check(r.returncode!=0 and not failed_install.exists() and not list(d.glob('.holyshit-bundle.*')),'interpreter build failure cleans staging without publishing')
        # The third build must also fail without publishing the first two drivers.
        shutil.copyfile(ROOT/'selfhost/be/irinterp_run.holy',broken/'selfhost/be/irinterp_run.holy')
        (broken/'selfhost/fmt.holy').write_text('def broken(:\n')
        failed_fmt_install=d/'failed formatter install'
        r=subprocess.run(['/bin/sh',str(broken/'scripts/install-native.sh'),str(failed_fmt_install)],env=env,capture_output=True,text=True,timeout=240)
        check(r.returncode!=0 and not failed_fmt_install.exists() and not list(d.glob('.holyshit-bundle.*')),'formatter build failure cleans staging without publishing')
        # The fourth build must also fail without publishing the first three drivers.
        shutil.copyfile(ROOT/'selfhost/fmt.holy',broken/'selfhost/fmt.holy')
        (broken/'selfhost/check_run.holy').write_text('def broken(:\n')
        failed_check_install=d/'failed checker install'
        r=subprocess.run(['/bin/sh',str(broken/'scripts/install-native.sh'),str(failed_check_install)],env=env,capture_output=True,text=True,timeout=240)
        check(r.returncode!=0 and not failed_check_install.exists() and not list(d.glob('.holyshit-bundle.*')),'checker build failure cleans staging without publishing')
        # The fifth build must also fail without publishing the first four drivers.
        shutil.copyfile(ROOT/'selfhost/check_run.holy',broken/'selfhost/check_run.holy')
        (broken/'selfhost/test_run.holy').write_text('def broken(:\n')
        failed_test_install=d/'failed tester install'
        r=subprocess.run(['/bin/sh',str(broken/'scripts/install-native.sh'),str(failed_test_install)],env=env,capture_output=True,text=True,timeout=240)
        check(r.returncode!=0 and not failed_test_install.exists() and not list(d.glob('.holyshit-bundle.*')),'tester build failure cleans staging without publishing')
        # The sixth build must also fail without publishing the first five drivers.
        shutil.copyfile(ROOT/'selfhost/test_run.holy',broken/'selfhost/test_run.holy')
        (broken/'selfhost/explain_run.holy').write_text('def broken(:\n')
        failed_explain_install=d/'failed explainer install'
        r=subprocess.run(['/bin/sh',str(broken/'scripts/install-native.sh'),str(failed_explain_install)],env=env,capture_output=True,text=True,timeout=240)
        check(r.returncode!=0 and not failed_explain_install.exists() and not list(d.glob('.holyshit-bundle.*')),'explainer build failure cleans staging without publishing')
        # The seventh build must also fail without publishing the first six drivers.
        shutil.copyfile(ROOT/'selfhost/explain_run.holy',broken/'selfhost/explain_run.holy')
        (broken/'selfhost/cc.holy').write_text('def broken(:\n')
        failed_cc_install=d/'failed compiler install'
        r=subprocess.run(['/bin/sh',str(broken/'scripts/install-native.sh'),str(failed_cc_install)],env=env,capture_output=True,text=True,timeout=240)
        check(r.returncode!=0 and not failed_cc_install.exists() and not list(d.glob('.holyshit-bundle.*')),'compiler build failure cleans staging without publishing')
        # The eighth build must also fail without publishing the first seven drivers.
        shutil.copyfile(ROOT/'selfhost/cc.holy',broken/'selfhost/cc.holy')
        (broken/'selfhost/ir_run.holy').write_text('def broken(:\n')
        failed_ir_install=d/'failed IR dumper install'
        r=subprocess.run(['/bin/sh',str(broken/'scripts/install-native.sh'),str(failed_ir_install)],env=env,capture_output=True,text=True,timeout=240)
        check(r.returncode!=0 and not failed_ir_install.exists() and not list(d.glob('.holyshit-bundle.*')),'IR dumper build failure cleans staging without publishing')
        # The ninth build must also fail without publishing the first eight drivers.
        shutil.copyfile(ROOT/'selfhost/ir_run.holy',broken/'selfhost/ir_run.holy')
        (broken/'selfhost/lsp.holy').write_text('def broken(:\n')
        failed_lsp_install=d/'failed language server install'
        r=subprocess.run(['/bin/sh',str(broken/'scripts/install-native.sh'),str(failed_lsp_install)],env=env,capture_output=True,text=True,timeout=240)
        check(r.returncode!=0 and not failed_lsp_install.exists() and not list(d.glob('.holyshit-bundle.*')),'language server build failure cleans staging without publishing')
        # The tenth build must not publish the first nine drivers on failure.
        shutil.copyfile(ROOT/'selfhost/lsp.holy',broken/'selfhost/lsp.holy')
        (broken/'selfhost/repl.holy').write_text('def broken(:\n')
        failed_repl_install=d/'failed repl install'
        r=subprocess.run(['/bin/sh',str(broken/'scripts/install-native.sh'),str(failed_repl_install)],env=env,capture_output=True,text=True,timeout=240)
        check(r.returncode!=0 and not failed_repl_install.exists() and not list(d.glob('.holyshit-bundle.*')),'repl build failure cleans staging without publishing')
    original=d/'original';moved=d/'moved bundle'
    started=time.monotonic()
    r=subprocess.run(['/bin/sh',str(ROOT/'scripts/install-native.sh'),str(original)],env=env,capture_output=True,text=True,timeout=240)
    print('METRIC candidate_install_wall_seconds',round(time.monotonic()-started,3),flush=True)
    check(r.returncode==0,'build '+r.stderr[-150:])
    if r.returncode:sys.exit(1)
    original.rename(moved)
    launcher=moved/'bin/hs';compiler=moved/'bootstrap/hs-hosted-x86_64'
    r=subprocess.run(['/bin/sh',str(launcher),'unknown-development-command','input.holy'],env=env,capture_output=True,text=True,timeout=10)
    check(r.returncode==2 and 'unknown command' in r.stderr,'unsupported development command is explicit, no fallback')
    source=d/'main file.holy';module=d/'support.holy';module.write_text('value = 19\n')
    source.write_text('import support\nprint support.value\nprint json_str([1, "ok"])\nprint argv()\nextern:\n  I64 printf(Str format, ..., I64 n)\nprintf("value=%lld\\n", 27)\n')
    expected='19\n[1, "ok"]\n[hello world, $5]\nvalue=27\n'
    # Keep PATH isolated and all sources outside both bundle and checkout.
    r=subprocess.run(['/bin/sh',str(launcher),'run',source.name,'hello world','$5'],cwd=d,env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout==expected,'relocated eager JSON/import/argv/variadic '+repr((r.returncode,r.stdout,r.stderr[-150:])))
    exe=d/'program'
    r=subprocess.run(['/bin/sh',str(launcher),'build',source.name,str(exe)],cwd=d,env=env,capture_output=True,text=True,timeout=60)
    if r.returncode==0:r=subprocess.run([str(exe),'hello world','$5'],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout==expected,'relocated AOT '+repr((r.returncode,r.stdout,r.stderr[-150:])))
    # Dotted std imports must work outside the checkout, with no caller HSPATH.
    path_source=d/'stdlib path.holy'
    path_source.write_text('import std.path\nimport std.str\nprint std.path.normpath("//a/../b")\nprint std.path.join("a", "b")\nprint std.str.trim(" hi ")\n')
    for command in ('run','interpret'):
        r=subprocess.run(['/bin/sh',str(launcher),command,path_source.name],cwd=d,env=env,capture_output=True,text=True,timeout=30)
        check(r.returncode==0 and not r.stderr and r.stdout=='//b\na/b\nhi\n','relocated dotted std import '+command+repr((r.returncode,r.stdout,r.stderr[-150:])))
    path_exe=d/'stdlib program'
    r=subprocess.run(['/bin/sh',str(launcher),'build',path_source.name,str(path_exe)],cwd=d,env=env,capture_output=True,text=True,timeout=60)
    if r.returncode==0:r=subprocess.run([str(path_exe)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and not r.stderr and r.stdout=='//b\na/b\nhi\n','relocated dotted std import build'+repr((r.returncode,r.stdout,r.stderr[-150:])))
    r=subprocess.run(['/bin/sh',str(launcher),'repl'],input='if true:\n  import std.path\n  print std.path.normpath("a/../b")\n\n',cwd=d,env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and not r.stderr and r.stdout=='b\n','relocated dotted std import repl'+repr((r.returncode,r.stdout,r.stderr[-150:])))
    local=dict(env,HSROOT=str(moved),HSPATH=str(moved/'selfhost')+':'+str(moved/'selfhost/be'))
    stage=d/'stage2'
    if '--skip-selfcompile' not in sys.argv:
        r=subprocess.run([str(compiler),str(moved/'selfhost/be/compile.holy'),str(stage)],env=local,capture_output=True,text=True,timeout=180)
        check(r.returncode==0 and stage.read_bytes()==compiler.read_bytes(),'relocated compiler self-compilation')
    # Explicit interpreter: moved bundle, no Python/gcc, no launch-time build.
    interp=moved/'bin/hs-interp'
    print('METRIC installed_interpreter_bytes',interp.stat().st_size,flush=True)
    interp_before=interp.read_bytes()
    interp_mtime=interp.stat().st_mtime_ns
    env['HS_BUNDLE_INTERP']='installed'
    r=subprocess.run(['/bin/sh',str(launcher),'interpret'],env=env,capture_output=True,text=True,timeout=10)
    check(r.returncode==2 and 'usage:' in r.stderr,'interpret requires source')
    source.write_text('import support\nprint support.value\nprint argv()\nprint env("HS_BUNDLE_INTERP")\ntry:\n  raise "caught"\nexcept:\n  print json_str([1, "ok"])\n')
    r=subprocess.run(['/bin/sh',str(launcher),'interpret',source.name,'hello world','$5'],cwd=d,env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and not r.stderr and r.stdout=='19\n[hello world, $5]\ninstalled\n[1, "ok"]\n','relocated explicit interpreter args/import/env/JSON/try '+repr((r.returncode,r.stdout,r.stderr[-150:])))
    check(interp.stat().st_mtime_ns==interp_mtime and interp.read_bytes()==interp_before,'interpret does not rebuild installed driver')
    source.write_text('print "before"\nprint 1 / 0\n')
    r=subprocess.run(['/bin/sh',str(launcher),'interpret',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==70 and r.stdout=='before\n' and 'division by zero' in r.stderr,'interpret runtime failure preserves output and status')
    r=subprocess.run(['/bin/sh',str(launcher),'interpret',str(d/'absent.holy')],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'error:' in r.stderr,'interpret missing source failure')
    source.write_text('def broken(:\n')
    r=subprocess.run(['/bin/sh',str(launcher),'interpret',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==70 and not r.stdout and 'error:' in r.stderr,'interpret parse failure')
    source.write_text('print "TARGET RAN"\nunsafe:\n  Ptr p = alloc(8)\n  store8(p, 7)\n  print load8(p)\n')
    r=subprocess.run(['/bin/sh',str(launcher),'interpret',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='TARGET RAN\n7\n' and not r.stderr,'interpret unsafe executes memory operations')
    source.write_text('print "TARGET RAN"\nextern:\n  I64 puts(Str s)\nputs("must not run")\n')
    r=subprocess.run(['/bin/sh',str(launcher),'interpret',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==3 and not r.stdout and 'irinterp: unsupported' in r.stderr,'interpret ffi refused before effects')
    module.write_text('print "MODULE RAN"\nunsafe:\n  Ptr p = alloc(8)\n  store8(p, 9)\n  print load8(p)\n')
    source.write_text('print "TARGET RAN"\nimport support\n')
    r=subprocess.run(['/bin/sh',str(launcher),'interpret',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='TARGET RAN\nMODULE RAN\n9\n' and not r.stderr,'interpret unsafe import graph executes in order')
    module.write_text('value = 19\n')
    interp.write_bytes(interp_before+b'changed')
    source.write_text('print "TARGET RAN"\n')
    r=subprocess.run(['/bin/sh',str(launcher),'interpret',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode!=0 and not r.stdout,'corrupt interpreter refused before target execution')
    # Corrupting this optional execution route must not change run/build.
    source.write_text('print 23\n')
    r=subprocess.run(['/bin/sh',str(launcher),'run',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='23\n','run independent of interpreter checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'build',str(source),str(exe)],env=env,capture_output=True,text=True,timeout=60)
    if r.returncode==0:r=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='23\n','build independent of interpreter checksum')
    interp.write_bytes(interp_before)
    sums=moved/'INTERP_SHA256SUMS'
    saved_sums=sums.read_bytes()
    sums.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'interpret',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing interpreter manifest reports incomplete bundle')
    sums.write_bytes(saved_sums)
    interp.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'interpret',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing interpreter binary reports incomplete bundle')
    interp.write_bytes(interp_before)
    interp.chmod(0o755)
    r=subprocess.run(['/bin/sh',str(launcher),'interpret',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='23\n','restored interpreter works')
    # Installed formatter is stdout-only and always uses existing comment mode.
    formatter=moved/'bin/hs-fmt'
    formatter_bytes=formatter.read_bytes();formatter_mtime=formatter.stat().st_mtime_ns
    print('METRIC installed_formatter_bytes',len(formatter_bytes),flush=True)
    cases=[('format file.txt','# ไทย header\nx=1 # tail\nprint x\n'),
           ('-dash-name','# comment only\n'),('empty',''),
           ('quirks','class A: # cls\n  # method\n  def f(self): # meth\n    return 1 # ret\nprint 0\n')]
    for name,text in cases:
        path=d/name;path.write_bytes(text.encode())
        reference_interp.reset_parse_state()
        expected_fmt=fmt.fmt_program_c(reference_interp.parse_program(text,raw=True),text)
        r=subprocess.run(['/bin/sh',str(launcher),'fmt',path.name],cwd=d,env=env,capture_output=True,text=True,timeout=30)
        check(r.returncode==0 and not r.stderr and r.stdout==expected_fmt,'relocated fmt exact comments '+name)
        check(path.read_bytes()==text.encode(),'fmt source unchanged '+name)
    check(formatter.read_bytes()==formatter_bytes and formatter.stat().st_mtime_ns==formatter_mtime,'fmt does not rebuild installed driver')
    r=subprocess.run(['/bin/sh',str(launcher),'fmt'],env=env,capture_output=True,text=True,timeout=10)
    check(r.returncode==2 and not r.stdout and 'usage:' in r.stderr,'fmt requires source')
    for extra in ['-w','--check','--comments','second.holy']:
        r=subprocess.run(['/bin/sh',str(launcher),'fmt',str(path),extra],env=env,capture_output=True,text=True,timeout=10)
        check(r.returncode==2 and not r.stdout and 'usage: hs fmt SOURCE' in r.stderr,'fmt refuses extra '+extra)
    # Compare failures to the unchanged bundled source formatter, not Python CLI.
    for label,path in [('parse',d/'bad format.holy'),('missing',d/'missing format.holy')]:
        if label=='parse':path.write_text('def broken(:\n')
        direct=subprocess.run([str(formatter),str(path),'--comments'],env=env,capture_output=True,text=True,timeout=30)
        r=subprocess.run(['/bin/sh',str(launcher),'fmt',str(path)],env=env,capture_output=True,text=True,timeout=30)
        check(r.returncode==70 and (r.returncode,r.stdout,r.stderr)==(direct.returncode,direct.stdout,direct.stderr),'fmt '+label+' failure preserves driver streams/status')
    source.write_text('print "TARGET MUST NOT RUN" # comment\n')
    formatter.write_bytes(formatter_bytes+b'changed')
    r=subprocess.run(['/bin/sh',str(launcher),'fmt',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'formatter checksum failed' in r.stderr,'corrupt formatter refused before output')
    source.write_text('print 31\n')
    for command in ['run','interpret']:
        r=subprocess.run(['/bin/sh',str(launcher),command,str(source)],env=env,capture_output=True,text=True,timeout=30)
        check(r.returncode==0 and r.stdout=='31\n',command+' independent of formatter checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'build',str(source),str(exe)],env=env,capture_output=True,text=True,timeout=60)
    if r.returncode==0:r=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='31\n','build independent of formatter checksum')
    formatter.write_bytes(formatter_bytes)
    sums=moved/'FMT_SHA256SUMS';saved_fmt_sums=sums.read_bytes();sums.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'fmt',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing formatter manifest reports incomplete bundle')
    sums.write_bytes(saved_fmt_sums);formatter.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'fmt',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing formatter binary reports incomplete bundle')
    formatter.write_bytes(formatter_bytes);formatter.chmod(0o755)
    source.write_text('print "TARGET MUST NOT RUN" # comment\n')
    r=subprocess.run(['/bin/sh',str(launcher),'fmt',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and not r.stderr and r.stdout=='print "TARGET MUST NOT RUN"  # comment\n','restored formatter formats without running target')
    # Installed checker scans the source and reachable imports without running them.
    checker=moved/'bin/hs-check'
    checker_bytes=checker.read_bytes();checker_mtime=checker.stat().st_mtime_ns
    print('METRIC installed_checker_bytes',len(checker_bytes),flush=True)
    source.write_text('import support\nprint support.value\nprint missing_name\n')
    r=subprocess.run(['/bin/sh',str(launcher),'check',source.name],cwd=d,env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and not r.stderr and r.stdout=='ok: '+source.name+'\n','relocated check accepts valid source, echoing the path as given like the Python CLI '+repr((r.returncode,r.stdout,r.stderr[-150:])))
    check(checker.read_bytes()==checker_bytes and checker.stat().st_mtime_ns==checker_mtime,'check does not rebuild installed driver')
    r=subprocess.run(['/bin/sh',str(launcher),'check',source.name,'ignored-extra.holy'],cwd=d,env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='ok: '+source.name+'\n','check ignores extra positional arguments like the Python CLI')
    source.write_text('import absent_zz\n')
    r=subprocess.run(['/bin/sh',str(launcher),'check',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and r.stderr=="error: cannot find module 'absent_zz' at line 1\n",'check error text matches Python CLI '+repr((r.returncode,r.stdout,r.stderr[-150:])))
    r=subprocess.run(['/bin/sh',str(launcher),'--json','check',str(source)],env=env,capture_output=True,text=True,timeout=30)
    cat_row=[ln for ln in (ROOT/'docs/errors.md').read_text(encoding='utf-8').split('\n') if ln.startswith('| `E012` |')][0]
    cat_hint=cat_row.split(' | ')[3][:-2]
    check(r.returncode==1 and not r.stdout and json.loads(r.stderr)=={'file':str(source),'line':1,'message':"cannot find module 'absent_zz'",'code':'E012','hint':cat_hint},'check --json matches Python CLI shape incl. catalog code/hint '+repr((r.returncode,r.stdout,r.stderr[-150:])))
    r=subprocess.run(['/bin/sh',str(launcher),'check','--json',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and json.loads(r.stderr)['line']==1,'check accepts --json after the command')
    r=subprocess.run(['/bin/sh',str(launcher),'check'],env=env,capture_output=True,text=True,timeout=10)
    check(r.returncode==2 and not r.stdout and 'usage:' in r.stderr,'check requires source')
    source.write_text('print "TARGET MUST NOT RUN"\nwrite_text("EFFECT_MARK","x")\nsystem("touch EFFECT_MARK2")\n')
    r=subprocess.run(['/bin/sh',str(launcher),'check',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='ok: '+str(source)+'\n' and not (d/'EFFECT_MARK').exists() and not (d/'EFFECT_MARK2').exists(),'check scans without target effects '+repr((r.returncode,r.stdout,r.stderr[-150:])))
    checker.write_bytes(checker_bytes+b'changed')
    r=subprocess.run(['/bin/sh',str(launcher),'check',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'checker checksum failed' in r.stderr,'corrupt checker refused before scanning')
    # Corrupting this optional analysis route must not change run/interpret/fmt/build.
    source.write_text('print 41\n')
    for command in ['run','interpret']:
        r=subprocess.run(['/bin/sh',str(launcher),command,str(source)],env=env,capture_output=True,text=True,timeout=30)
        check(r.returncode==0 and r.stdout=='41\n',command+' independent of checker checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'fmt',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='print 41\n','fmt independent of checker checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'build',str(source),str(exe)],env=env,capture_output=True,text=True,timeout=60)
    if r.returncode==0:r=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='41\n','build independent of checker checksum')
    checker.write_bytes(checker_bytes)
    sums=moved/'CHECK_SHA256SUMS';saved_check_sums=sums.read_bytes();sums.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'check',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing checker manifest reports incomplete bundle')
    sums.write_bytes(saved_check_sums);checker.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'check',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing checker binary reports incomplete bundle')
    checker.write_bytes(checker_bytes);checker.chmod(0o755)
    r=subprocess.run(['/bin/sh',str(launcher),'check',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and not r.stderr and r.stdout=='ok: '+str(source)+'\n','restored checker scans without running target')
    # Installed tester runs def test_* functions on the installed interpreter.
    tester=moved/'bin/hs-test'
    tester_bytes=tester.read_bytes();tester_mtime=tester.stat().st_mtime_ns
    print('METRIC installed_tester_bytes',len(tester_bytes),flush=True)
    tsource=d/'sample tests.holy'
    tsource.write_text('def test_ok():\n  assert 1 + 1 == 2\n\ndef test_bad():\n  raise "boom"\n')
    r=subprocess.run(['/bin/sh',str(launcher),'test',str(tsource)],env=env,capture_output=True,text=True,timeout=60)
    check(r.returncode==1 and not r.stderr and r.stdout=='ok   '+str(tsource)+'::test_ok\nFAIL '+str(tsource)+'::test_bad: boom at line 5\n1 passed, 1 failed\n','relocated test reports pass/fail like the Python CLI '+repr((r.returncode,r.stdout,r.stderr[-150:])))
    check(tester.read_bytes()==tester_bytes and tester.stat().st_mtime_ns==tester_mtime,'test does not rebuild installed driver')
    tsource.write_text('def test_ok():\n  assert 1 + 1 == 2\n')
    r=subprocess.run(['/bin/sh',str(launcher),'test',str(tsource),'--json'],env=env,capture_output=True,text=True,timeout=60)
    check(r.returncode==0 and not r.stderr and json.loads(r.stdout)=={'passed':1,'failed':0,'results':[{'file':str(tsource),'test':'test_ok','ok':True}]},'test --json matches Python CLI shape '+repr((r.returncode,r.stdout,r.stderr[-150:])))
    r=subprocess.run(['/bin/sh',str(launcher),'test'],env=env,capture_output=True,text=True,timeout=10)
    check(r.returncode==2 and not r.stdout and 'usage:' in r.stderr,'test requires a path')
    tdir=d/'testdir';tdir.mkdir()
    (tdir/'test_a.holy').write_text('def test_ok():\n  assert 1 + 1 == 2\n')
    (tdir/'other.holy').write_text('def test_skip():\n  assert false\n')
    (tdir/'t_b.hs').write_text('def test_hs():\n  assert 2 * 3 == 6\n')
    r=subprocess.run(['/bin/sh',str(launcher),'test',str(tdir)],env=env,capture_output=True,text=True,timeout=120)
    check(r.returncode==0 and r.stdout=='ok   '+str(tdir)+'/t_b.hs::test_hs\nok   '+str(tdir)+'/test_a.holy::test_ok\n2 passed, 0 failed\n','test discovers test files in a directory '+repr((r.returncode,r.stdout[-200:],r.stderr[-150:])))
    tester.write_bytes(tester_bytes+b'changed')
    r=subprocess.run(['/bin/sh',str(launcher),'test',str(tsource)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'tester checksum failed' in r.stderr,'corrupt tester refused before running')
    # Corrupting this optional analysis route must not change the others.
    source.write_text('print 41\n')
    for command in ['run','interpret']:
        r=subprocess.run(['/bin/sh',str(launcher),command,str(source)],env=env,capture_output=True,text=True,timeout=30)
        check(r.returncode==0 and r.stdout=='41\n',command+' independent of tester checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'fmt',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='print 41\n','fmt independent of tester checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'check',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='ok: '+str(source)+'\n','check independent of tester checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'build',str(source),str(exe)],env=env,capture_output=True,text=True,timeout=60)
    if r.returncode==0:r=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='41\n','build independent of tester checksum')
    tester.write_bytes(tester_bytes)
    tsums=moved/'TEST_SHA256SUMS';saved_test_sums=tsums.read_bytes();tsums.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'test',str(tsource)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing tester manifest reports incomplete bundle')
    tsums.write_bytes(saved_test_sums);tester.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'test',str(tsource)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing tester binary reports incomplete bundle')
    tester.write_bytes(tester_bytes);tester.chmod(0o755)
    r=subprocess.run(['/bin/sh',str(launcher),'test',str(tsource)],env=env,capture_output=True,text=True,timeout=60)
    check(r.returncode==0 and not r.stderr and r.stdout=='ok   '+str(tsource)+'::test_ok\n1 passed, 0 failed\n','restored tester runs tests')
    # Installed explainer matches messages against the shipped catalog.
    check((moved/'docs/errors.md').read_bytes()==(ROOT/'docs/errors.md').read_bytes(),'bundle ships the error catalog')
    explainer=moved/'bin/hs-explain'
    explainer_bytes=explainer.read_bytes();explainer_mtime=explainer.stat().st_mtime_ns
    print('METRIC installed_explainer_bytes',len(explainer_bytes),flush=True)
    r=subprocess.run(['/bin/sh',str(launcher),'explain',"cannot find module 'absent_zz'"],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and not r.stderr and r.stdout.startswith('message: cannot find module \'absent_zz\'\npattern: cannot find module \'<m>\'  (Most common errors)  [E012]\n'),'relocated explain hits the shipped catalog '+repr((r.returncode,r.stdout,r.stderr[-150:])))
    check(explainer.read_bytes()==explainer_bytes and explainer.stat().st_mtime_ns==explainer_mtime,'explain does not rebuild installed driver')
    r=subprocess.run(['/bin/sh',str(launcher),'--json','explain',"cannot find module 'absent_zz'"],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and json.loads(r.stdout)['matches'][0]['code']=='E012','explain --json emits the catalog code '+repr((r.returncode,r.stdout[-200:],r.stderr[-150:])))
    r=subprocess.run(['/bin/sh',str(launcher),'explain','totally unmatchable qwerty'],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and r.stdout.startswith('no catalog entry for: totally unmatchable qwerty\n'),'explain reports no catalog entry with rc 1 '+repr((r.returncode,r.stdout,r.stderr[-150:])))
    r=subprocess.run(['/bin/sh',str(launcher),'explain'],env=env,capture_output=True,text=True,timeout=10)
    check(r.returncode==2 and not r.stdout and 'usage:' in r.stderr,'explain requires a message')
    explainer.write_bytes(explainer_bytes+b'changed')
    r=subprocess.run(['/bin/sh',str(launcher),'explain','index out of range'],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'explainer checksum failed' in r.stderr,'corrupt explainer refused before matching')
    # Corrupting this optional analysis route must not change the others.
    source.write_text('print 41\n')
    for command in ['run','interpret']:
        r=subprocess.run(['/bin/sh',str(launcher),command,str(source)],env=env,capture_output=True,text=True,timeout=30)
        check(r.returncode==0 and r.stdout=='41\n',command+' independent of explainer checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'fmt',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='print 41\n','fmt independent of explainer checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'check',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='ok: '+str(source)+'\n','check independent of explainer checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'build',str(source),str(exe)],env=env,capture_output=True,text=True,timeout=60)
    if r.returncode==0:r=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='41\n','build independent of explainer checksum')
    explainer.write_bytes(explainer_bytes)
    xsums=moved/'EXPLAIN_SHA256SUMS';saved_xsums=xsums.read_bytes();xsums.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'explain','index out of range'],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing explainer manifest reports incomplete bundle')
    xsums.write_bytes(saved_xsums);explainer.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'explain','index out of range'],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing explainer binary reports incomplete bundle')
    explainer.write_bytes(explainer_bytes);explainer.chmod(0o755)
    r=subprocess.run(['/bin/sh',str(launcher),'explain','index out of range'],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and 'pattern: index out of range  (Most common errors)  [E002]' in r.stdout,'restored explainer matches the catalog')
    # Installed hs-written compiler (hs cc) emits static ELFs from its subset.
    check((moved/'VERSION').read_bytes()==(ROOT/'VERSION').read_bytes(),'bundle ships VERSION')
    r=subprocess.run(['/bin/sh',str(launcher),'--version'],env=env,capture_output=True,text=True,timeout=10)
    check((r.returncode,r.stdout,r.stderr)==(0,'hs '+(ROOT/'VERSION').read_text().strip()+'\n',''),'hs --version prints the bundled version '+repr((r.returncode,r.stdout,r.stderr)))
    r=subprocess.run(['/bin/sh',str(launcher),'run','--version'],env=env,capture_output=True,text=True,timeout=10)
    check(r.returncode==0 and r.stdout=='hs '+(ROOT/'VERSION').read_text().strip()+'\n','--version after a command prints the version like the Python CLI')
    ccdriver=moved/'bin/hs-cc'
    ccdriver_bytes=ccdriver.read_bytes();ccdriver_mtime=ccdriver.stat().st_mtime_ns
    print('METRIC installed_cc_bytes',len(ccdriver_bytes),flush=True)
    csource=d/'cc sample.holy';csource.write_text('print 6 * 7\n')
    r=subprocess.run(['/bin/sh',str(launcher),'cc',str(csource),'-o',str(d/'cc-out')],env=env,capture_output=True,text=True,timeout=60)
    check(r.returncode==0 and not r.stdout and not r.stderr,'relocated cc compiles clean '+repr((r.returncode,r.stdout,r.stderr[-150:])))
    r=subprocess.run([str(d/'cc-out')],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='42\n','relocated cc output runs without Python/gcc')
    check(ccdriver.read_bytes()==ccdriver_bytes and ccdriver.stat().st_mtime_ns==ccdriver_mtime,'cc does not rebuild installed driver')
    r=subprocess.run(['/bin/sh',str(launcher),'cc'],env=env,capture_output=True,text=True,timeout=10)
    check(r.returncode==2 and not r.stdout and 'usage:' in r.stderr,'cc requires a source')
    ccdriver.write_bytes(ccdriver_bytes+b'changed')
    r=subprocess.run(['/bin/sh',str(launcher),'cc',str(csource),'-o',str(d/'cc-out2')],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'compiler checksum failed' in r.stderr,'corrupt compiler refused before compiling')
    # Corrupting this optional route must not change the others.
    source.write_text('print 41\n')
    for command in ['run','interpret']:
        r=subprocess.run(['/bin/sh',str(launcher),command,str(source)],env=env,capture_output=True,text=True,timeout=30)
        check(r.returncode==0 and r.stdout=='41\n',command+' independent of compiler checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'fmt',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='print 41\n','fmt independent of compiler checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'check',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='ok: '+str(source)+'\n','check independent of compiler checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'build',str(source),str(exe)],env=env,capture_output=True,text=True,timeout=60)
    if r.returncode==0:r=subprocess.run([str(exe)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='41\n','build independent of compiler checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'explain','index out of range'],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and '[E002]' in r.stdout,'explain independent of compiler checksum')
    ccdriver.write_bytes(ccdriver_bytes)
    csums=moved/'CC_SHA256SUMS';saved_cc_sums=csums.read_bytes();csums.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'cc',str(csource),'-o',str(d/'cc-out2')],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing compiler manifest reports incomplete bundle')
    csums.write_bytes(saved_cc_sums);ccdriver.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'cc',str(csource),'-o',str(d/'cc-out2')],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing compiler binary reports incomplete bundle')
    ccdriver.write_bytes(ccdriver_bytes);ccdriver.chmod(0o755)
    r=subprocess.run(['/bin/sh',str(launcher),'cc',str(csource),'-o',str(d/'cc-out2')],env=env,capture_output=True,text=True,timeout=60)
    check(r.returncode==0 and not r.stdout and not r.stderr,'restored compiler compiles')
    # Installed IR dumper (hs ir) prints the canonical IR text like the Python CLI.
    irsource=d/'ir sample.holy';irsource.write_text('for i, x in enumerate(["a", "b"]):\n  print i, x\n')
    oracle=subprocess.run([sys.executable,str(ROOT/'hs.py'),'ir',str(irsource)],capture_output=True,text=True,timeout=60,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
    r=subprocess.run(['/bin/sh',str(launcher),'ir',str(irsource)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and (r.returncode,r.stdout,r.stderr)==(oracle.returncode,oracle.stdout,oracle.stderr) and r.stdout.startswith('func enumerate$L1(xs):\n'),'relocated ir dumps the prelude-injected IR like the Python CLI '+repr((r.returncode,r.stdout[:80],r.stderr[-150:])))
    r=subprocess.run(['/bin/sh',str(launcher),'ir'],env=env,capture_output=True,text=True,timeout=10)
    check(r.returncode==2 and not r.stdout and 'usage:' in r.stderr,'ir requires a source')
    irdriver=moved/'bin/hs-ir';irdriver_bytes=irdriver.read_bytes()
    irdriver.write_bytes(irdriver_bytes+b'changed')
    r=subprocess.run(['/bin/sh',str(launcher),'ir',str(irsource)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'IR dumper checksum failed' in r.stderr,'corrupt IR dumper refused before dumping')
    # Corrupting this optional route must not change the others.
    source.write_text('print 41\n')
    for command in ['run','interpret']:
        r=subprocess.run(['/bin/sh',str(launcher),command,str(source)],env=env,capture_output=True,text=True,timeout=30)
        check(r.returncode==0 and r.stdout=='41\n',command+' independent of IR dumper checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'check',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='ok: '+str(source)+'\n','check independent of IR dumper checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'explain','index out of range'],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and '[E002]' in r.stdout,'explain independent of IR dumper checksum')
    r=subprocess.run(['/bin/sh',str(launcher),'cc',str(csource),'-o',str(d/'cc-out3')],env=env,capture_output=True,text=True,timeout=60)
    check(r.returncode==0 and not r.stdout and not r.stderr,'cc independent of IR dumper checksum')
    irdriver.write_bytes(irdriver_bytes)
    isums=moved/'IR_SHA256SUMS';saved_isums=isums.read_bytes();isums.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'ir',str(irsource)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing IR dumper manifest reports incomplete bundle')
    isums.write_bytes(saved_isums);irdriver.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'ir',str(irsource)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing IR dumper binary reports incomplete bundle')
    irdriver.write_bytes(irdriver_bytes);irdriver.chmod(0o755)
    r=subprocess.run(['/bin/sh',str(launcher),'ir',str(irsource)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout.startswith('func enumerate$L1(xs):\n'),'restored IR dumper dumps')
    # Relocated native REPL, isolated PATH, no launch-time compiler or Python.
    from test_repl_native import SESSIONS
    repl=moved/'bin/hs-repl';repl_bytes=repl.read_bytes();repl_mtime=repl.stat().st_mtime_ns
    module.write_text('value = 19\n')
    sessions=dict(SESSIONS, imported='import support\nsupport.value\n')
    for label,script in sorted(sessions.items()):
        expected_repl=subprocess.run([sys.executable,str(ROOT/'interp.py'),'--repl'],input=script,cwd=d,capture_output=True,text=True,timeout=30)
        r=subprocess.run(['/bin/sh',str(launcher),'repl'],input=script,cwd=d,env=env,capture_output=True,text=True,timeout=30)
        check((r.returncode,r.stdout,r.stderr)==(expected_repl.returncode,expected_repl.stdout,expected_repl.stderr),'relocated repl differential '+label+repr((r.returncode,r.stdout,r.stderr[-150:])))
    for args in [[],['ignored.holy'],['--json']]:
        r=subprocess.run(['/bin/sh',str(launcher),'repl']+args,input='',cwd=d,env=env,capture_output=True,text=True,timeout=30)
        check(r.returncode==0 and not r.stdout and not r.stderr,'repl EOF and ignored extras '+repr(args))
    r=subprocess.run(['/bin/sh',str(launcher),'repl'],input='extern:\n  I64 puts(Str s)\n\n4 + 4\n',cwd=d,env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and 'unsupported instruction ffi' in r.stdout and r.stdout.endswith('8\n') and not r.stderr,'repl FFI refusal then session recovery')
    # A real pseudo-terminal exercises the banner/prompts and ctrl-D path.
    import errno,pty,select
    master,slave=pty.openpty()
    proc=subprocess.Popen(['/bin/sh',str(launcher),'repl'],stdin=slave,stdout=slave,stderr=slave,cwd=d,env=env)
    os.close(slave)
    tty_output=b''
    def tty_until(marker):
        global tty_output
        deadline=time.monotonic()+15
        while marker not in tty_output:
            remaining=deadline-time.monotonic()
            if remaining<=0 or not select.select([master],[],[],remaining)[0]:
                raise AssertionError(('repl tty timeout',tty_output))
            try:chunk=os.read(master,4096)
            except OSError as e:
                if e.errno==errno.EIO:break
                raise
            if not chunk:break
            tty_output+=chunk
        return marker in tty_output
    try:
        ready=tty_until(b'>>> ')
        os.write(master,b'def twice(n):\n  return n * 2\n\n')
        continued=tty_until(b'... ')
        os.write(master,b'twice(21)\n')
        evaluated=tty_until(b'42\r\n')
        os.write(master,b'\x04')
        rc=proc.wait(timeout=15)
        check(ready and continued and evaluated and rc==0 and b'repl (ctrl-d to quit)' in tty_output,'relocated repl terminal banner/multiline/prompts/evaluation/EOF '+repr(tty_output))
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
        os.close(master)
    check(repl.read_bytes()==repl_bytes and repl.stat().st_mtime_ns==repl_mtime,'repl never rebuilds installed driver')
    repl.write_bytes(repl_bytes+b'changed')
    r=subprocess.run(['/bin/sh',str(launcher),'repl'],input='print "TARGET RAN"\n',cwd=d,env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'repl checksum failed' in r.stderr,'corrupt repl refused before stdin execution')
    source.write_text('print 47\n')
    r=subprocess.run(['/bin/sh',str(launcher),'interpret',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='47\n','interpret independent of repl checksum')
    repl.write_bytes(repl_bytes)
    sums=moved/'REPL_SHA256SUMS';saved_repl_sums=sums.read_bytes();sums.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'repl'],input='2+2\n',env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing repl manifest reports incomplete bundle')
    sums.write_bytes(saved_repl_sums);repl.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'repl'],input='2+2\n',env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==1 and not r.stdout and 'install a new complete bundle' in r.stderr,'missing repl binary reports incomplete bundle')
    repl.write_bytes(repl_bytes);repl.chmod(0o755)
    r=subprocess.run(['/bin/sh',str(launcher),'repl'],input='2+2\n',env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode==0 and r.stdout=='4\n' and not r.stderr,'restored repl evaluates')
    # Installed language server (hs lsp) answers an initialize handshake over stdio.
    def lsp_frame(obj):
        body=json.dumps(obj).encode()
        return b'Content-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body
    lsp_input=lsp_frame({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"processId":None,"rootPath":None,"capabilities":{}}})+lsp_frame({"jsonrpc":"2.0","id":2,"method":"shutdown"})+lsp_frame({"jsonrpc":"2.0","method":"exit"})
    r=subprocess.run(['/bin/sh',str(launcher),'lsp'],env=env,input=lsp_input,capture_output=True,timeout=60)
    check(r.returncode==0 and b'"capabilities"' in r.stdout and b'holyshit-lsp' in r.stdout,'relocated lsp initialize/shutdown handshake '+repr((r.returncode,r.stdout[:200],r.stderr[-150:])))
    lspdriver=moved/'bin/hs-lsp';lspdriver_bytes=lspdriver.read_bytes()
    lspdriver.write_bytes(lspdriver_bytes+b'changed')
    r=subprocess.run(['/bin/sh',str(launcher),'lsp'],env=env,input=lsp_input,capture_output=True,timeout=30)
    check(r.returncode==1 and not r.stdout and b'language server checksum failed' in r.stderr,'corrupt language server refused before serving')
    lspdriver.write_bytes(lspdriver_bytes)
    lsums=moved/'LSP_SHA256SUMS';saved_lsums=lsums.read_bytes();lsums.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'lsp'],env=env,input=lsp_input,capture_output=True,timeout=30)
    check(r.returncode==1 and not r.stdout and b'install a new complete bundle' in r.stderr,'missing language server manifest reports incomplete bundle')
    lsums.write_bytes(saved_lsums);lspdriver.unlink()
    r=subprocess.run(['/bin/sh',str(launcher),'lsp'],env=env,input=lsp_input,capture_output=True,timeout=30)
    check(r.returncode==1 and not r.stdout and b'install a new complete bundle' in r.stderr,'missing language server binary reports incomplete bundle')
    lspdriver.write_bytes(lspdriver_bytes);lspdriver.chmod(0o755)
    r=subprocess.run(['/bin/sh',str(launcher),'lsp'],env=env,input=lsp_input,capture_output=True,timeout=60)
    check(r.returncode==0 and b'"capabilities"' in r.stdout,'restored language server serves')
    source.write_text('print 1 / 0\n')
    r=subprocess.run(['/bin/sh',str(launcher),'run',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode!=0 and 'division by zero' in r.stderr,'runtime error status')
    source.write_text('if\n');exe.write_bytes(b'preserve')
    r=subprocess.run(['/bin/sh',str(launcher),'build',str(source),str(exe)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode!=0 and exe.read_bytes()==b'preserve','invalid source preserves output')
    source.write_text('print "TARGET RAN"\n')
    eager=moved/'bin/hs-eager';data=eager.read_bytes();eager.write_bytes(data+b'changed')
    r=subprocess.run(['/bin/sh',str(launcher),'run',str(source)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode!=0 and 'TARGET RAN' not in r.stdout,'corrupt eager binary refused before execution')
    eager.write_bytes(data)
    before=(moved/'EAGER_SHA256SUMS').read_bytes()
    r=subprocess.run(['/bin/sh',str(ROOT/'scripts/install-native.sh'),str(moved)],env=env,capture_output=True,text=True,timeout=30)
    check(r.returncode!=0 and (moved/'EAGER_SHA256SUMS').read_bytes()==before,'existing directory refused')
print(f'{passed}/{passed+failed} relocated native bundle gates (PATH without Python/gcc)')
sys.exit(bool(failed))
