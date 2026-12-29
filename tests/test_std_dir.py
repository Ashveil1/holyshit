#!/usr/bin/env python3
"""Pure-hs std.dir against a real tree, on every hosted route.

The tree is built here, so the reference is computed by walking it with
os.walk rather than by trusting the module: what the language has is ls(), and
everything std.dir does - which names are directories, what is under a nested
one, what a suffix or a file name matches - is the part being checked.
"""
import contextlib
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import interp
import ir
import x64gen

env = dict(os.environ, HSROOT=str(ROOT), HSPATH=os.pathsep.join([
    str(ROOT), str(ROOT/'selfhost'), str(ROOT/'selfhost/be')]))

# a tree with nesting, an empty directory, a dotfile and one non-ASCII name
TREE = [
    ('f1.txt', 'one'),
    ('.hidden', 'dot'),
    ('z.holy', 'zed'),
    ('a/f2.holy', 'two'),
    ('a/b/f3.holy', 'three'),
    ('c/f4.txt', 'four'),
    ('ไทย.holy', 'thai'),
]


def build_tree(root):
    root.mkdir(parents=True, exist_ok=True)
    (root/'empty').mkdir()
    for rel, body in TREE:
        p = root/rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding='utf-8')


def names(path):
    return sorted(os.listdir(path))


def is_dir(path):
    return os.path.isdir(path)


def ref_files(root):
    return sorted(n for n in names(root) if not is_dir(root/n))


def ref_dirs(root):
    return sorted(n for n in names(root) if is_dir(root/n))


def ref_walk(root):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel = os.path.relpath(dirpath, root)
        for f in filenames:
            out.append(f if rel == '.' else rel.replace(os.sep, '/') + '/' + f)
    return sorted(out)


def ref_suffix(root, suffix):
    return sorted(p for p in ref_walk(root) if p.endswith(suffix))


def ref_find(root, name):
    return sorted(p for p in ref_walk(root) if p.rsplit('/', 1)[-1] == name)


def lit(value):
    return json.dumps(value, ensure_ascii=False)


with tempfile.TemporaryDirectory(prefix='hs-dir-') as tmp:
    d = Path(tmp)
    tree = d/'tree'
    build_tree(tree)
    root = str(tree)

    want = [
        names(tree), ref_files(tree), ref_dirs(tree), ref_walk(tree),
        ref_suffix(tree, '.holy'), ref_suffix(tree, '.txt'),
        ref_find(tree, 'f4.txt'), ref_find(tree, 'nothing.txt'),
        [n for n in names(tree/'a')],
        [True, False, True, False],
    ]

    text = 'import std.dir\nresults = []\n'
    text += 'append(results, std.dir.entries(' + lit(root) + '))\n'
    text += 'append(results, std.dir.files(' + lit(root) + '))\n'
    text += 'append(results, std.dir.dirs(' + lit(root) + '))\n'
    text += 'append(results, std.dir.walk(' + lit(root) + '))\n'
    text += 'append(results, std.dir.walk_suffix(' + lit(root) + ', ".holy"))\n'
    text += 'append(results, std.dir.walk_suffix(' + lit(root) + ', ".txt"))\n'
    text += 'append(results, std.dir.find(' + lit(root) + ', "f4.txt"))\n'
    text += 'append(results, std.dir.find(' + lit(root) + ', "nothing.txt"))\n'
    text += 'append(results, std.dir.entries(' + lit(root) + ' + "/a"))\n'
    text += 'append(results, [std.dir.is_dir(' + lit(root) + ' + "/a"), '
    text += 'std.dir.is_dir(' + lit(root) + ' + "/f1.txt"), '
    text += 'std.dir.is_dir(' + lit(root) + ' + "/empty"), '
    text += 'std.dir.is_dir(' + lit(root) + ' + "/missing")])\n'
    text += 'expected = ' + lit(want) + '\n'
    text += ('for i in range(len(expected)):\n'
             '  if results[i] != expected[i]:\n'
             '    print i\n'
             '    raise "std.dir result mismatch"\n'
             'print len(results)\n')

    # a chain deeper than the cap, so the walk refuses instead of looping
    deep = d/'deep'
    p = deep
    for i in range(40):
        p = p/('d' + str(i))
    p.mkdir(parents=True)
    (p/'leaf.txt').write_text('leaf', encoding='utf-8')
    deep_prog = ('import std.dir\n'
                 'print len(std.dir.walk(' + lit(str(deep)) + '))\n')

    source = d/'dirs.holy'
    source.write_text(text, encoding='utf-8')
    deep_source = d/'deep.holy'
    deep_source.write_text(deep_prog, encoding='utf-8')

    def verify(label, r):
        assert r.returncode == 0, (label, r.returncode, r.stderr[-1500:])
        assert not r.stderr, (label, r.stderr[-1500:])
        assert r.stdout == str(len(want)) + '\n', (label, r.stdout[-2000:])
        print('ok std.dir corpus', label, len(want), 'cases', flush=True)

    def check_deep(label, r):
        assert r.returncode == 70, (label, r.returncode, r.stdout[-400:], r.stderr[-400:])
        assert 'deeper than 32 levels' in r.stderr, (label, r.stderr[-400:])
        print('ok std.dir depth cap', label, flush=True)

    verify('reference', subprocess.run([sys.executable, str(ROOT/'interp.py'), str(source)],
           env=env, capture_output=True, text=True, timeout=120))
    check_deep('reference', subprocess.run([sys.executable, str(ROOT/'interp.py'), str(deep_source)],
               env=env, capture_output=True, text=True, timeout=120))
    # The reference IR executor is deliberately filesystem-free: its builtin set
    # is pure (len, str, range, append, ...), with no ls, open or read, so a
    # module that lists directories cannot run there at all. That is a boundary
    # of the IR runtime rather than a gap in this module, so this route is
    # skipped with the reason instead of being made to pass.
    print('skip reference-ir: the IR runtime has no filesystem builtins')
    runner = []
    if platform.machine() not in ('x86_64', 'amd64'):
        qemu = shutil.which('qemu-x86_64')
        if not qemu:
            print('skip hosted x86 path routes: qemu-x86_64 unavailable')
            raise SystemExit(0)
        runner = [qemu]
    old = os.environ.get('HSPATH')
    os.environ['HSPATH'] = env['HSPATH']
    try:
        for label, build in [('ir-x64', x64gen.build_x64), ('ast-x64', x64gen.build_x64_ast)]:
            image = d/label
            with contextlib.redirect_stdout(io.StringIO()):
                rc = build(str(source), str(image))
            assert rc == 0 and image.exists(), label
            verify(label, subprocess.run(runner + [str(image)], env=env, capture_output=True, text=True, timeout=120))
    finally:
        if old is None: os.environ.pop('HSPATH', None)
        else: os.environ['HSPATH'] = old
    for label, src in [('seed-native', source), ('hs-interpreter', ROOT/'selfhost/be/irinterp_run.holy')]:
        image = d/label
        r = subprocess.run(runner + [str(ROOT/'bootstrap/hs-hosted-x86_64'), str(src), str(image)],
                           env=env, capture_output=True, text=True, timeout=300)
        assert r.returncode == 0 and image.exists(), (label, r.stdout[-500:], r.stderr[-500:])
        command = runner + [str(image)]
        if label == 'hs-interpreter': command.append(str(source))
        verify(label, subprocess.run(command, env=env, capture_output=True, text=True, timeout=120))
    if '--skip-gcc' not in sys.argv:
        verify('gcc-native', subprocess.run([sys.executable, str(ROOT/'hs.py'), 'run', str(source), '--backend', 'native'],
                env=env, capture_output=True, text=True, timeout=180))
print(str(5 if '--skip-gcc' in sys.argv else 6) + '/6 std.dir execution routes; ' + str(len(want)) + ' cases each')
