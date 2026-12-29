#!/usr/bin/env python3
"""Every call site's argument count against the definition it can only mean.

A signature change has to reach every caller. One unit missed three callers of
kxhci.init - two in committed .holy sources, one inside an f-string in
test_xhci.py - and each miss cost a full CI gate, because the compiler does not
check arity: a short call compiles, and the program dies at run time on the path
that happens to execute it (interp says "wants 4 args, got 3").

What this gate resolves and fails on:

- a call through an imported module (`kxhci.init`, `std.list.fold`) against that
  module's definitions and extern declarations, including a member the module
  does not have, which is a rename that got away;
- a call to a name defined in the same file, or to a name defined with one
  arity anywhere in the corpus, which catches a caller that forgot its import;
- a call to an extern declared in the file, against the declaration.

What it counts instead of checking, and says so every run:

- a call through a bound name - a function passed as a value. Holy passes
  functions around, so that is dynamic by design and cannot be resolved
  statically;
- a call into a module with no source in the tree (a test fixture the harness
  provides at run time).

A bare name that is none of the above fails, so a typo or a renamed function
cannot pass as "dynamic". The exception is INTRINSICS, a reviewed list: adding
an intrinsic to the compiler means adding it here, once.

Sources are every .holy file in the tree plus Holy source embedded in the
Python tests and scripts, with f-string placeholders replaced by 0 so the
fragment parses. The embedded case is not decoration - the third missed caller
lived in one, where no grep over .holy files could see it.

Not in scope, and named so nobody assumes otherwise: a Python string that
happens to parse as Holy is only read when it imports a module that has a .holy
file, so scripts that build Python source in strings are not mistaken for Holy
programs; `tests/py2hs_corpus` is Python-subset input for the translator rather
than Holy code; and EXPECTED_FAILURES lists the fixtures whose whole point is a
call with the wrong count.
"""
import ast as pyast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import interp

# The compiler's intrinsic and extern namespace: names a Holy program may call
# without a definition in the corpus. Taken from the tables the backends switch
# on (x64gen.py's intrinsic tuples, the kernel's scall/ioport/cr3 family) and
# the py_* helpers the translated Python runtime calls.
INTRINSICS = frozenset("""
abs asm atoi call0 cos cr2 cr3 ctx_swap dlopen dlsym enter_user exec_enter
fflush floor free getenv gmtime_r halt_once hs_add3 hs_z_bound hs_z_compress
hs_z_uncompress image_end invlpg ioport_in ioport_out irq_off irq_on ldexp
malloc mb_info mb_magic mmap mouse_event mprotect munmap pmm_free pmm_total
pow printf puts qsort readkey_event rename scall sched_on_tick sched_tick_clear
set_cr3 sin strchr strlen syscall_register task_init task_run tlb_flush
type_name user_fault_arm user_fault_take user_stop
py_abs py_add py_all py_any py_assert py_chr py_close py_copy py_count py_decode
py_dict py_discard py_encode py_endswith py_enumerate py_extend py_find
py_floordiv py_fmt py_format py_get py_hex py_index py_insert py_isdigit
py_isinstance py_items py_join py_key py_list py_lower py_map py_max py_min
py_open py_ord py_pack py_pop py_pow py_print py_remove py_rep py_replace
py_repr py_reversed py_rfind py_rsplit py_set py_setdefault py_sort py_sorted
py_split py_startswith py_strip py_sum py_tail py_type py_unpack py_update
py_upper py_zip
""".split())

# Files whose wrong-arity call is the point. Each needs a reason, because an
# entry here is a hole in the gate.
EXPECTED_FAILURES = {
    'tests/arity.holy': 'fixture: test_irinterp asserts the arity error itself',
    'tests/x64/arity.holy': 'fixture: the x64 arity-error case, same program',
    'tests/err_fficall.holy': 'fixture: the wrong-arity extern call is the case',
}
# tests/err_*.holy are the language's error fixtures by convention: each one is
# a program that must fail, and a call in the wrong shape is often how.
EXPECTED_FAILURE_GLOBS = ('tests/err_*.holy',)

# Sites this gate cannot see, with the reason they are allowed. A call site that
# is reachable from a gate belongs in neither list.
ALLOWED_SITES = {
    ('tests/xkernel/xkernel_raisehalt.holy', 'init'): 'fixture: the program is '
        'built against tests/xkernel/xkernel_raisehalt_kxhci.holy, a frozen '
        'three-parameter copy of kxhci, and tests/test_xkernel.py asserts it '
        'completes against that copy and raises against the real module, so a '
        'fourth argument here would delete the case',
    ('selfhost/be/be.holy', 'Gen'): 'the self-hosted AST build path calls a '
        'three-parameter constructor with two arguments; nothing in the tree '
        'calls the hs build_x64_ast, so the path is unreachable and the fix '
        'would mean regenerating be.holy and the pinned seed',
}

SKIP_DIRS = ('tests/py2hs_corpus',)


def defs(node):
    """name -> set of arities, over every def in a program (classes included)."""
    out = {}
    def visit(n):
        if isinstance(n, dict):
            if n.get('t') == 'def':
                out.setdefault(n['name'], set()).add(len(n.get('params') or []))
            for v in n.values(): visit(v)
        elif isinstance(n, list):
            for v in n: visit(v)
    visit(node)
    return out


def externs(node):
    out = {}
    def visit(n):
        if isinstance(n, dict):
            if n.get('t') == 'extern':
                for d in n.get('decls') or []:
                    out.setdefault(d['name'], set()).add(len(d.get('params') or []))
            for v in n.values(): visit(v)
        elif isinstance(n, list):
            for v in n: visit(v)
    visit(node)
    return out


def imports(node):
    """local name -> module name, for `import a` and `import a.b`."""
    out = {}
    def visit(n):
        if isinstance(n, dict):
            if n.get('t') == 'import':
                out[n['name'].rsplit('.', 1)[-1]] = n['name']
            for v in n.values(): visit(v)
        elif isinstance(n, list):
            for v in n: visit(v)
    visit(node)
    return out


def bound(node):
    """Every name a program binds: params, assignments, loop vars, imports."""
    out = set()
    def visit(n):
        if isinstance(n, dict):
            t = n.get('t')
            if t == 'def':
                out.add(n['name'])
                for p in (n.get('params') or []): out.add(p)
            elif t == 'set': out.add(n.get('name'))
            elif t == 'for': out.add(n.get('var'))
            elif t == 'try' and n.get('ename'): out.add(n.get('ename'))
            elif t == 'import': out.add(n['name'].rsplit('.', 1)[-1])
            for k, v in n.items():
                if k != 'name': visit(v)
        elif isinstance(n, list):
            for v in n: visit(v)
    visit(node)
    return out


def calls(node):
    """(line, callee kind, name, args, module name) for every call."""
    out = []
    def visit(n):
        if isinstance(n, dict):
            if n.get('t') == 'call':
                fn = n.get('fn') or {}
                obj = fn.get('obj') or {}
                out.append((n.get('line'), fn.get('t'), fn.get('name'),
                            len(n.get('args') or []),
                            obj.get('name') if fn.get('t') == 'attr' else None))
            for v in n.values(): visit(v)
        elif isinstance(n, list):
            for v in n: visit(v)
    visit(node)
    return out


def embedded_sources():
    """Holy source inside the Python tests and scripts, as (label, text)."""
    out = []
    for p in sorted(ROOT.glob('tests/*.py')) + sorted(ROOT.glob('scripts/*.py')):
        try:
            tree = pyast.parse(p.read_text())
        except SyntaxError:
            continue
        for node in pyast.walk(tree):
            if isinstance(node, pyast.JoinedStr):
                out.append((f'{p.relative_to(ROOT)}:{node.lineno}',
                            ''.join('0' if isinstance(v, pyast.FormattedValue) else v.value
                                    for v in node.values)))
            elif isinstance(node, pyast.Constant) and isinstance(node.value, str):
                out.append((f'{p.relative_to(ROOT)}:{node.lineno}', node.value))
    return out


def main():
    corpus = {}
    for p in sorted(ROOT.rglob('*.holy')):
        rel = str(p.relative_to(ROOT))
        if any(rel.startswith(d) for d in SKIP_DIRS):
            continue
        try:
            corpus[p] = interp.parse_program(p.read_text())
        except interp.HSErr:
            continue        # a fixture that does not parse has no call sites
    # Keyed by path without the suffix, not by stem: std/bitmap.holy and
    # tests/x64/bitmap.holy share a stem, and a stem-keyed index keeps whichever
    # came last, which reads as "that module has no such function".
    module_defs = {str(p.relative_to(ROOT).with_suffix('')): (defs(prog), externs(prog))
                   for p, prog in corpus.items()}
    # search order the language itself uses for an import
    search = ('', 'selfhost', 'selfhost/be', 'kernel', 'std')

    def resolve(name, importer=None):
        """(defs, externs) for a module name, or None when the tree has no source."""
        key = name.replace('.', '/')
        order = []
        if importer is not None and importer.suffix:
            order.append(str((importer.parent / (key + '.holy')).resolve().relative_to(ROOT))[:-5]
                         if (importer.parent / (key + '.holy')).exists() else None)
        for d in search:
            order.append((d + '/' + key) if d else key)
        for cand in order:
            if cand in module_defs:
                return module_defs[cand]
        hits = [k for k in module_defs if k.endswith('/' + key)]
        if len(hits) == 1:
            return module_defs[hits[0]]
        if hits:        # ambiguous: accept a member any candidate defines
            merged = ({}, {})
            for h in hits:
                for i, table in enumerate(module_defs[h]):
                    for n, a in table.items(): merged[i].setdefault(n, set()).update(a)
            return merged
        return None

    arities = {}
    for d, _ in module_defs.values():
        for name, ar in d.items(): arities.setdefault(name, set()).update(ar)
    unique = {n: next(iter(a)) for n, a in arities.items() if len(a) == 1}

    units = [(str(p.relative_to(ROOT)), prog, p) for p, prog in corpus.items()]
    embedded = 0
    for label, text in embedded_sources():
        if '(' not in text:
            continue
        try:
            prog = interp.parse_program(text)
        except interp.HSErr:
            continue
        # A Python string that happens to parse as Holy is not a Holy program;
        # it counts only when it reaches into the corpus, which is the shape of
        # a generated test program.
        if not any(resolve(n) for n in imports(prog).values()):
            continue
        if not calls(prog):
            continue
        units.append((label, prog, None))
        embedded += 1

    problems, sourceless = [], set()
    checked = dynamic = 0
    for label, prog, path in units:
        local = defs(prog)
        ext = externs(prog)
        imported = imports(prog)
        names = bound(prog)
        if label in EXPECTED_FAILURES or any(Path(label).match(g) for g in EXPECTED_FAILURE_GLOBS):
            continue
        for line, kind, name, nargs, modname in calls(prog):
            where = f'{label}:{line}'
            if any(label == f and name == n for (f, n) in ALLOWED_SITES):
                continue
            if kind == 'attr' and modname in imported:
                target = resolve(imported[modname], path)
                if target is None:
                    sourceless.add(imported[modname])
                    continue
                tdefs, text_ = target
                table = tdefs if name in tdefs else (text_ if name in text_ else None)
                if table is None:
                    problems.append(f'{where}: {imported[modname]} has no function {name}()')
                else:
                    checked += 1
                    if nargs not in table[name]:
                        problems.append(f'{where}: {imported[modname]}.{name}() takes '
                                        f'{" or ".join(str(a) for a in sorted(table[name]))}, '
                                        f'called with {nargs}')
            elif kind == 'var' and name in local:
                checked += 1
                if nargs not in local[name]:
                    problems.append(f'{where}: {name}() takes '
                                    f'{" or ".join(str(a) for a in sorted(local[name]))}, '
                                    f'called with {nargs}')
            elif kind == 'var' and name in ext:
                checked += 1
                if nargs not in ext[name]:
                    problems.append(f'{where}: extern {name}() takes '
                                    f'{" or ".join(str(a) for a in sorted(ext[name]))}, '
                                    f'called with {nargs}')
            elif kind == 'var' and name in interp.BUILTINS:
                dynamic += 1     # a builtin: its arity is the language's business
            elif kind == 'var' and name not in names and name in unique:
                checked += 1
                if nargs != unique[name]:
                    problems.append(f'{where}: {name}() is defined once in the tree with '
                                    f'{unique[name]} args, called with {nargs}')
            elif kind == 'var' and name not in names and name not in interp.BUILTINS \
                    and name not in INTRINSICS:
                problems.append(f'{where}: {name}() is not defined anywhere, not a builtin, '
                                f'not an intrinsic and not a bound name')
            else:
                dynamic += 1

    for p in problems:
        print('FAIL', p)
    print(f'{checked} call sites checked against a definition, {dynamic} through a bound name '
          f'(dynamic by design), {len(problems)} problems')
    print(f'{len(units)} sources ({len(corpus)} .holy, {embedded} embedded in Python)'
          + (f'; modules with no source in the tree, not checked: {", ".join(sorted(sourceless))}'
             if sourceless else ''))
    if problems:
        print(f'{len(problems)} call site(s) disagree with their definition')
        sys.exit(1)


if __name__ == '__main__':
    main()
