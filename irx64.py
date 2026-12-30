#!/usr/bin/env python3
"""holyshit IR -> x86-64 machine code (no gcc). Task 4, part 1.

    python3 irx64.py prog.holy -o prog   # build through the IR (hosted only)

GenIR subclasses x64gen.Gen and reuses its entire runtime (value model,
heap, builtins, error machinery) plus its leaf emitters. Only the
driving layer is new: IR blocks/temps instead of AST scopes. Semantics
equal x64gen-today by construction (same emitters); the IR path will be
where divergences get fixed, one at a time, after the switchover.

Subset: const/bin/un/br/jmp/ret/phi/load/stvar/stglobal/print/call/
mkfunc plus containers (build_list/dict/index/slice/setindex/iterseq).
try/import/unsafe/extern/attr stay out (later work).
"""
import struct as _st
import sys

import interp
from interp import HSErr
import ir as IR
from x64gen import Gen

RAW_KERNEL_BUILTINS = {"alloc", "load8", "load32", "load64", "store8", "store32", "store64", "as_ptr", "as_int"}
KERNEL_BUILTINS = {"ticks", "readkey", "readkey_code", "readkey_nav", "readkey_event", "mouse_event", "pmm_alloc", "pmm_total", "pmm_free",
    "mb_info", "mb_magic", "image_end", "cr2", "cr3", "set_cr3", "invlpg",
    "tlb_flush", "ctx_swap", "task_run", "task_init", "irq_off", "irq_on",
    "halt_once",
    "sched_on_tick", "sched_tick_clear", "syscall_register", "user_stop",
    "enter_user", "exec_enter", "ioport_in", "ioport_out",
    "user_fault_arm", "user_fault_take"}

# Builtins that only a hosted image can carry: each one reaches the value
# protocol below and emits `call bi_call`, which no freestanding image
# defines. Gen refuses the same names in its freestanding branch
# ("builtin '<name>' not in x64 subset", x64gen.py ev_call); without this
# the IR route built the call and died in resolve() with
# "undefined label bi_call" - a crash, not a refusal.
HOST_ONLY_BUILTINS = {"input", "open", "read", "write", "close", "argv",
                      "env", "system"}

NOT_A_VALUE = {
    # var_get's "is not a value (call it)" list minus BI_VALUES (which take
    # the builtin-value path first, exactly like x64gen-today)
    "float", "ticks", "readkey", "readkey_code", "readkey_nav", "readkey_event", "mouse_event", "pmm_alloc", "meminfo",
    "tcp_connect", "tcp_send", "tcp_recv", "tcp_close", "tcp_listen",
    "tcp_accept", "http_get", "json_parse", "json_str", "read_text",
    "read_bytes", "write_text", "append_text", "append_bytes", "exists", "ls",
    "mkdir", "remove", "rename", "json_load",
    "json_save", "write_bytes", "alloc", "load8", "load32", "load64", "store8",
    "store32", "store64", "as_ptr", "as_int", "asm", "utf8_decode",
}

# builtins with an inline call emitter but no value form in x64gen-today.
# A `load` of one whose temp feeds call-fn positions exclusively gets a
# dummy value (the inline path ignores it); any other use raises.
INLINE_ONLY = {"float", "write_bytes", "append_bytes"}

# builtins where a DIRECT call must use the inline emitter (exact error
# lines) while first-class uses go through the value/stub protocol
# (whose type errors carry the stub's line 0, like x64gen-today).
INLINE_DIRECT = {"write_bytes", "append_bytes", "float", "len", "str", "int",
                 "range", "append", "ticks", "exit",
                 "read_text", "read_bytes", "write_text", "append_text", "exists", "ls",
                 "mkdir", "remove", "rename", "read_mem", "has", "contains",
                 "keys", "values", "split", "find", "join"}
# Text calls use source-line inline checks only at valid arity. Invalid
# counts retain the runtime-catchable builtin stub and its existing message.


class GenIR(Gen):
    def emit_malloc(self):
        import gcrt
        gcrt.emit_gc_malloc(self)

    def __init__(self, irmod, prog_dir, freestanding=False, prog_path=None):
        Gen.__init__(self, [], "<main>", freestanding)
        self.irmod = irmod
        self.prog_dir = prog_dir
        self.prog_path = prog_path
        self.flabel = {}  # ir func key -> code label
        self.frames = {}  # ir func key -> frame descriptor
        self.glabels = {}  # (modpfx, name) -> data label
        self.modtab = {}  # dotted name -> module record
        self.funcmod = {}  # ir func key -> module dotted name (""/"a.b")
        self.mod_globals = {}  # modpfx -> set(stored names)
        self.allfuncs = {}
        self.allorder = []
        self.ffi_syms = []   # extern C symbols (GOT slot order)
        self.ffi_libs = []   # DT_NEEDED sonames beyond libc
        self.ffi_owners = {}  # declared symbol -> loader library

    # ----- planning (no code): slots, caps, globals -----

    def cs_file_ir(self, key):
        """The file a function's code is in, as the trace prints it.

        The IR keeps the module a function belongs to ("" for the program
        itself) but not the path it was loaded from; the loader only ever
        loads <dir>/<name>.holy, so the base name is the module's last
        dotted component. The main file is the one the driver was given.
        """
        import os as _os
        dotted = self.funcmod.get(key, "")
        if not dotted:
            path = getattr(self, "prog_path", None)
            if path and not str(path).startswith("<"):
                return _os.path.basename(str(path))
            return "<main>"
        return dotted.split(".")[-1] + ".holy"

    def _glabel(self, name, modpfx=""):
        key = (modpfx, name)
        lab = self.glabels.get(key)
        if lab is None:
            lab = f"hsG_ir_{len(self.glabels)}"
            self.glabels[key] = lab
            self.a.data_label(lab)
            self.a.data_qword(Gen.HS_UNBOUND)
        return lab

    def _find_module(self, name, from_dir, ln):
        import os as _os
        import re as _re
        if not _re.match(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_]"
                         r"[A-Za-z0-9_]*)*$", name):
            raise HSErr(f"bad module name '{name}'", ln)
        hspath = [d for d in _os.environ.get("HSPATH", "").split(":") if d]
        rel = name.replace(".", "/")
        for d in [from_dir] + hspath + [_os.getcwd()]:
            if not d:
                continue
            p = _os.path.abspath(_os.path.join(d, rel + ".holy")) if _os.path.isfile(_os.path.join(d, rel + ".holy")) else _os.path.abspath(_os.path.join(d, rel + ".hs"))
            if _os.path.isfile(p):
                return p
        raise HSErr(f"cannot find module '{name}'", ln)

    def _load_all(self):
        # depth-first over import instrs (top module first): resolve
        # files parent-first like ensure_prefixes, build each module's IR
        # with a dotted prefix, merge funcs. A module on the active
        # chain re-entered -> circular import (compile error, x64gen).
        import os as _os
        self.pending = []
        self._moddir = {"": self.prog_dir}
        self._seen = {""}
        self.mod_entries = {"": self.irmod["entry"]}
        self.allfuncs.update(self.irmod["funcs"])
        self.allorder.extend(self.irmod["order"])
        for key in self.irmod["order"]:
            self.funcmod[key] = ""
        self._load_mod_body("", self.irmod, [])

    def _json_used(self):
        # textual scan like x64gen uses_json: any call whose callee temp
        # comes from a `load json_*` (shadowing ignored, also like x64gen
        # — the helper merely gets compiled in unused).
        for key in self.allorder:
            fdef = self.allfuncs[key]
            loads = {}
            for b in fdef["blocks"]:
                for ins in b["instrs"]:
                    if ins["op"] == "load" and ins.get("dest"):
                        loads[ins["dest"]] = ins["name"]
            for b in fdef["blocks"]:
                for ins in b["instrs"]:
                    if ins["op"] == "call" and \
                            loads.get(ins["fn"]) in GenIR.JSON_CALLS:
                        return True
        return False

    def _load_json_if_needed(self):
        # compile runtime/json.holy through the IR like an implicit import
        # (x64gen does the same from AST). Entries become normal merged
        # funcs; calls route through the wrapper below.
        import os as _os
        if not self._json_used():
            self.js_entries = {}
            return
        path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                             "runtime", "json.holy")
        try:
            with open(path, encoding="utf-8") as f:
                src = f.read()
        except OSError as e:
            raise HSErr(f"cannot read {path}: {e.strerror or e}", 1)
        import ir as _IR
        interp.reset_parse_state()
        sub = _IR.build_module(interp.parse_program(src), "<json>.")
        _IR.verify_module(sub)
        self.allfuncs.update(sub["funcs"])
        self.allorder.extend(sub["order"])
        for k in sub["order"]:
            self.funcmod[k] = "<json>"
        self.mod_entries["<json>"] = sub["entry"]
        self.modtab["<json>"] = {"name": "<json>", "shell": False,
                                 "submods": {}, "imports": {},
                                 "irmod": sub,
                                 "dir": _os.path.dirname(path),
                                 "pfx": "<json>."}
        self._moddir["<json>"] = _os.path.dirname(path)
        self.js_entries = {}
        for k in sub["order"]:
            d = sub["funcs"][k]["dispname"]
            if d in ("js_decode", "js_encode", "u8_decode"):
                self.js_entries[d] = k

    def _load_mod_body(self, mpref, m, active):
        for key in m["order"]:
            for b in m["funcs"][key]["blocks"]:
                for ins in b["instrs"]:
                    if ins["op"] != "import":
                        continue
                    _top, chain = self._resolve_import(
                        ins["name"], self._moddir[mpref], ins["line"],
                        active, mpref, key)
                    ins["_chain"] = chain

    def _resolve_import(self, name, from_dir, ln, active, mpref, funckey):
        parts = name.split(".")
        chain = []
        parent = None
        for i, part in enumerate(parts):
            dotted = ".".join(parts[:i + 1])
            last = (i == len(parts) - 1)
            try:
                path = self._find_module(dotted, from_dir, ln)
                is_shell = False
            except HSErr as e:
                if last or f"cannot find module '{dotted}'" not in str(e):
                    raise
                path = None
                is_shell = True
            if dotted in active:
                raise HSErr(f"circular import '{dotted}'", ln)
            if dotted not in self.modtab:
                rec = {"name": dotted, "shell": is_shell, "submods": {},
                       "imports": {}, "irmod": None, "dir": None, "pfx": ""}
                self.modtab[dotted] = rec
            else:
                rec = self.modtab[dotted]
            if parent is not None:
                parent.setdefault("submods", {})[part] = rec
            parent = rec
            if not is_shell:
                chain.append(rec)
                if rec["irmod"] is None:
                    import os as _os
                    with open(path, encoding="utf-8") as f:
                        src = f.read()
                    try:
                        if not self.freestanding:
                            interp.reset_parse_state()
                        prog = interp.parse_program(src, False, path)
                    except HSErr as e:
                        raise HSErr(f"in module '{dotted}': {e.msg}",
                                    e.line)
                    import ir as _IR
                    sub = _IR.build_module(prog, dotted + ".")
                    _IR.verify_module(sub)
                    rec["irmod"] = sub
                    rec["dir"] = _os.path.dirname(path)
                    rec["pfx"] = dotted + "."
                    self._moddir[dotted] = _os.path.dirname(path)
                    self.mod_entries[dotted] = sub["entry"]
                    self.allfuncs.update(sub["funcs"])
                    self.allorder.extend(sub["order"])
                    for k in sub["order"]:
                        self.funcmod[k] = dotted
                    try:
                        self._load_mod_body(dotted, sub, active + [dotted])
                    except HSErr as e:
                        raise HSErr(f"in module '{dotted}': {e.msg}",
                                    e.line)
        topmod = self.modtab.get(parts[0])
        if topmod is None:
            topmod = next(m for m in chain if m["name"] == parts[0])
        top = parts[0]
        self.pending.append((funckey, top, name, chain, ln, mpref,
                             self.modtab[parts[0]]))
        return topmod, chain

    def _note_imports(self):
        # "already defined" check + alias/import maps (x64gen collect).
        # Runs after frames exist (needs locals/params).
        for funckey, top, name, chain, ln, mpref, topmod in self.pending:
            fr = self.frames.get(funckey)
            if fr is not None:
                if top in fr.get("params", []) or \
                        top in fr.get("locals", set()):
                    raise HSErr(f"cannot import '{name}': '{top}' is "
                                "already defined", ln)
                fr.setdefault("imports", []).append((name, chain))
                fr.setdefault("aliases", {})[top] = topmod
            if mpref:
                self.modtab[mpref].setdefault("imports", {})[top] = topmod

    JSON_CALLS = {"json_parse", "json_str", "json_load", "json_save",
                  "utf8_decode"}
    INT_BINOPS = {"+", "-", "*", "%", "<<", ">>", "&", "|", "^"}

    def _plan(self):
        self._load_all()
        self._load_json_if_needed()
        # exception runtime is needed when any function uses try/raise
        self.exc_used = False
        for key in self.allorder:
            for b in self.allfuncs[key]["blocks"]:
                for ins in b["instrs"]:
                    if ins["op"] in ("try_push", "reraise"):
                        self.exc_used = True
                tm = b["term"]
                if tm["term"] == "raise":
                    self.exc_used = True
        # per-module globals: stored names in each module's entry func.
        self.mod_globals = {}
        self.global_raw = set()
        self.global_utypes = {}
        for mpref, ekey in self.mod_entries.items():
            names = set()
            for b in self.allfuncs[ekey]["blocks"]:
                for ins in b["instrs"]:
                    if ins["op"] in ("stvar", "stglobal"):
                        names.add(ins["name"])
                    if ins["op"] == "sdecl":
                        self.global_raw.add((mpref, ins["name"]))
                        self.global_utypes[(mpref, ins["name"])] = \
                            ins["utype"]
            self.mod_globals[mpref] = names
        self.mglob = self.mod_globals.get("", set())
        self.rawlabel = {}
        for i, key in enumerate(self.allorder):
            self.flabel[key] = f"hsIR_{i}"
            self.rawlabel[key] = f"hsIRraw_{i}"
            mpref = self.funcmod.get(key, "")
            is_entry = (key == self.mod_entries.get(mpref))
            self.frames[key] = self._plan_func(
                key, self.allfuncs[key], mpref, is_entry)
        # definer links for closure chains (child -> func with the mkfunc)
        parents = {}
        for key in self.allorder:
            for b in self.allfuncs[key]["blocks"]:
                for ins in b["instrs"]:
                    if ins["op"] == "mkfunc":
                        parents[ins["func"]] = key
        self.parents = parents
        usage = {}
        for key in self.allorder:
            fdef = self.allfuncs[key]
            for b in fdef["blocks"]:
                for ins in b["instrs"]:
                    if ins["op"] in ("load", "stvar", "stglobal", "sload",
                                     "svarptr", "sset", "unbind", "attr",
                                     "setattr") and \
                            ins.get("name") is not None:
                        usage.setdefault(ins["name"], set()).add(key)
        self._name_usage = usage
        for key in self.allorder:
            fr = self.frames[key]
            fr["ivars"] = self._compute_ivars(key, self.allfuncs[key],
                                              fr["is_entry"])
        self._compute_rawabi()
        self._note_imports()
        for key in self.allorder:
            self._plan_res(key)

    def _classify(self, key, name):
        # where does `load name` inside func key resolve? mirrors the
        # x64gen var_get precedence (locals/params/caps first, builtins
        # only when nothing binds, auto-global last) so user shadowing
        # (even of a builtin like `float = 5`) keeps working.
        fr = self.frames[key]
        if name in fr["pmap"] or name in fr["locals"]:
            return "bound"
        seen = set()
        p = self.parents.get(key)
        while p is not None and p not in seen:
            seen.add(p)
            pf = self.frames[p]
            if name in pf["pmap"] or name in pf["locals"] or \
                    name in pf.get("rawnames", ()):
                return "cap"
            p = self.parents.get(p)
        if name in self.mod_globals.get(fr["mod"], set()):
            return "global"
        if name in Gen.BI_VALUES:
            return "builtin"
        if name in NOT_A_VALUE or (self.freestanding and name in KERNEL_BUILTINS):
            return "novalue"
        return "auto"

    def _plan_res(self, key):
        fdef = self.allfuncs[key]
        fr = self.frames[key]
        loads = set()
        for b in fdef["blocks"]:
            for ins in b["instrs"]:
                if ins["op"] == "load":
                    loads.add(ins["name"])
        res = {}
        caps = set()
        for nm in loads:
            k = self._classify(key, nm)
            res[nm] = k
            if k == "cap":
                caps.add(nm)
        fr["res"] = res
        fr["caps"] = sorted(caps)
        # inline-only builtins (float: no value form in x64), direct
        # calls of inlinable builtins (exact error lines), json_* calls
        # (routed to the helper entries), and the json-only type_name
        # hook: a loaded temp that is unshadowed and feeds call-fn
        # positions exclusively gets a dummy value at the load; any other
        # use raises "not a value".
        for b in fdef["blocks"]:
            for ins in b["instrs"]:
                if ins["op"] == "load" and (ins["name"] in INLINE_ONLY | \
                        INLINE_DIRECT | GenIR.JSON_CALLS or
                        (self.freestanding and ins["name"] in KERNEL_BUILTINS | RAW_KERNEL_BUILTINS) or
                        (ins["name"] == "type_name" and
                         fr.get("mod") == "<json>")) and \
                        (res.get(ins["name"]) in ("novalue", "builtin", "auto") or
                         (self.freestanding and ins["name"] in KERNEL_BUILTINS and
                          ins["name"] in self.mod_globals.get(fr["mod"], set()))):
                    ds = ins["dest"]
                    # Do not turn text-builtin arity errors into build errors.
                    # A load used by any invalid-count call must keep its value.
                    text_arity_ok = True
                    if ins["name"] in ("split", "find", "join"):
                        for callblock in fdef["blocks"]:
                            for callins in callblock["instrs"]:
                                if callins["op"] == "call" and callins["fn"] == ds:
                                    argc = len(callins["args"])
                                    if argc != 2 and (ins["name"] != "split" or argc != 1):
                                        text_arity_ok = False
                    if text_arity_ok and fr["uses"].get(ds, []) and \
                            all(u == ("call", "fn") for u in fr["uses"][ds]):
                        fr["floattemps"].add(ds)
        # import-alias loads feeding chain positions exclusively (attr
        # obj / print arg resolving to a module / setattr obj / alias-copy
        # stores) are dead: every consumer resolves statically, so emit
        # nothing. Any other use raises first-class via _load.
        chain_roles = {("attr", "obj"), ("print", "arg"),
                       ("setattr", "obj"), ("stvar", "src"),
                       ("stglobal", "src")}
        dead = set()
        for b in fdef["blocks"]:
            for ins in b["instrs"]:
                if ins["op"] == "load" and \
                        self._alias_visible(fr, ins["name"]) is not None and \
                        fr["uses"].get(ins["dest"], []) and \
                        all(u in chain_roles for u in
                            fr["uses"][ins["dest"]]):
                    dead.add(ins["dest"])
        fr["deadloads"] = dead

    def _plan_func(self, key, fdef, modpfx, is_entry):
        params = list(fdef["params"])
        pmap = {p: 24 + 8 * i for i, p in enumerate(params)}
        stored = set()
        rawnames = set()
        utypes = {}
        temps = []
        prov = {}
        uses = {}
        def _use(t, role):
            uses.setdefault(t, []).append(role)
        for b in fdef["blocks"]:
            for ins in b["instrs"]:
                d = ins.get("dest")
                if d is not None and d not in temps:
                    temps.append(d)
                if ins["op"] == "load":
                    prov[d] = ("load", ins["name"])
                elif ins["op"] == "attr":
                    prov[d] = ("attr", ins["obj"], ins["name"])
                    _use(ins["obj"], ("attr", "obj"))
                elif ins["op"] == "setattr":
                    _use(ins["obj"], ("setattr", "obj"))
                    _use(ins["val"], ("setattr", "val"))
                elif ins["op"] == "call":
                    _use(ins["fn"], ("call", "fn"))
                    for x in ins["args"]:
                        _use(x, ("call", "arg"))
                elif ins["op"] == "print":
                    for x in ins["args"]:
                        _use(x, ("print", "arg"))
                elif ins["op"] == "bin":
                    _use(ins["l"], ("bin", "l"))
                    _use(ins["r"], ("bin", "r"))
                elif ins["op"] == "un":
                    _use(ins["v"], ("un", "v"))
                elif ins["op"] == "index":
                    _use(ins["obj"], ("index", "obj"))
                    _use(ins["idx"], ("index", "idx"))
                elif ins["op"] == "slice":
                    _use(ins["obj"], ("slice", "obj"))
                    for k in ("start", "stop"):
                        if ins[k] is not None:
                            _use(ins[k], ("slice", k))
                elif ins["op"] == "setindex":
                    for k in ("obj", "idx", "val"):
                        _use(ins[k], ("setindex", k))
                elif ins["op"] == "iterseq":
                    _use(ins["src"], ("iterseq", "src"))
                elif ins["op"] == "contract":
                    _use(ins["cond"], ("contract", "cond"))
                    for x in ins["vals"]:
                        _use(x, ("contract", "val"))
                elif ins["op"] in ("stvar", "stglobal"):
                    _use(ins["src"], (ins["op"], "src"))
                elif ins["op"] == "build_list":
                    for x in ins["items"]:
                        _use(x, ("build_list", "items"))
                elif ins["op"] == "build_dict":
                    for k, v in ins["pairs"]:
                        _use(k, ("build_dict", "key"))
                        _use(v, ("build_dict", "val"))
                elif ins["op"] == "phi":
                    for _al, at in ins["arms"]:
                        _use(at, ("phi", "arm"))
                if ins["op"] == "stvar" and not is_entry:
                    stored.add(ins["name"])
                if ins["op"] == "sdecl" and not is_entry:
                    rawnames.add(ins["name"])
                    utypes[ins["name"]] = ins["utype"]
        slots = {}
        n = [0]

        def take():
            n[0] += 1
            return -8 * n[0]

        definstr = {}
        for b in fdef["blocks"]:
            for ins in b["instrs"]:
                if ins.get("dest") is not None:
                    definstr[ins["dest"]] = ins
        # duplicate static declarations fail at build, like x64gen's
        # collect (order-sensitive: a later sdecl of a bound name
        # errors; sdecl-then-set is fine).
        bound = set(params)
        for b in fdef["blocks"]:
            for ins in b["instrs"]:
                if ins["op"] == "stvar":
                    bound.add(ins["name"])
                elif ins["op"] == "import":
                    bound.add(ins["name"].split(".")[0])
                elif ins["op"] == "sdecl":
                    if ins["name"] in bound:
                        raise HSErr(f"'{ins['name']}' already defined in "
                                    "this scope", ins["line"])
                    bound.add(ins["name"])
        for t in temps:
            slots[t] = take()
        for nm in sorted(stored):
            slots[nm] = take()
        for nm in sorted(rawnames):
            if nm not in slots:
                slots[nm] = take()
        if fdef.get("xname"):
            slots["%cline"] = take()   # ffi: the caller's line (rsi at entry)
        return {"key": key, "params": params, "pmap": pmap,
                "locals": stored, "slots": slots, "nloc": n[0],
                "rawnames": rawnames, "utypes": utypes,
                "caps": [], "res": {}, "prov": prov, "uses": uses,
                "definstr": definstr,
                "floattemps": set(), "mod": modpfx, "is_entry": is_entry}

    def _captured_names(self):
        c = getattr(self, "_capnames", None)
        if c is not None:
            return c
        c = set()
        for key in self.allorder:
            fdef = self.allfuncs[key]
            for b in fdef["blocks"]:
                for ins in b["instrs"]:
                    if ins["op"] == "load" and \
                            self._classify(key, ins["name"]) == "cap":
                        c.add(ins["name"])
        self._capnames = c
        return c

    def _var_uses_elsewhere(self, key, name):
        return any(k2 != key
                   for k2 in self._name_usage.get(name, ()))

    def _ivar_bound_safe(self, fdef):
        """name -> True when every execution reaching a load of the name
        has passed an stvar of it.  The raw int-slot optimization (ivars)
        reads slots without the UNBOUND check, so a name reachable by an
        unstored path would leak the raw UNBOUND fill (or skip interp's
        `unknown variable` raise); such names must stay on the tagged,
        checked path.

        Method: pollution reachability.  polluted[b] means block b can be
        entered without any stvar of the name having executed; entry is
        polluted and pollution flows through blocks that store nothing.
        A load (block b, position j) is unsafe when b is polluted and b
        has no store before j.  Functions containing try_push are excluded
        outright: exception edges are not part of the block CFG, so store
        ordering across a raising call is not analyzable here."""
        blocks = fdef["blocks"]
        idx = {b["label"]: i for i, b in enumerate(blocks)}
        n = len(blocks)
        succ = [[] for _ in range(n)]
        stores = {}
        loads = {}
        has_exc = False
        for i, b in enumerate(blocks):
            tm = b["term"]
            if tm is not None:
                kind = tm["term"]
                if kind == "jmp":
                    succ[i].append(idx[tm["to"]])
                elif kind == "br":
                    succ[i].append(idx[tm["then"]])
                    succ[i].append(idx[tm["els"]])
            for j, ins in enumerate(b["instrs"]):
                if ins["op"] == "try_push":
                    has_exc = True
                nm = ins.get("name")
                if nm is None:
                    continue
                if ins["op"] == "stvar":
                    stores.setdefault(nm, []).append((i, j))
                elif ins["op"] == "load":
                    loads.setdefault(nm, []).append((i, j))
        if has_exc:
            return {nm: False for nm in loads}
        entry = idx[fdef["entry"]]
        safe = {}
        for nm, ld in loads.items():
            st = stores.get(nm, [])
            firstpos = {}
            for (s, k) in st:
                if s not in firstpos or k < firstpos[s]:
                    firstpos[s] = k
            polluted = [False] * n
            polluted[entry] = True
            queue = [entry]
            qi = 0
            while qi < len(queue):
                b = queue[qi]
                qi = qi + 1
                if b in firstpos:
                    continue
                for s in succ[b]:
                    if not polluted[s]:
                        polluted[s] = True
                        queue.append(s)
            ok = True
            for (b, j) in ld:
                if polluted[b] and not (b in firstpos and firstpos[b] < j):
                    ok = False
                    break
            safe[nm] = ok
        return safe

    def _compute_ivars(self, key, fdef, is_entry):
        cand = set()
        bad = self._captured_names()
        for b in fdef["blocks"]:
            for ins in b["instrs"]:
                if ins["op"] == "stvar":
                    cand.add(ins["name"])
                elif ins["op"] in ("sdecl", "sset", "svarptr", "unbind",
                                   "stglobal", "attr", "setattr") and \
                            ins.get("name") is not None:
                    bad.add(ins["name"])
                elif ins["op"] == "sload" and ins.get("name") is not None:
                    bad.add(ins["name"])
        params = set(fdef["params"])
        bsafe = self._ivar_bound_safe(fdef)
        out = set()
        for v in sorted(cand):
            if v in params or v in bad:
                continue
            if self._var_uses_elsewhere(key, v):
                continue
            if not bsafe.get(v, True):
                continue
            out.add(v)
        return out

    def _rawabi_fnmap(self):
        # (module, display name) -> key for every plain module-level
        # function (not an entry thunk, not a nested closure).  A name
        # defined twice in one module is unusable for direct calls.
        fnmap = {}
        dup = set()
        for key in self.allorder:
            if key == "<main>":
                continue
            fr = self.frames[key]
            if fr.get("is_entry"):
                continue
            pk = self.parents.get(key)
            if pk is not None and not self.frames[pk].get("is_entry"):
                continue
            fdef = self.allfuncs[key]
            mk = (self.funcmod.get(key, ""), fdef["dispname"])
            if mk in fnmap:
                dup.add(mk)
            fnmap[mk] = key
        for mk in sorted(dup):
            del fnmap[mk]
        return fnmap

    def _rawabi_badnames(self):
        # Names whose global binding may change (or vanish) anywhere in
        # the program; a raw-ABI callee must be reached only when its
        # name provably still denotes the def.  The entry thunk writes
        # each global once to initialise it - a second write rebinds.
        bad = set()
        for key in self.allorder:
            fr = self.frames[key]
            ent = fr.get("is_entry")
            counts = {}
            for b in self.allfuncs[key]["blocks"]:
                for ins in b["instrs"]:
                    op = ins["op"]
                    nm = ins.get("name")
                    if nm is None:
                        continue
                    if op in ("setattr", "unbind"):
                        bad.add(nm)
                    elif op in ("stvar", "stglobal"):
                        if ent:
                            counts[nm] = counts.get(nm, 0) + 1
                        elif op == "stglobal":
                            bad.add(nm)
            for nm, n in counts.items():
                if n > 1:
                    bad.add(nm)
        return bad

    def _rawabi_target(self, key, fr, ins, fnmap, rawabi):
        # direct same-module call of a raw-ABI candidate?
        p = fr["prov"].get(ins["fn"])
        if p is None or p[0] != "load":
            return None
        nm = p[1]
        gk = fnmap.get((self.funcmod.get(key, ""), nm))
        if gk is None or gk not in rawabi:
            return None
        if len(ins["args"]) != len(self.allfuncs[gk]["params"]):
            return None
        # the caller must be module-level so a "cap" resolution denotes
        # the module global captured by the entry thunk, not a local of
        # some intermediate function
        pk = self.parents.get(key)
        if pk is not None and not self.frames[pk].get("is_entry"):
            return None
        if self._classify(key, nm) in ("global", "auto", "cap"):
            return gk
        return None

    def _rawabi_qualify(self, key, fdef):
        # shape conditions for a raw-ABI body: every return value raw,
        # every store into a parameter from a raw temp, and no static
        # (address-taken) use of a parameter.  The raw body has no fn
        # object (r15), so it cannot materialise captured cells: a cap
        # load is allowed only when every use is a raw direct call
        # (skipped at emission), and nested defs (mkfunc) are out.
        fr = self.frames[key]
        ir = fr.get("iraw_r", set())
        rawcalls = fr.get("rawcalls_r", {})
        pset = set(fdef["params"])
        rawskips = set()
        for b in fdef["blocks"]:
            tm = b["term"]
            if tm is not None and tm["term"] == "ret":
                if tm["val"] is None or tm["val"] not in ir:
                    return False
            for ins in b["instrs"]:
                if ins["op"] == "mkfunc":
                    return False
                if ins["op"] == "stvar" and ins["name"] in pset and \
                        ins["src"] not in ir:
                    return False
                if ins["op"] in ("sload", "sset", "svarptr", "unbind") \
                        and ins.get("name") is not None and \
                        ins["name"] in pset:
                    return False
                if ins["op"] == "load" and \
                        self._classify(key, ins["name"]) == "cap":
                    uses = fr["uses"].get(ins["dest"], [])
                    if not uses or not all(u == ("call", "fn")
                                           for u in uses):
                        return False
                    okc = True
                    for b2 in fdef["blocks"]:
                        for ins2 in b2["instrs"]:
                            if ins2["op"] == "call" and \
                                    ins2["fn"] == ins["dest"] and \
                                    ins2["dest"] not in rawcalls:
                                okc = False
                    if not okc:
                        return False
                    rawskips.add(ins["dest"])
        fr["rawskips"] = rawskips
        return True

    def _compute_rawabi(self):
        # Greatest fixpoint: functions that can carry an additional
        # raw-ABI body (params and results as untagged machine ints).
        # The tagged body is always emitted too; only provable direct
        # call sites use the raw entry.
        fnmap = self._rawabi_fnmap()
        badn = self._rawabi_badnames()
        cand = set()
        if self.freestanding:
            # kernel path: raw-ABI dual emission not validated there yet
            fnmap = {}
        for mk, key in fnmap.items():
            if self.allfuncs[key]["dispname"] not in badn:
                cand.add(key)
        while True:
            for key in self.allorder:
                f = self.frames[key]
                iv0 = self._compute_ivars(key, self.allfuncs[key],
                                          f["is_entry"])
                iraw, ivars, rawcalls = self._compute_iraw(
                    key, self.allfuncs[key], iv0, cand, fnmap, False)
                f["iraw"] = iraw
                f["ivars"] = ivars
                f["rawcalls"] = rawcalls
                if key in cand:
                    iraw_r, ivars_r, rawcalls_r = self._compute_iraw(
                        key, self.allfuncs[key], iv0, cand, fnmap, True)
                    f["iraw_r"] = iraw_r
                    f["ivars_r"] = ivars_r
                    f["rawcalls_r"] = rawcalls_r
                else:
                    f["iraw_r"] = iraw
                    f["ivars_r"] = ivars
                    f["rawcalls_r"] = rawcalls
            newc = set()
            for key in sorted(cand):
                if self._rawabi_qualify(key, self.allfuncs[key]):
                    newc.add(key)
            if len(newc) == len(cand):
                break
            cand = newc
        self.rawabi = cand
        self._rawabi_fnmap = fnmap

    def _compute_iraw(self, key, fdef, ivars, rawabi, fnmap, selfraw):
        fr = self.frames[key]
        pset = set(fdef["params"])
        iraw = set()
        rawcalls = {}
        definstr = {}
        stvar_srcs = {}
        for b in fdef["blocks"]:
            for ins in b["instrs"]:
                if ins["op"] == "stvar":
                    stvar_srcs.setdefault(ins["name"], []).append(ins["src"])
                if ins.get("dest") is not None:
                    definstr[ins["dest"]] = ins
                    if ins["op"] == "const" and type(ins["val"]) is int and \
                            -(1 << 61) <= ins["val"] < (1 << 61):
                        iraw.add(ins["dest"])
                    elif ins["op"] == "bin" and \
                            ins["binop"] in GenIR.INT_BINOPS:
                        iraw.add(ins["dest"])
                    elif ins["op"] == "un" and \
                            ins["unop"] in ("neg", "unot"):
                        iraw.add(ins["dest"])
                    elif ins["op"] == "phi":
                        iraw.add(ins["dest"])
                    elif ins["op"] == "load" and ins["name"] in ivars:
                        iraw.add(ins["dest"])
                    elif ins["op"] == "load" and selfraw and \
                            ins["name"] in pset:
                        iraw.add(ins["dest"])
                    elif ins["op"] == "call":
                        gk = self._rawabi_target(key, fr, ins, fnmap,
                                                 rawabi)
                        if gk is not None:
                            iraw.add(ins["dest"])
                            rawcalls[ins["dest"]] = gk
        changed = True
        while changed:
            keepv = set()
            for v in sorted(ivars):
                if all(s in iraw for s in stvar_srcs.get(v, [])):
                    keepv.add(v)
            keep = set()
            for d in sorted(iraw):
                ins = definstr[d]
                if ins["op"] == "bin":
                    ok = ins["l"] in iraw and ins["r"] in iraw
                elif ins["op"] == "un":
                    ok = ins["v"] in iraw
                elif ins["op"] == "phi":
                    ok = all(a[1] in iraw for a in ins["arms"])
                elif ins["op"] == "load":
                    ok = ins["name"] in keepv or \
                        (selfraw and ins["name"] in pset)
                elif ins["op"] == "call":
                    gk = rawcalls.get(d)
                    ok = gk is not None and \
                        all(a in iraw for a in ins["args"])
                else:
                    ok = True
                if ok:
                    keep.add(d)
            changed = len(keep) != len(iraw) or len(keepv) != len(ivars)
            iraw = keep
            ivars = keepv
        return iraw, ivars, rawcalls

    def _raw_load(self, fr, ref):
        self.a.mov_rm("rax", "rbp", fr["slots"][ref])

    # ----- operands -----

    def _load(self, fr, ref, ln):
        """rax = temp or name. Returns the resolution kind for names
        (temps report "temp") so callers can special-case builtins."""
        a = self.a
        if ref.startswith("%"):
            if ref in fr.get("phantoms", {}):
                raise HSErr(f"module '{fr['phantoms'][ref]}' is not a "
                            "first-class value in x64 subset (use "
                            "mod.attr)", ln)
            a.mov_rm("rax", "rbp", fr["slots"][ref])
            ir = fr.get("iraw")
            if ir is not None and ref in ir:
                self.tag_box()
            return "temp"
        m = self._alias_visible(fr, ref)
        if m is not None:
            raise HSErr(f"module '{m['name']}' is not a first-class "
                        "value in x64 subset (use mod.attr)", ln)
        kind = fr["res"].get(ref)
        if kind is None:
            # names only ever read through sload/captures (never a
            # plain load) miss the plan-time map; classify lazily.
            kind = self._classify(fr["key"], ref)
            fr["res"][ref] = kind
        if kind == "bound":
            if ref in fr["pmap"]:
                a.mov_rm("rax", "rbp", fr["pmap"][ref])
                if getattr(self, "_rawabi_emit", False):
                    self.tag_box()
                return "bound"
            a.mov_rm("rax", "rbp", fr["slots"][ref])
            if ref in fr.get("rawnames", ()):
                self.tag_box()
            else:
                self.check_bound(ref, ln)
            return "bound"
        if kind == "cap":
            a.mov_rm("rax", "r15", 8 * fr["caps"].index(ref))
            return "bound"
        if kind == "builtin":
            self.ev_builtin_value(ref)
            return "builtin:" + ref
        if kind == "novalue":
            raise HSErr(f"builtin '{ref}' is not a value (call it)", ln)
        lab = self._glabel(ref, fr["mod"])
        a.lea_rip("rax", lab)
        a.mov_rm("rax", "rax", 0)
        if (fr["mod"], ref) in self.global_raw:
            self.tag_box()
        else:
            self.check_bound(ref, ln)
        return "bound"

    def _store(self, fr, name, ln):
        """rax -> variable slot (params/locals/caps) or module global."""
        a = self.a
        if not fr["is_entry"]:
            if name in fr["pmap"]:
                a.mov_mr("rbp", "rax", fr["pmap"][name])
                return
            if name in fr["locals"] or name in fr["rawnames"]:
                a.mov_mr("rbp", "rax", fr["slots"][name])
                return
            if name in fr["caps"]:
                a.mov_mr("r15", "rax", 8 * fr["caps"].index(name))
                return
        lab = self._glabel(name, fr["mod"])
        a.lea_rip("rcx", lab)
        a.mov_mr("rcx", "rax", 0)

    # ----- instructions (result convention: rax) -----

    def _const(self, v, ln):
        a = self.a
        if v is True:
            a.mov_ri64("rax", Gen.HS_TRUE)
        elif v is False:
            a.mov_ri64("rax", Gen.HS_FALSE)
        elif v is None:
            a.mov_ri64("rax", Gen.HS_NULL)
        elif isinstance(v, float) and self.freestanding:
            a.mov_ri64("rdi", _st.unpack("<Q", _st.pack("<d", v))[0])
            a.call("x_float_new")
        elif isinstance(v, float):
            a.lea_rip("rax", self.sfloat(
                _st.unpack("<Q", _st.pack("<d", v))[0]))
        elif isinstance(v, int):
            a.mov_ri64("rax", self.tag_int(v))
        elif isinstance(v, str) and self.freestanding:
            a.lea_rip("rdi", self.rstr(v))
            a.mov_ri32("rsi", len(v.encode()))
            a.call("x_str_at")
        elif isinstance(v, str):
            a.lea_rip("rax", self.sstr(v))
        else:
            raise HSErr("IR: bad const value", ln)

    def _ibin(self, op, ln):
        a = self.a
        if op == "+":
            a.add_rr("rax", "rcx")
            self.trunc62()
        elif op == "-":
            a.sub_rr("rax", "rcx")
            self.trunc62()
        elif op == "*":
            a.imul_rr("rax", "rcx")
            if self.checked_int():
                a.jcc("o", "int_ovf")
            self.trunc62()
        elif op == "%":
            a.push_r("rdx")
            a.test_rr("rcx", "rcx")
            lab_dz = self.new_tmp("dz")
            a.jcc("ne", lab_dz)
            self.raise_static("division by zero", ln)
            a.label(lab_dz)
            a.cqo()
            a.idiv_r("rcx")
            a.mov_rr("rax", "rdx")
            a.test_rr("rax", "rax")
            lab_rmok = self.new_tmp("rm")
            a.jcc("e", lab_rmok)
            a.mov_rr("r10", "rax")
            a.xor_rr("r10", "rcx")
            a.sar_ri8("r10", 63)
            a.test_rr("r10", "r10")
            a.jcc("e", lab_rmok)
            a.add_rr("rax", "rcx")
            a.label(lab_rmok)
            a.pop_r("rdx")
        elif op in ("<<", ">>"):
            lab_sh = self.new_tmp("be")
            lab_bad = self.new_tmp("be")
            a.cmp_ri32("rcx", 63)
            a.jcc("le", lab_sh)
            a.jmp(lab_bad)
            a.label(lab_sh)
            a.test_rr("rcx", "rcx")
            a.jcc("s", lab_bad)
            lab_end = self.new_tmp("be")
            if op == "<<":
                a.shl_cl("rax")
                self.trunc62()
            else:
                a.sar_cl("rax")
            a.jmp(lab_end)
            a.label(lab_bad)
            a.mov_rr("rdi", "rcx")
            a.mov_ri32("rsi", ln)
            a.jmp("hs_shift_err")
            a.label(lab_end)
        elif op == "&":
            a.and_rr("rax", "rcx")
        elif op == "|":
            a.or_rr("rax", "rcx")
        else:
            a.xor_rr("rax", "rcx")

    def _bin(self, fr, op, l, r, ln):
        a = self.a
        ir = fr.get("iraw")
        if ir is not None and l in ir and r in ir and op != "/":
            self._raw_load(fr, l)
            a.push_r("rax")
            self._raw_load(fr, r)
            a.mov_rr("rcx", "rax")
            a.pop_r("rax")
            if op in GenIR.INT_BINOPS:
                self._ibin(op, ln)
                return
            if op in ("<", ">", "<=", ">="):
                a.cmp_rr("rax", "rcx")
                a.setcc_al({"<": "l", ">": "g", "<=": "le", ">=": "ge"}[op])
                self.box_bool_al()
                return
            if op in ("==", "!="):
                a.cmp_rr("rax", "rcx")
                a.setcc_al("e")
                self.box_bool_al()
                if op == "!=":
                    a.xor_rax_8()
                return
        self._load(fr, l, ln)
        a.push_r("rax")
        self._load(fr, r, ln)
        a.mov_rr("rcx", "rax")
        a.pop_r("rax")  # rax = l, rcx = r (both tagged)
        if op == "+":
            self.emit_add(ln)
            return
        if op in ("==", "!="):
            lab_eq_ne, lab_eq_slow, lab_eq_done, lab_eq_noteq = (
                self.new_tmp("eqf"), self.new_tmp("eqf"), self.new_tmp("eqf"),
                self.new_tmp("eqf"))
            # Fast paths before the generic helper:
            #  - identical immediate words are equal; identical heap
            #    pointers must still go through x_eq (NaN != NaN even
            #    for the same boxed Float)
            #  - Str/Str compares inline: len, then repe cmpsb
            a.cmp_rr("rax", "rcx")
            a.jcc("ne", lab_eq_ne)
            a.mov_rr("r11", "rax")
            a.and_ri32("r11", 3)
            a.jcc("e", lab_eq_slow)
            a.mov_ri32("rax", 1)
            a.jmp(lab_eq_done)
            a.label(lab_eq_ne)
            a.mov_rr("r11", "rax")
            a.and_ri32("r11", 3)
            a.jcc("ne", lab_eq_slow)
            a.mov_rm("r11", "rax", 0)
            a.cmp_ri32("r11", Gen.K_STR)
            a.jcc("ne", lab_eq_slow)
            a.mov_rr("r11", "rcx")
            a.and_ri32("r11", 3)
            a.jcc("ne", lab_eq_slow)
            a.mov_rm("r11", "rcx", 0)
            a.cmp_ri32("r11", Gen.K_STR)
            a.jcc("ne", lab_eq_slow)
            a.mov_rm("rdx", "rax", 8)
            a.mov_rm("r11", "rcx", 8)
            a.cmp_rr("rdx", "r11")
            a.jcc("ne", lab_eq_noteq)
            a.lea_m("rdi", "rax", 16)
            a.lea_m("rsi", "rcx", 16)
            a.mov_rr("rcx", "rdx")
            a.repe_cmpsb()
            a.setcc_al("e")
            a.jmp(lab_eq_done)
            a.label(lab_eq_noteq)
            a.xor_rr("rax", "rax")
            a.jmp(lab_eq_done)
            a.label(lab_eq_slow)
            a.mov_rr("rdi", "rax")
            a.mov_rr("rsi", "rcx")
            a.call("x_eq")
            a.label(lab_eq_done)
            self.box_bool_al()
            if op == "!=":
                a.xor_rax_8()
            return

        if op in ("<", ">", "<=", ">="):
            lab_ii, lab_iidone = self.new_tmp("ii"), self.new_tmp("ii")
            # Int/Int compares inline, before the float/str dispatch below
            a.mov_rr("r11", "rax")
            a.and_ri32("r11", 3)
            a.cmp_ri32("r11", Gen.TAG_INT)
            a.jcc("ne", lab_ii)
            a.mov_rr("r11", "rcx")
            a.and_ri32("r11", 3)
            a.cmp_ri32("r11", Gen.TAG_INT)
            a.jcc("ne", lab_ii)
            a.cmp_rr("rax", "rcx")
            a.setcc_al({"<": "l", ">": "g", "<=": "le", ">=": "ge"}[op])
            self.box_bool_al()
            a.jmp(lab_iidone)
            a.label(lab_ii)
            lab_cmpno, lab_cmperr, lab_cmpok = (self.new_tmp("co"),
                                               self.new_tmp("co"),
                                               self.new_tmp("co"))
            lab_cflt, lab_cnoflt = self.new_tmp("co"), self.new_tmp("co")
            lab_cerr = self.new_tmp("co")
            self.emit_float_check(lab_cflt, lab_cnoflt)
            self.emit_f64_bits("rax", lab_cerr)
            self.emit_f64_bits("rcx", lab_cerr)
            a.movq_xr(0, "rdi")
            a.movq_xr(1, "rsi")
            a.ucomisd(0, 1)
            a.setcc_al({"<": "b", ">": "a", "<=": "be", ">=": "ae"}[op])
            lab_cnan = self.new_tmp("co")
            a.jcc("np", lab_cnan)
            a.xor_rr("rax", "rax")
            a.label(lab_cnan)
            self.box_bool_al()
            lab_cdone = self.new_tmp("co")
            a.jmp(lab_cdone)
            a.label(lab_cerr)
            self.raise_binop(5, ln)
            a.label(lab_cnoflt)
            a.mov_rr("r11", "rax")
            a.and_ri32("r11", 3)
            a.cmp_ri32("r11", Gen.TAG_INT)
            a.jcc("ne", lab_cmpno)
            a.mov_rr("r11", "rcx")
            a.and_ri32("r11", 3)
            a.cmp_ri32("r11", Gen.TAG_INT)
            a.jcc("e", lab_cmpok)
            a.label(lab_cmpno)
            a.mov_rr("r11", "rax")
            a.and_ri32("r11", 3)
            a.jcc("ne", lab_cmperr)
            a.mov_rr("r11", "rcx")
            a.and_ri32("r11", 3)
            a.jcc("ne", lab_cmperr)
            a.mov_rm("r11", "rax", 0)
            a.cmp_ri32("r11", Gen.K_STR)
            a.jcc("ne", lab_cmperr)
            a.mov_rm("r11", "rcx", 0)
            a.cmp_ri32("r11", Gen.K_STR)
            a.jcc("e", lab_cmpok)
            a.label(lab_cmperr)
            self.raise_binop(5, ln)
            a.label(lab_cmpok)
            a.mov_rr("rdi", "rax")
            a.mov_rr("rsi", "rcx")
            a.call("x_cmp")
            a.cmp_ri32("rax", 0)
            a.setcc_al({"<": "l", ">": "g", "<=": "le", ">=": "ge"}[op])
            self.box_bool_al()
            a.label(lab_cdone)
            a.label(lab_iidone)
            return
        if op in ("<<", ">>", "&", "|", "^"):
            self._bitop(op, ln)
            return
        if op in ("-", "*", "/", "%"):
            opcodes = {"-": 1, "*": 2, "/": 3, "%": 4}
            lab_aerr = self.new_tmp("ae")
            lab_aflt, lab_noflt = self.new_tmp("ae"), self.new_tmp("ae")
            lab_bok, lab_fdone = self.new_tmp("ae"), self.new_tmp("ae")
            self.emit_float_check(lab_aflt, lab_noflt)
            self.emit_f64_bits("rax", lab_aerr)
            self.emit_f64_bits("rcx", lab_aerr)
            if op in ("/", "%"):
                a.mov_rr("r11", "rsi")
                a.shl_ri8("r11", 1)
                a.test_rr("r11", "r11")
                a.jcc("ne", lab_bok)
                self.raise_static("division by zero", ln)
                a.label(lab_bok)
            if op == "%":
                a.call("x_fmod")
            else:
                a.mov_ri32("rdx", {"-": 1, "*": 2, "/": 3}[op])
                a.call("x_fop")
            a.mov_rr("rdi", "rax")
            a.call("x_float_new")
            a.jmp(lab_fdone)
            a.label(lab_noflt)
            a.mov_rr("r11", "rax")
            a.and_ri32("r11", 3)
            a.cmp_ri32("r11", Gen.TAG_INT)
            a.jcc("ne", lab_aerr)
            a.mov_rr("r11", "rcx")
            a.and_ri32("r11", 3)
            a.cmp_ri32("r11", Gen.TAG_INT)
            a.jcc("ne", lab_aerr)
            a.sar_ri8("rax", 2)
            a.sar_ri8("rcx", 2)
            lab_aok = self.new_tmp("ae")
            a.jmp(lab_aok)
            a.label(lab_aerr)
            self.raise_binop(opcodes[op], ln)
            a.label(lab_aok)
            if op == "-":
                a.sub_rr("rax", "rcx")
            elif op == "*":
                a.imul_rr("rax", "rcx")
                if self.checked_int():
                    a.jcc("o", "int_ovf")
            elif op == "/":
                # Int / Int is true division: the result is a Float
                # (AGENTS.md: "7 / 2 is 3.5").
                self._int_div_float(ln)
                a.jmp(lab_fdone)
            elif op == "%":
                a.push_r("rdx")
                a.test_rr("rcx", "rcx")
                lab_dz = self.new_tmp("dz")
                a.jcc("ne", lab_dz)
                self.raise_static("division by zero", ln)
                a.label(lab_dz)
                a.cqo()
                a.idiv_r("rcx")
                # idiv remainder takes the dividend's sign; hs follows
                # Python, where it takes the divisor's (-7 % 3 == 2).
                a.mov_rr("rax", "rdx")
                a.test_rr("rax", "rax")
                lab_rmok = self.new_tmp("rm")
                a.jcc("e", lab_rmok)
                a.mov_rr("r10", "rax")
                a.xor_rr("r10", "rcx")
                a.sar_ri8("r10", 63)
                a.test_rr("r10", "r10")
                a.jcc("e", lab_rmok)
                a.add_rr("rax", "rcx")
                a.label(lab_rmok)
                a.pop_r("rdx")
            self.tag_box()
            a.label(lab_fdone)
            return
        raise HSErr(f"IR: '{op}' not in irx64 subset yet", ln)

    def _bitop(self, op, ln):
        # dynamic (tagged) half of Gen.emit_bitop; operands already in
        # rax/rcx. Type/shift errors use interp's wording.
        a = self.a
        lab_body, lab_err = self.new_tmp("be"), self.new_tmp("be")
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.cmp_ri32("r11", Gen.TAG_INT)
        a.jcc("ne", lab_err)
        a.mov_rr("r11", "rcx")
        a.and_ri32("r11", 3)
        a.cmp_ri32("r11", Gen.TAG_INT)
        a.jcc("ne", lab_err)
        a.jmp(lab_body)
        a.label(lab_err)
        a.lea_rip("rdi", self.rstr(op))
        a.mov_ri32("r8", len(op))
        a.mov_rr("rsi", "rax")
        a.mov_rr("rdx", "rcx")
        a.mov_ri32("r9", ln)
        a.jmp("hs_bitop_err")
        a.label(lab_body)
        a.sar_ri8("rax", 2)
        a.sar_ri8("rcx", 2)
        if op in ("<<", ">>"):
            lab_sh, lab_bad = self.new_tmp("be"), self.new_tmp("be")
            a.cmp_ri32("rcx", 63)
            a.jcc("le", lab_sh)
            a.jmp(lab_bad)
            a.label(lab_sh)
            a.test_rr("rcx", "rcx")
            a.jcc("s", lab_bad)
            lab_end = self.new_tmp("be")
            if op == "<<":
                a.shl_cl("rax")
                self.trunc62()
            else:
                a.sar_cl("rax")
            a.jmp(lab_end)
            a.label(lab_bad)
            a.mov_rr("rdi", "rcx")
            a.mov_ri32("rsi", ln)
            a.jmp("hs_shift_err")
            a.label(lab_end)
        elif op == "&":
            a.and_rr("rax", "rcx")
        elif op == "|":
            a.or_rr("rax", "rcx")
        else:
            a.xor_rr("rax", "rcx")
        self.tag_box()

    def _un(self, fr, op, v, ln):
        a = self.a
        ir = fr.get("iraw")
        if ir is not None and v in ir and op in ("neg", "unot"):
            self._raw_load(fr, v)
            if op == "neg":
                a.neg_r("rax")
            else:
                a.not_rr("rax")
            self.trunc62()
            return
        self._load(fr, v, ln)
        if op == "neg":
            lab_nfl, lab_nno, lab_ndone = (self.new_tmp("ng"),
                                           self.new_tmp("ng"),
                                           self.new_tmp("ng"))
            a.mov_rr("r11", "rax")
            a.and_ri32("r11", 3)
            a.test_rr("r11", "r11")
            a.jcc("ne", lab_nno)
            a.mov_rm("r11", "rax", 0)
            a.cmp_ri32("r11", Gen.K_FLOAT)
            a.jcc("ne", lab_nno)
            a.label(lab_nfl)
            a.mov_rm("rdi", "rax", 8)
            a.mov_ri64("r11", 0x8000000000000000)
            a.xor_rr("rdi", "r11")
            a.call("x_float_new")
            a.jmp(lab_ndone)
            a.label(lab_nno)
            self.check_int(lambda: self.raise_unop(6, ln))
            a.sar_ri8("rax", 2)
            a.neg_r("rax")
            self.tag_box()
            a.label(lab_ndone)
            return
        if op == "not":
            self.truthy()
            a.setcc_al("e")
            self.box_bool_al()
            return
        if op == "unot":
            lab_bad, lab_done = self.new_tmp("un"), self.new_tmp("un")
            self.check_int(lambda: a.jmp(lab_bad))
            a.sar_ri8("rax", 2)
            a.not_rr("rax")
            self.trunc62()
            self.tag_box()
            a.jmp(lab_done)
            a.label(lab_bad)
            self.raise_unop(9, ln)
            a.label(lab_done)
            return
        raise HSErr(f"IR: '{op}' not in irx64 subset yet", ln)

    def _alias_visible(self, fr, name):
        # innermost module binding for `name` that no value slot
        # shadows (mirrors Gen.mod_alias_visible): value slots in the
        # current function win outright (a tie with a same-scope binding
        # goes to the binding); otherwise walk outward.
        if name in fr["pmap"] or name in fr["locals"] or \
                name in fr.get("rawnames", ()):
            return fr.get("aliases", {}).get(name)
        m = fr.get("aliases", {}).get(name)
        if m is not None:
            return m
        seen = set()
        p = self.parents.get(fr["key"])
        while p is not None and p not in seen:
            seen.add(p)
            pf = self.frames[p]
            if name in pf["pmap"] or name in pf["locals"] or \
                    name in pf.get("rawnames", ()):
                return pf.get("aliases", {}).get(name)
            m = pf.get("aliases", {}).get(name)
            if m is not None:
                return m
            p = self.parents.get(p)
        return None

    def _modref(self, fr, ref):
        # temp -> ("mod", rec) | ("mval", rec, attr) | None, following the
        # static prov chain (import aliases and attr results only; module
        # objects never exist at runtime on this path, like x64gen).
        p = fr["prov"].get(ref)
        if p is None:
            return None
        if p[0] == "load":
            m = self._alias_visible(fr, p[1])
            return ("mod", m) if m is not None else None
        if p[0] == "attr":
            base = self._modref(fr, p[1])
            if base is None or base[0] != "mod":
                return None
            return ("mval", base[1], p[2])
        return None

    def _mod_attr(self, modrec, attr, ln):
        # mirrors Gen.mod_global: submodules and re-exported imports are
        # ("sub", ...), real globals are ("lab", ...).
        sub = modrec.get("submods", {}).get(attr)
        if sub is not None:
            return ("sub", sub)
        sub = modrec.get("imports", {}).get(attr)
        if sub is not None:
            return ("sub", sub)
        if attr in self.mod_globals.get(modrec["name"], set()):
            return ("lab", self._glabel(attr, modrec["name"]))
        raise HSErr(f"module '{modrec['name']}' has no attribute '{attr}'",
                    ln)

    def _init_label(self, modrec):
        return "hsM_init_" + modrec["name"].replace(".", "_")

    def _init_done_label(self, modrec):
        return "hsM_done_" + modrec["name"].replace(".", "_")

    SRAW_OPS = {"sconst", "sbin", "sun", "scall", "sderef", "sfield",
                "sload", "sraw"}

    def _is_raw_temp(self, fr, t, seen=None):
        # True when temp t holds an untagged machine word (static world).
        # phi joins sraw/sbin chains only in practice; consensus keeps it
        # exact, anything else falls back to tagged (dispatch path).
        if not t.startswith("%"):
            return False
        ins = fr["definstr"].get(t)
        if ins is None:
            return False
        op = ins["op"]
        if op in GenIR.SRAW_OPS:
            return True
        if op == "phi":
            if seen is None:
                seen = set()
            if t in seen:
                return True
            seen.add(t)
            arms = [self._is_raw_temp(fr, at, seen) for _al, at in
                    ins["arms"]]
            return bool(arms) and all(arms)
        return False

    def _struct_of(self, fr, t, seen=None):
        # struct name behind temp t, for sfield/sfstore layout. Sources:
        # sloads of Ptr:X declarations, +/- propagation, nested fields,
        # phi consensus. Anything else -> None -> build error, exactly
        # like x64gen's "struct type unknown".
        if not t.startswith("%"):
            return None
        if seen is None:
            seen = set()
        if t in seen:
            return None
        seen.add(t)
        ins = fr["definstr"].get(t)
        if ins is None:
            return None
        op = ins["op"]
        if op == "sload":
            ut = fr["utypes"].get(ins["name"])
            if ut is None:
                ut = self.global_utypes.get((fr["mod"], ins["name"]))
            if ut is not None and ut.startswith("Ptr:"):
                return ut[4:]
            return None
        if op == "sbin" and ins["binop"] in ("+", "-"):
            xl = self._struct_of(fr, ins["l"], seen)
            xr = self._struct_of(fr, ins["r"], seen)
            if xl is not None and xr is None:
                return xl
            if xr is not None and xl is None:
                return xr
            return None
        if op == "sfield":
            xs = self._struct_of(fr, ins["obj"], seen)
            if xs is None:
                return None
            from interp import HS_STRUCTS
            L = HS_STRUCTS.get(xs)
            if L is None:
                return None
            f = L["fields"].get(ins["name"])
            if f is None:
                return None
            ft = f[0]
            return ft[4:] if ft.startswith("Ptr:") else None
        if op == "phi":
            xs = {self._struct_of(fr, at, seen) for _al, at in ins["arms"]}
            xs.discard(None)
            return xs.pop() if len(xs) == 1 else None
        return None

    def _sconst(self, fr, dest, stype, val, ln):
        # mirror x64gen sev(num): ints materialize masked-or-raw.
        a = self.a
        if isinstance(val, bool):
            val = int(val)
        a.mov_ri64("rax", val & ((1 << 64) - 1) if val >= 0 else val)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _sload(self, fr, dest, name, ln):
        # raw names (locals and module globals) move directly;
        # dynamic-held names unbox (mirror x64gen sev(var)).
        a = self.a
        if name in fr.get("rawnames", ()):
            a.mov_rm("rax", "rbp", fr["slots"][name])
        elif (fr["mod"], name) in self.global_raw:
            a.lea_rip("rax", self._glabel(name, fr["mod"]))
            a.mov_rm("rax", "rax", 0)
        else:
            self._load(fr, name, ln)
            self.unbox_int_here(ln)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _sdecl(self, fr, name, src, ln):
        a = self.a
        if name in fr["pmap"]:
            raise HSErr(f"'{name}' already defined in this scope", ln)
        self._load(fr, src, ln)
        if fr["is_entry"]:
            lab = self._glabel(name, fr["mod"])
            a.lea_rip("rcx", lab)
            a.mov_mr("rcx", "rax", 0)
        else:
            a.mov_mr("rbp", "rax", fr["slots"][name])

    def _sset(self, fr, name, src, ln):
        # mirror _sset_exec resolution, machine-word edition: raw
        # holders (locals, raws, module-raw globals) take the word;
        # dynamic holders take it boxed (blind tag_box). x64gen-today
        # stores raw unconditionally (crashing on mixed flows); the IR
        # path matches interp instead (documented improvement).
        a = self.a
        if name in fr.get("rawnames", ()):
            self._load(fr, src, ln)
            a.mov_mr("rbp", "rax", fr["slots"][name])
            return
        if name in fr["pmap"] or name in fr["locals"]:
            self._load(fr, src, ln)
            self.tag_box()
            if name in fr["pmap"]:
                a.mov_mr("rbp", "rax", fr["pmap"][name])
            else:
                a.mov_mr("rbp", "rax", fr["slots"][name])
            return
        if name in fr.get("caps", ()):
            self._load(fr, src, ln)
            self.tag_box()
            a.mov_mr("r15", "rax", 8 * fr["caps"].index(name))
            return
        self._load(fr, src, ln)
        if (fr["mod"], name) in self.global_raw:
            lab = self._glabel(name, fr["mod"])
            a.lea_rip("rcx", lab)
            a.mov_mr("rcx", "rax", 0)
        else:
            self.tag_box()
            lab = self._glabel(name, fr["mod"])
            a.lea_rip("rcx", lab)
            a.mov_mr("rcx", "rax", 0)

    def _sstore(self, fr, ptr, val, ln):
        # mirror ex_unsafe store: no null check (hardware faults).
        a = self.a
        self._load(fr, ptr, ln)
        a.push_r("rax")
        self._load(fr, val, ln)
        a.mov_rr("rcx", "rax")
        a.pop_r("rax")
        a.mov_mr("rax", "rcx", 0)

    def _sfstore(self, fr, obj, name, idx, val, ln):
        # transliterated ex_unsafe fstore (null + bounds checked hosted).
        from interp import HS_STRUCTS
        a = self.a
        xs = self._struct_of(fr, obj)
        if xs is None or xs not in HS_STRUCTS:
            raise HSErr("struct type unknown (x64)", ln)
        f = HS_STRUCTS[xs]["fields"].get(name)
        if f is None:
            raise HSErr(f"struct '{xs}' has no field '{name}'", ln)
        ft, off, count = f
        self._load(fr, obj, ln)
        a.push_r("rax")
        lab_nn = self.new_tmp("nn")
        a.test_rr("rax", "rax")
        a.jcc("ne", lab_nn)
        self.raise_static("null pointer dereference", ln)
        a.label(lab_nn)
        a.pop_r("rax")
        if count > 1:
            if idx is None:
                raise HSErr(f"array field '{name}' needs an index", ln)
            a.push_r("rax")
            self._load(fr, idx, ln)
            a.mov_rr("rcx", "rax")
            a.pop_r("rax")
            a.cmp_ri32("rcx", count)
            lab_ok = self.new_tmp("bd")
            a.jcc("b", lab_ok)
            self.raise_struct_oob(name, count, ln)
            a.label(lab_ok)
            a.lea_m("rax", "rax", off, "rcx", 8)
        else:
            if idx is not None:
                raise HSErr(f"field '{name}' is not an array", ln)
            a.lea_m("rax", "rax", off)
        a.push_r("rax")
        self._load(fr, val, ln)
        a.mov_rr("rcx", "rax")
        a.pop_r("rax")
        a.mov_mr("rax", "rcx", 0)

    def _sbin(self, fr, dest, op, l, r, ln):
        # type-blind raw words, exactly like x64gen sev_bin (signed ops,
        # truncating division, no mix checks). interp-strictness lives in
        # the IR interpreter; the machine matches x64gen-today bit for bit.
        a = self.a
        self._load(fr, l, ln)
        a.push_r("rax")
        self._load(fr, r, ln)
        a.mov_rr("rcx", "rax")
        a.pop_r("rax")
        if op == "+":
            a.add_rr("rax", "rcx")
        elif op == "-":
            a.sub_rr("rax", "rcx")
        elif op == "*":
            a.imul_rr("rax", "rcx")
        elif op in ("/", "%"):
            a.push_r("rdx")
            a.test_rr("rcx", "rcx")
            lab_dz = self.new_tmp("dz")
            a.jcc("ne", lab_dz)
            self.raise_static("division by zero", ln)
            a.label(lab_dz)
            a.cqo()
            a.idiv_r("rcx")
            if op == "%":
                a.mov_rr("rax", "rdx")
            a.pop_r("rdx")
        elif op in ("==", "!=", "<", ">", "<=", ">="):
            a.cmp_rr("rax", "rcx")
            cc = {"==": "e", "!=": "ne", "<": "l", ">": "g",
                  "<=": "le", ">=": "ge"}[op]
            a.setcc_al(cc)
            a.movzx_eax_al()
        elif op in ("<<", ">>", "&", "|", "^"):
            self._sbitop(op, ln)
        else:
            raise HSErr(f"IR: '{op}' not in irx64 subset yet", ln)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _sbitop(self, op, ln):
        # rax/rcx raw words in, rax raw out. Mirrors the shared body of
        # Gen.emit_bitop with dynamic=False (no tag checks, count checks
        # and 62-bit << truncation kept).
        a = self.a
        if op in ("<<", ">>"):
            lab_sh, lab_bad = self.new_tmp("be"), self.new_tmp("be")
            a.cmp_ri32("rcx", 63)
            a.jcc("le", lab_sh)
            a.jmp(lab_bad)
            a.label(lab_sh)
            a.test_rr("rcx", "rcx")
            a.jcc("s", lab_bad)
            lab_end = self.new_tmp("be")
            if op == "<<":
                a.shl_cl("rax")
                self.trunc62()
            else:
                a.sar_cl("rax")
            a.jmp(lab_end)
            a.label(lab_bad)
            a.mov_rr("rdi", "rcx")
            a.mov_ri32("rsi", ln)
            a.jmp("hs_shift_err")
            a.label(lab_end)
        elif op == "&":
            a.and_rr("rax", "rcx")
        elif op == "|":
            a.or_rr("rax", "rcx")
        else:
            a.xor_rr("rax", "rcx")

    def _sun(self, fr, dest, op, v, ln):
        a = self.a
        self._load(fr, v, ln)
        if op == "neg":
            a.neg_r("rax")
        elif op == "not":
            a.test_rr("rax", "rax")
            a.setcc_al("e")
            a.movzx_eax_al()
        elif op == "unot":
            a.not_rr("rax")
        else:
            raise HSErr(f"IR: '{op}' not in irx64 subset yet", ln)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _scall(self, fr, dest, name, args, ln):
        # transliterated x64gen sev_call (raw words, machine checks only).
        a = self.a
        if name == "call0":
            if self.freestanding:
                raise HSErr("call0 not in kernel", ln)
            if len(args) != 1:
                raise HSErr("call0 wants call0(p)", ln)
            self._load(fr, args[0], ln)
            self.emit_call0(ln)
            a.mov_mr("rbp", "rax", fr["slots"][dest])
            return
        if name == "alloc":
            if len(args) != 1:
                raise HSErr("alloc wants alloc(n)", ln)
            self._load(fr, args[0], ln)
            a.push_r("rax")
            a.call("x_alloc")
            a.add_ri32("rsp", 8)
        elif name in ("load8", "load32", "load64"):
            if len(args) != 1:
                raise HSErr(f"{name} wants {name}(p)", ln)
            self._load(fr, args[0], ln)
            if name == "load8":
                a.ld8_rax()
            elif name == "load32":
                a.ld32_rax()
            else:
                a.ld64_rax()
        elif name in ("store8", "store32", "store64"):
            if len(args) != 2:
                raise HSErr(f"{name} wants {name}(p, v)", ln)
            self._load(fr, args[1], ln)
            a.push_r("rax")
            self._load(fr, args[0], ln)
            a.pop_r("rcx")
            if name == "store8":
                a.st8_rax_cl()
            elif name == "store32":
                a.st32_rax_ecx()
            else:
                a.st64_rax_rcx()
            a.mov_rr("rax", "rcx")
        elif name in ("as_ptr", "as_int"):
            if len(args) != 1:
                raise HSErr(f"{name} wants 1 arg", ln)
            # non-var args always evaluate to raw words (every _sexpr
            # result is raw), so they pass through untouched.
            self._load(fr, args[0], ln)
        else:
            raise HSErr("only alloc/load/store/as_* calls allowed in "
                        "unsafe (x64)", ln)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _svarptr(self, fr, dest, conv, name, ln):
        # `conv` (as_ptr/as_int) only differs in the IR interpreter; x64gen
        # emits the same dispatch for both (it never type-checks here).
        # as_ptr/as_int of a direct variable: raw names pass through;
        # dynamic-held names dispatch on the tagged word (Int unboxes,
        # heap passes as the address); anything else is unknown at
        # build, like x64gen's resolve failure.
        a = self.a
        if name in fr.get("rawnames", ()):
            a.mov_rm("rax", "rbp", fr["slots"][name])
        elif (fr["mod"], name) in self.global_raw:
            a.lea_rip("rax", self._glabel(name, fr["mod"]))
            a.mov_rm("rax", "rax", 0)
        elif name in fr["pmap"] or name in fr["locals"] or \
                name in fr.get("caps", ()) or \
                name in self.mod_globals.get(fr["mod"], set()):
            if name in fr["pmap"]:
                a.mov_rm("rax", "rbp", fr["pmap"][name])
            elif name in fr["locals"]:
                a.mov_rm("rax", "rbp", fr["slots"][name])
            elif name in fr.get("caps", ()):
                a.mov_rm("rax", "r15", 8 * fr["caps"].index(name))
            else:
                lab = self._glabel(name, fr["mod"])
                a.lea_rip("rax", lab)
                a.mov_rm("rax", "rax", 0)
            lab_heap, lab_bad, lab_done = (self.new_tmp("az"),
                                           self.new_tmp("az"),
                                           self.new_tmp("az"))
            a.mov_rr("r11", "rax")
            a.and_ri32("r11", 3)
            a.cmp_ri32("r11", Gen.TAG_INT)
            a.jcc("ne", lab_heap)
            a.sar_ri8("rax", 2)
            a.jmp(lab_done)
            a.label(lab_heap)
            a.test_rr("r11", "r11")
            a.jcc("ne", lab_bad)
            a.jmp(lab_done)
            a.label(lab_bad)
            self.type_err()
            a.label(lab_done)
        else:
            raise HSErr(f"unknown variable '{name}'", ln)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _sderef(self, fr, dest, v, ln):
        a = self.a
        self._load(fr, v, ln)
        a.mov_rm("rax", "rax", 0)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _sfield(self, fr, dest, obj, name, idx, ln):
        # mirror sev_field emission (null + bounds checked hosted).
        from interp import HS_STRUCTS
        a = self.a
        xs = self._struct_of(fr, obj)
        if xs is None or xs not in HS_STRUCTS:
            raise HSErr("struct type unknown (x64)", ln)
        f = HS_STRUCTS[xs]["fields"].get(name)
        if f is None:
            raise HSErr(f"struct '{xs}' has no field '{name}'", ln)
        ft, off, count = f
        self._load(fr, obj, ln)
        lab_nn = self.new_tmp("nn")
        a.test_rr("rax", "rax")
        a.jcc("ne", lab_nn)
        self.raise_static("null pointer dereference", ln)
        a.label(lab_nn)
        if count > 1:
            if idx is None:
                raise HSErr(f"array field '{name}' needs an index", ln)
            a.push_r("rax")
            self._load(fr, idx, ln)
            a.mov_rr("rcx", "rax")
            a.pop_r("rax")
            a.cmp_ri32("rcx", count)
            lab_ok = self.new_tmp("bd")
            a.jcc("b", lab_ok)
            self.raise_struct_oob(name, count, ln)
            a.label(lab_ok)
            a.mov_rmx("rax", "rax", "rcx", 8, off)
        else:
            if idx is not None:
                raise HSErr(f"field '{name}' is not an array", ln)
            a.mov_rm("rax", "rax", off)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _sbox(self, fr, dest, src, ln):
        # static word -> dynamic Int, blind tag (print_unsafe philosophy;
        # out-of-range U64/Ptr box is an accepted micro-divergence).
        a = self.a
        ir = fr.get("iraw")
        if ir is not None and src in ir:
            self._raw_load(fr, src)
        else:
            self._load(fr, src, ln)
        self.wrap_int = True        # unsafe word: no 62-bit trap
        self.tag_box()
        self.wrap_int = False
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _sraw(self, fr, dest, src, ln):
        a = self.a
        self._load(fr, src, ln)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _print(self, fr, args, ln):
        a = self.a
        for i, t in enumerate(args):
            if i > 0:
                a.lea_rip("rdi", "sp_")
                a.mov_ri32("rsi", 1)
                self.rt_out()
            r = self._modref(fr, t)
            if r is not None and r[0] == "mod":
                self._print_str(f"<module {r[1]['name']}>")
                continue
            if r is not None:
                _m, mattr = r[1], r[2]
                rr = self._mod_attr(_m, mattr, ln)
                if rr[0] == "lab":
                    a.lea_rip("rax", rr[1])
                    a.mov_rm("rax", "rax", 0)
                    a.mov_rr("rdi", "rax")
                    a.call("print_val")
                    continue
                self._print_str(f"<module {rr[1]['name']}>")
                continue
            d = fr["definstr"].get(t)
            if d is not None and d["op"] == "sstr":
                # unsafe str literal: printed directly (ex_unsafe parity)
                b = d["val"].encode()
                lab = self.rstr(d["val"])
                a.lea_rip("rdi", lab)
                a.mov_ri32("rsi", len(b))
                self.rt_out()
                continue
            if d is not None and d["op"] == "box":
                # unsafe static: raw word via print_int (ex_unsafe parity)
                self._load(fr, d["src"], ln)
                a.push_r("rax")
                a.call("print_int")
                a.add_ri32("rsp", 8)
                continue
            self._load(fr, t, ln)
            a.mov_rr("rdi", "rax")
            a.call("print_val")
        a.lea_rip("rdi", "nl_")
        a.mov_ri32("rsi", 1)
        self.rt_out()

    def _contract(self, fr, ins, ln):
        """if not truthy(cond): raise the clause message (B61)."""
        a = self.a
        self._load(fr, ins["cond"], ln)
        a.mov_rr("rdi", "rax")
        a.call("x_truth")
        a.test_rr("rax", "rax")
        lab_ok = self.new_tmp("ct")
        a.jcc("ne", lab_ok)
        self.emit_contract_raise(self.contract_parts(ins), ln, (fr, ln))
        a.label(lab_ok)

    def load_contract_value(self, ref, ctx):
        """IR refs load out of the current frame; see Gen.load_contract_value."""
        fr, ln = ctx
        self._load(fr, ref, ln)

    def _print_str(self, s):
        b = s.encode()
        lab = self.rstr(s)
        self.a.lea_rip("rdi", lab)
        self.a.mov_ri32("rsi", len(b))
        self.rt_out()

    def _build_list(self, fr, dest, items, ln):
        a = self.a
        for it in items:
            self._load(fr, it, ln)
            a.push_r("rax")
        a.mov_ri32("rdi", len(items))
        a.call("x_list_new")
        if items:
            a.mov_rm("rdx", "rax", 24)  # buf
            for i in reversed(range(len(items))):
                a.pop_r("rcx")
                a.mov_mr("rdx", "rcx", 8 * i)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _build_dict(self, fr, dest, pairs, ln):
        a = self.a
        n = len(pairs)
        for k, v in pairs:  # source order: key, value, ...
            self._load(fr, k, ln)
            a.push_r("rax")
            self._load(fr, v, ln)
            a.push_r("rax")
        a.mov_ri32("rdi", n)
        a.call("x_dict_new")
        a.push_r("rax")
        for i in range(n):
            a.mov_rm("rdx", "rsp", 16 * (n - i) - 8)  # value
            a.mov_rm("rsi", "rsp", 16 * (n - i))  # key
            a.mov_rm("rdi", "rsp", 0)
            a.call("x_dict_set")
        a.mov_rm("rax", "rsp", 0)
        a.add_ri32("rsp", 8 * (2 * n + 1))
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _index(self, fr, dest, obj, idx, ln):
        # transliterated Gen.ev_index: obj in rax, idx (tagged) in rcx
        a = self.a
        self._load(fr, obj, ln)
        a.push_r("rax")
        self._load(fr, idx, ln)
        a.mov_rr("rcx", "rax")
        a.pop_r("rax")
        lab_notdict = self.new_tmp("ix")
        lab_dkey, lab_dget = self.new_tmp("ix"), self.new_tmp("ix")
        lab_ix_done = self.new_tmp("ix")
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        a.jcc("ne", lab_notdict)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_DICT)
        a.jcc("ne", lab_notdict)
        a.mov_rr("r11", "rcx")
        a.and_ri32("r11", 3)
        a.cmp_ri32("r11", Gen.TAG_INT)   # Int keys are fine
        a.jcc("e", lab_dget)
        a.test_rr("r11", "r11")
        a.jcc("ne", lab_dkey)
        a.mov_rm("r11", "rcx", 0)
        a.cmp_ri32("r11", Gen.K_STR)
        a.jcc("e", lab_dget)
        a.label(lab_dkey)
        self.raise_static("dict key must be Str or Int", ln)
        a.label(lab_dget)
        a.mov_rr("rdi", "rax")
        a.mov_rr("rsi", "rcx")
        a.mov_ri32("rdx", ln)
        a.call("x_dict_get")
        a.jmp(lab_ix_done)
        a.label(lab_notdict)
        a.mov_rr("r11", "rcx")
        a.and_ri32("r11", 3)
        a.cmp_ri32("r11", Gen.TAG_INT)
        lab_ok = self.new_tmp("ix")
        a.jcc("e", lab_ok)
        self.raise_static("index must be Int", ln)
        a.label(lab_ok)
        a.sar_ri8("rcx", 2)
        lab_heap, lab_bad = self.new_tmp("ix"), self.new_tmp("ix")
        lab_str, lab_list = self.new_tmp("ix"), self.new_tmp("ix")
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        a.jcc("ne", lab_bad)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_STR)
        a.jcc("e", lab_str)
        a.cmp_ri32("r11", Gen.K_LIST)
        a.jcc("e", lab_list)
        a.label(lab_bad)
        self.raise_unop(1, ln)
        a.label(lab_str)
        a.mov_rm("r11", "rax", 8)
        a.cmp_ri32("rcx", 0)
        lab_pos = self.new_tmp("ix")
        a.jcc("ge", lab_pos)
        a.add_rr("rcx", "r11")
        a.label(lab_pos)
        a.cmp_ri32("rcx", 0)
        a.jcc("l", lab_heap)
        a.cmp_rr("rcx", "r11")
        a.jcc("ae", lab_heap)
        a.lea_m("rdi", "rax", 16, "rcx", 1)
        a.mov_ri32("rsi", 1)
        a.call("x_str_at")
        lab_done = self.new_tmp("ix")
        a.jmp(lab_done)
        a.label(lab_list)
        a.mov_rm("r11", "rax", 8)
        a.cmp_ri32("rcx", 0)
        lab_pos2 = self.new_tmp("ix")
        a.jcc("ge", lab_pos2)
        a.add_rr("rcx", "r11")
        a.label(lab_pos2)
        a.cmp_ri32("rcx", 0)
        a.jcc("l", lab_heap)
        a.cmp_rr("rcx", "r11")
        a.jcc("ae", lab_heap)
        a.mov_rm("rdx", "rax", 24)
        a.mov_rmx("rax", "rdx", "rcx", 8, 0)
        a.jmp(lab_done)
        a.label(lab_heap)
        self.raise_static("index out of range", ln)
        a.label(lab_done)
        a.label(lab_ix_done)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _slice(self, fr, dest, obj, start, stop, ln):
        # transliterated Gen.ev_slice: raw bounds -> x_slice
        a = self.a
        self._load(fr, obj, ln)
        a.push_r("rax")
        mask = 0
        if start is not None:
            self._load(fr, start, ln)
            self.check_int(lambda: self.raise_static(
                "slice index must be Int", ln))
            a.sar_ri8("rax", 2)
            a.push_r("rax")
            mask |= 1
        else:
            a.mov_ri32("rax", 0)
            a.push_r("rax")
        if stop is not None:
            self._load(fr, stop, ln)
            self.check_int(lambda: self.raise_static(
                "slice index must be Int", ln))
            a.sar_ri8("rax", 2)
            a.push_r("rax")
            mask |= 2
        else:
            a.mov_ri32("rax", 0)
            a.push_r("rax")
        a.pop_r("rdx")
        a.pop_r("rsi")
        a.pop_r("rdi")
        lab_sok, lab_sbad = self.new_tmp("sl"), self.new_tmp("sl")
        a.mov_rr("r11", "rdi")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        a.jcc("ne", lab_sbad)
        a.mov_rm("r11", "rdi", 0)
        a.cmp_ri32("r11", Gen.K_STR)
        a.jcc("e", lab_sok)
        a.cmp_ri32("r11", Gen.K_LIST)
        a.jcc("e", lab_sok)
        a.label(lab_sbad)
        a.mov_rr("rax", "rdi")
        self.raise_unop(7, ln)
        a.label(lab_sok)
        a.mov_ri32("rcx", mask)
        a.call("x_slice")
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _setindex(self, fr, obj, idx, val, ln):
        # transliterated Gen.ex_setindex
        a = self.a
        self._load(fr, obj, ln)
        a.push_r("rax")
        self._load(fr, idx, ln)
        a.push_r("rax")
        self._load(fr, val, ln)
        a.mov_rr("rdx", "rax")
        a.pop_r("rcx")
        a.pop_r("rax")
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        lab_snotdict = self.new_tmp("sx")
        lab_sdkey, lab_sdset = self.new_tmp("sx"), self.new_tmp("sx")
        lab_sx_done = self.new_tmp("sx")
        a.jcc("ne", lab_snotdict)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_DICT)
        a.jcc("ne", lab_snotdict)
        a.mov_rr("r11", "rcx")
        a.and_ri32("r11", 3)
        a.cmp_ri32("r11", Gen.TAG_INT)   # Int keys are fine
        a.jcc("e", lab_sdset)
        a.test_rr("r11", "r11")
        a.jcc("ne", lab_sdkey)
        a.mov_rm("r11", "rcx", 0)
        a.cmp_ri32("r11", Gen.K_STR)
        a.jcc("e", lab_sdset)
        a.label(lab_sdkey)
        self.raise_static("dict key must be Str or Int", ln)
        a.label(lab_sdset)
        a.mov_rr("rdi", "rax")
        a.mov_rr("rsi", "rcx")
        a.call("x_dict_set")
        a.jmp(lab_sx_done)
        a.label(lab_snotdict)
        a.mov_rr("r11", "rcx")
        a.and_ri32("r11", 3)
        a.cmp_ri32("r11", Gen.TAG_INT)
        lab_ok = self.new_tmp("sx")
        a.jcc("e", lab_ok)
        self.raise_static("index must be Int", ln)
        a.label(lab_ok)
        a.sar_ri8("rcx", 2)
        lab_bad, lab_list = self.new_tmp("sx"), self.new_tmp("sx")
        lab_pos, lab_oob, lab_done = (self.new_tmp("sx"), self.new_tmp("sx"),
                                      self.new_tmp("sx"))
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        a.jcc("ne", lab_bad)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_LIST)
        a.jcc("e", lab_list)
        a.label(lab_bad)
        self.raise_unop(2, ln)
        a.label(lab_list)
        a.mov_rm("r11", "rax", 8)
        a.cmp_ri32("rcx", 0)
        a.jcc("ge", lab_pos)
        a.add_rr("rcx", "r11")
        a.label(lab_pos)
        a.cmp_ri32("rcx", 0)
        a.jcc("l", lab_oob)
        a.cmp_rr("rcx", "r11")
        a.jcc("ae", lab_oob)
        a.mov_rm("r11", "rax", 24)
        a.mov_mrx("r11", "rcx", 8, 0, "rdx")
        a.jmp(lab_done)
        a.label(lab_oob)
        self.raise_static("index out of range", ln)
        a.label(lab_done)
        a.label(lab_sx_done)

    def _iterseq(self, fr, dest, src, ln):
        # like the IR interpreter: dict -> fresh key list, List/Str pass
        # through (shared, like interp's `seq = it`), else "not iterable".
        a = self.a
        self._load(fr, src, ln)
        lab_list, lab_str, lab_dict, lab_done = (self.new_tmp("iq"),
                                                 self.new_tmp("iq"),
                                                 self.new_tmp("iq"),
                                                 self.new_tmp("iq"))
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        lab_bad = self.new_tmp("iq")
        a.jcc("ne", lab_bad)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_LIST)
        a.jcc("e", lab_list)
        a.cmp_ri32("r11", Gen.K_STR)
        a.jcc("e", lab_str)
        a.cmp_ri32("r11", Gen.K_DICT)
        a.jcc("e", lab_dict)
        a.label(lab_bad)
        self.raise_unop(5, ln)
        a.label(lab_list)
        a.label(lab_str)
        a.jmp(lab_done)
        a.label(lab_dict)
        # dict buf holds [k0, v0, k1, v1, ...]: copy the even words into
        # a fresh list. No calls inside the loop, so caller-saved regs
        # survive across iterations.
        a.push_r("rax")  # dict
        a.mov_rm("rdi", "rax", 8)  # pair count
        a.call("x_list_new")  # rax = keys list
        a.mov_rr("rsi", "rax")  # rsi = keys list
        a.pop_r("rax")  # rax = dict
        a.mov_rm("r11", "rax", 8)  # r11 = pair count
        a.mov_rm("rdi", "rax", 24)  # rdi = dict buf
        a.mov_rm("rdx", "rsi", 24)  # rdx = list buf
        a.test_rr("r11", "r11")
        lab_kdone = self.new_tmp("iq")
        a.jcc("e", lab_kdone)
        a.mov_ri32("rcx", 0)  # i
        lab_kloop = self.new_tmp("iq")
        a.label(lab_kloop)
        a.mov_rr("r8", "rcx")
        a.shl_ri8("r8", 1)  # 2i
        a.mov_rmx("r8", "rdi", "r8", 8, 0)  # dictbuf[2i]
        a.mov_mrx("rdx", "rcx", 8, 0, "r8")  # listbuf[i]
        a.add_ri32("rcx", 1)
        a.cmp_rr("rcx", "r11")
        a.jcc("l", lab_kloop)
        a.label(lab_kdone)
        a.mov_rr("rax", "rsi")
        a.label(lab_done)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def emit_ticks_userland(self, ln):
        """rax = milliseconds from clock_gettime(CLOCK_MONOTONIC), tagged Int.

        A raw syscall (228) rather than a libc call: this backend links no
        libc. tv_sec * 1000 + tv_nsec / 1000000, truncated, the same
        arithmetic interp's b_ticks does on time.monotonic().
        """
        a = self.a
        a.sub_ri32("rsp", 16)          # struct timespec {tv_sec, tv_nsec}
        a.mov_ri32("rdi", 1)           # CLOCK_MONOTONIC
        a.mov_rr("rsi", "rsp")
        a.mov_ri32("rax", 228)         # clock_gettime
        a.syscall()
        a.test_rr("rax", "rax")
        lab_ok = self.new_tmp("tick")
        a.jcc("ns", lab_ok)
        a.add_ri32("rsp", 16)
        # -errno (ENOSYS on a kernel without clock_gettime): refuse by name
        # rather than report a clock of zero.
        self.raise_static(
            "ticks: clock_gettime is unavailable on this platform", ln)
        a.label(lab_ok)
        a.mov_rm("rax", "rsp", 0)      # tv_sec
        a.mov_rm("rcx", "rsp", 8)      # tv_nsec
        a.add_ri32("rsp", 16)
        a.mov_ri32("rdx", 1000)
        a.imul_rr("rax", "rdx")        # sec * 1000
        a.push_r("rax")
        a.mov_rr("rax", "rcx")
        a.xor_rr("rdx", "rdx")
        a.mov_ri32("rcx", 1000000)
        a.div_r("rcx")                 # nsec / 1e6
        a.pop_r("rcx")
        a.add_rr("rax", "rcx")
        self.tag_box()

    def _call(self, fr, dest, fn, args, ln):
        # Direct calls of inline builtins use the inline emitter (exact
        # error lines, like ev_call); first-class uses go through the
        # value/stub protocol (whose type errors carry line 0, also like
        # x64gen-today). `float` has no value form at all.
        p = fr["prov"].get(fn)
        pname = p[1] if p is not None and p[0] == "load" else None
        if self.freestanding and pname in KERNEL_BUILTINS and fr["res"].get(pname) in ("novalue", "global") and pname not in GenIR.JSON_CALLS:
            nodes = [{"t": "irtemp", "ref": ar, "line": ln} for ar in args]
            self._kernel_frame = fr
            self._kernel_raw_dynamic = True
            try:
                if pname in {"ioport_in", "ioport_out"}:
                    scope = Gen.Scope()
                    mod = {"scope": scope}
                    Gen.ev_call(self, {"fn": {"t": "var", "name": pname}, "args": nodes, "line": ln}, scope, mod)
                else:
                    Gen.ev_kdev(self, pname, nodes, None, None, ln)
            finally:
                self._kernel_raw_dynamic = False
            self.a.mov_mr("rbp", "rax", fr["slots"][dest])
            return
        if self.freestanding and pname in RAW_KERNEL_BUILTINS and fr["res"].get(pname) == "novalue":
            nodes = [{"t": "irtemp", "ref": ar, "line": ln} for ar in args]
            self._kernel_frame = fr
            self._kernel_raw_dynamic = True
            try:
                Gen.sev_call(self, pname, nodes, None, None, ln)
            finally:
                self._kernel_raw_dynamic = False
            if pname == "as_int":
                self.tag_box()
            self.a.mov_mr("rbp", "rax", fr["slots"][dest])
            return
        if pname == "ticks" and not self.freestanding and \
                fr["res"].get(pname) in ("novalue", "auto"):
            # userland ticks(): clock_gettime(CLOCK_MONOTONIC) in
            # milliseconds, the same unit and shape as interp's b_ticks
            # (time.monotonic() * 1000). The freestanding path above keeps
            # its own 100 Hz kernel counter.
            if args:
                raise HSErr("ticks takes no args", ln)
            self.emit_ticks_userland(ln)
            self.a.mov_mr("rbp", "rax", fr["slots"][dest])
            return
        if pname in GenIR.JSON_CALLS and fr["res"].get(pname) == "novalue":
            self._json_call(fr, dest, pname, args, ln)
            return
        if pname == "type_name" and fr.get("mod") == "<json>" and \
                fr["res"].get(pname) in ("novalue", "auto"):
            # private hook for runtime/json.holy only: x_tname. User
            # code never sees it (resolves unknown at runtime).
            if len(args) != 1:
                raise HSErr("type_name wants type_name(x)", ln)
            self._load(fr, args[0], ln)
            a = self.a
            a.mov_rr("rdi", "rax")
            a.call("x_tname")
            a.mov_mr("rbp", "rax", fr["slots"][dest])
            return
        if fn in fr["floattemps"]:
            name = pname
            if name == "float":
                self._inline_float(fr, dest, args, ln)
            elif name in ("len", "str"):
                self._inline_len_str(fr, dest, name, args, ln)
            elif name == "int":
                self._inline_int(fr, dest, args, ln)
            elif name == "range":
                self._inline_range(fr, dest, args, ln)
            elif name == "append":
                self._inline_append(fr, dest, args, ln)
            elif name in ("split", "find", "join"):
                # IR already evaluated every argument, including side effects.
                # Reuse the checks/runtime calls, not AST evaluation or scope.
                nodes = [{"t": "irtemp", "ref": ar, "line": ln} for ar in args]
                self._kernel_frame = fr
                Gen.ev_call(self, {"fn": {"t": "var", "name": name},
                                   "args": nodes, "line": ln}, None, None)
                self.a.mov_mr("rbp", "rax", fr["slots"][dest])
            elif name == "write_bytes":
                self._inline_write_bytes(fr, dest, args, ln)
            elif name == "append_bytes":
                self._inline_append_bytes(fr, dest, args, ln)
            elif name in ("read_text", "read_bytes", "write_text", "append_text",
                          "exists", "ls", "mkdir", "remove", "rename"):
                self._inline_file(fr, dest, name, args, ln)
            elif name == "read_mem":
                self._inline_read_mem(fr, dest, args, ln)
            elif name == "has":
                self._inline_has(fr, dest, args, ln)
            elif name in ("keys", "values"):
                msg = f"{name} wants {name}(dict)"
                if len(args) != 1:
                    raise HSErr(msg, ln)
                self._load(fr, args[0], ln)
                lb, lo = self.new_tmp("kv"), self.new_tmp("kv")
                self.a.mov_rr("r11", "rax")
                self.a.and_ri32("r11", 3)
                self.a.test_rr("r11", "r11")
                self.a.jcc("ne", lb)
                self.a.mov_rm("r11", "rax", 0)
                self.a.cmp_ri32("r11", Gen.K_DICT)
                self.a.jcc("e", lo)
                self.a.label(lb)
                self.raise_static(msg, ln)
                self.a.label(lo)
                self.a.mov_rr("rdi", "rax")
                self.a.mov_ri32("rsi", 0 if name == "keys" else 1)
                self.a.call("x_dict_items")
                self.a.mov_mr("rbp", "rax", fr["slots"][dest])
            elif name == "exit":
                # exit(code) never returns, so there is no dest slot to fill.
                # Emitted here rather than through a synthetic ev_call node:
                # the translated compiler in selfhost/be/be.holy could not
                # walk that node (it died with "index must be Int"), and this
                # is the same instruction sequence x64gen's arm emits, with
                # interp's words for both refusals.
                if len(args) != 1:
                    raise HSErr("exit wants exit(code) with an Int in 0..255", ln)
                self._load(fr, args[0], ln)
                self.check_int(lambda: self.raise_static(
                    "exit wants exit(code) with an Int in 0..255", ln))
                a = self.a
                a.sar_ri8("rax", 2)            # untag
                lab_code = self.new_tmp("exit")
                a.cmp_ri32("rax", 255)         # unsigned: a negative code fails too
                a.jcc("be", lab_code)
                # "exit code N outside 0..255", the interpreter's words
                a.push_r("rax")
                a.lea_rip("rdi", self.rstr("exit code "))
                a.mov_ri32("rsi", 10)
                a.call("x_str_at")
                a.push_r("rax")
                a.mov_rm("rdi", "rsp", 8)
                a.call("x_num_to_str")
                a.mov_rr("rsi", "rax")
                a.pop_r("rdi")
                a.call("x_str_cat")
                a.push_r("rax")
                a.lea_rip("rdi", self.rstr(" outside 0..255"))
                a.mov_ri32("rsi", 15)
                a.call("x_str_at")
                a.mov_rr("rsi", "rax")
                a.pop_r("rdi")
                a.call("x_str_cat")
                a.mov_rr("rdi", "rax")
                a.mov_ri32("rsi", ln)
                a.jmp("hs_raise_msg")
                a.label(lab_code)
                a.mov_rr("rdi", "rax")
                a.mov_ri32("rax", 60)
                a.syscall()
            elif name == "contains":
                if len(args) != 2:
                    raise HSErr("contains wants contains(container, x)", ln)
                self._load(fr, args[0], ln)
                self.a.push_r("rax")
                self._load(fr, args[1], ln)
                self.a.mov_rr("rsi", "rax")
                self.a.pop_r("rdi")
                self.a.mov_ri32("rdx", ln)
                self.a.call("x_contains")
                self.a.mov_mr("rbp", "rax", fr["slots"][dest])
            else:
                raise HSErr(f"IR: '{name}' not in irx64 subset yet", ln)
            return
        # direct raw-ABI call: callee and all args proven raw
        rc = fr.get("rawcalls", {}).get(dest)
        if rc is not None and dest in fr.get("iraw", ()) and \
                rc in getattr(self, "rawabi", ()):
            a = self.a
            for ar in reversed(args):
                self._raw_load(fr, ar)
                a.push_r("rax")
            a.push_r("r15")
            # the callee's prologue reads the caller's line from rsi, exactly
            # as the ordinary call path sets it: without this a raw-abi call
            # recorded whatever rsi held last (a pointer, in practice) as the
            # line its frame would report
            a.mov_ri32("rsi", ln)
            a.call(self.rawlabel[rc])
            a.pop_r("r15")
            if args:
                a.add_ri32("rsp", 8 * len(args))
            a.mov_mr("rbp", "rax", fr["slots"][dest])
            return
        # Gen's words, at the same place in the walk: a freestanding image
        # has no host, so this is a refusal with a line, not a link-time
        # "undefined label bi_call". A module that defines its own
        # read/write/open (kvfs.read and friends) is a definition, not the
        # builtin, and keeps working. pname is null for a value that is not
        # a load, and a null is not a key a set will take, so the guard and
        # the module test are separate statements rather than one chain.
        if pname is not None and self.freestanding and pname in HOST_ONLY_BUILTINS:
            if pname not in self.mod_globals.get(fr["mod"], set()):
                raise HSErr(f"builtin '{pname}' not in x64 subset", ln)
        # otherwise one path for user funcs and builtin values
        # (transliterated Gen.ev_user_call; nparams == -1 lets bi_call
        # check arity itself).
        a = self.a
        self._load(fr, fn, ln)  # rax = func struct ptr
        lab_fnok = self.new_tmp("fn")
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        lab_fnb = self.new_tmp("fn")
        a.jcc("ne", lab_fnb)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_FUNC)
        a.jcc("e", lab_fnok)
        a.label(lab_fnb)
        self.raise_unop(3, ln)
        a.label(lab_fnok)
        nargs = len(args)
        a.mov_rm("r11", "rax", 16)
        a.cmp_ri32("r11", -1)
        lab_aok = self.new_tmp("ar")
        a.jcc("e", lab_aok)
        a.cmp_ri32("r11", nargs)
        lab_aok2 = self.new_tmp("ar")
        a.jcc("e", lab_aok2)
        a.mov_ri32("r11", nargs)
        a.mov_ri32("rsi", ln)
        a.jmp("arity_fail")
        a.label(lab_aok2)
        a.label(lab_aok)
        a.push_r("rax")
        for ar in reversed(args):
            self._load(fr, ar, ln)
            a.push_r("rax")
        a.mov_rm("rax", "rsp", 8 * nargs)
        a.push_r("r15")
        a.mov_rr("r15", "rax")
        a.add_ri32("r15", 32)
        a.mov_rm("rax", "rax", 8)
        a.mov_ri32("rdi", nargs)
        a.mov_ri32("rsi", ln)
        a.call_rax()
        a.pop_r("r15")
        a.add_ri32("rsp", 8 * (nargs + 1))
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _inline_float(self, fr, dest, args, ln):
        # transliterated ev_call float arm (inline-only builtin: Int/Bool
        # -> bits; Float passes; Str parses; else tname error).
        a = self.a
        if len(args) != 1:
            raise HSErr("float wants 1 arg", ln)
        self._load(fr, args[0], ln)
        lab_fok, lab_fnum = self.new_tmp("fl"), self.new_tmp("fl")
        lab_fflt, lab_fstr = self.new_tmp("fl"), self.new_tmp("fl")
        lab_fbool, lab_fquote = self.new_tmp("fl"), self.new_tmp("fl")
        lab_fint = self.new_tmp("fl")
        a.push_r("rax")
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.cmp_ri32("r11", Gen.TAG_INT)
        a.jcc("e", lab_fint)
        a.cmp_ri32("r11", Gen.TAG_BOOL)
        a.jcc("e", lab_fbool)
        a.test_rr("r11", "r11")
        a.jcc("ne", lab_fnum)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_FLOAT)
        a.jcc("e", lab_fflt)
        a.cmp_ri32("r11", Gen.K_STR)
        a.jcc("e", lab_fstr)
        a.label(lab_fnum)
        a.add_ri32("rsp", 8)
        a.mov_rr("rdi", "rax")
        a.call("x_tname")
        a.push_r("rax")
        a.lea_rip("rdi", self.rstr("cannot convert "))
        a.mov_ri32("rsi", 15)
        a.call("x_str_at")
        a.mov_rr("rdi", "rax")
        a.pop_r("rsi")
        a.call("x_str_cat")
        a.push_r("rax")
        a.lea_rip("rdi", self.rstr("cannot convert '"))
        a.mov_ri32("rsi", 16)
        a.call("x_str_at")
        a.mov_rr("rdi", "rax")
        a.pop_r("rsi")
        a.call("x_str_cat")
        a.push_r("rax")
        a.lea_rip("rdi", self.rstr("' to Float"))
        a.mov_ri32("rsi", 10)
        a.call("x_str_at")
        a.mov_rr("rsi", "rax")
        a.pop_r("rdi")
        a.call("x_str_cat")
        a.mov_rr("rdi", "rax")
        a.mov_ri32("rsi", ln)
        a.jmp("hs_raise_msg")
        a.label(lab_fint)
        a.sar_ri8("rax", 2)
        a.cvtsi2sd(0, "rax")
        a.movq_rx("rdi", 0)
        a.call("x_float_new")
        a.add_ri32("rsp", 8)
        a.jmp(lab_fok)
        a.label(lab_fbool)
        a.cmp_ri32("rax", Gen.HS_TRUE)
        a.setcc_al("e")
        a.movzx_eax_al()
        a.cvtsi2sd(0, "rax")
        a.movq_rx("rdi", 0)
        a.call("x_float_new")
        a.add_ri32("rsp", 8)
        a.jmp(lab_fok)
        a.label(lab_fflt)
        a.add_ri32("rsp", 8)
        a.jmp(lab_fok)
        a.label(lab_fstr)
        a.mov_rr("rdi", "rax")
        a.call("x_trim")
        a.mov_rr("rdi", "rax")
        a.mov_rr("rsi", "rdx")
        a.call("x_parse_f64")
        a.test_rr("rdx", "rdx")
        a.jcc("e", lab_fquote)
        a.mov_rr("rdi", "rax")
        a.call("x_float_new")
        a.add_ri32("rsp", 8)
        a.jmp(lab_fok)
        a.label(lab_fquote)
        a.mov_rm("rdi", "rsp", 0)
        a.push_r("rdi")
        a.lea_rip("rdi", self.rstr("cannot convert '"))
        a.mov_ri32("rsi", 16)
        a.call("x_str_at")
        a.mov_rr("rdi", "rax")
        a.pop_r("rsi")
        a.call("x_str_cat")
        a.push_r("rax")
        a.lea_rip("rdi", self.rstr("' to Float"))
        a.mov_ri32("rsi", 10)
        a.call("x_str_at")
        a.mov_rr("rsi", "rax")
        a.pop_r("rdi")
        a.call("x_str_cat")
        a.mov_rr("rdi", "rax")
        a.mov_ri32("rsi", ln)
        a.jmp("hs_raise_msg")
        a.label(lab_fok)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _inline_len_str(self, fr, dest, name, args, ln):
        a = self.a
        if len(args) != 1:
            raise HSErr(f"{name} wants 1 arg", ln)
        self._load(fr, args[0], ln)
        if name == "len":
            lab_lok, lab_lck = self.new_tmp("ln"), self.new_tmp("ln")
            a.mov_rr("r11", "rax")
            a.and_ri32("r11", 3)
            a.test_rr("r11", "r11")
            a.jcc("ne", lab_lck)
            a.mov_rm("r11", "rax", 0)
            a.cmp_ri32("r11", Gen.K_STR)
            a.jcc("e", lab_lok)
            if self.uses_bytes:
                a.cmp_ri32("r11", Gen.K_BYTES)
                a.jcc("e", lab_lok)
            a.cmp_ri32("r11", Gen.K_LIST)
            a.jcc("e", lab_lok)
            a.cmp_ri32("r11", Gen.K_DICT)
            a.jcc("e", lab_lok)
            a.label(lab_lck)
            self.raise_unop(0, ln)
            a.label(lab_lok)
        if name == "len":
            # kind already guarded above (Str/Bytes/List/Dict): length is the
            # qword at +8, boxed as a tagged Int inline (same as x_len)
            a.mov_rm("rax", "rax", 8)
            a.shl_ri8("rax", 2)
            a.or_ri8("rax", 1)
        else:
            a.mov_rr("rdi", "rax")
            a.call("x_str")
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _inline_int(self, fr, dest, args, ln):
        a = self.a
        if len(args) != 1:
            raise HSErr("int wants 1 arg", ln)
        self._load(fr, args[0], ln)
        lab_iok, lab_inum = self.new_tmp("in"), self.new_tmp("in")
        lab_iflt, lab_istr = self.new_tmp("in"), self.new_tmp("in")
        lab_ibool, lab_iquote = self.new_tmp("in"), self.new_tmp("in")
        lab_iint = self.new_tmp("in")
        a.push_r("rax")
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.cmp_ri32("r11", Gen.TAG_INT)
        a.jcc("e", lab_iint)
        a.cmp_ri32("r11", Gen.TAG_BOOL)
        a.jcc("e", lab_ibool)
        a.test_rr("r11", "r11")
        a.jcc("ne", lab_inum)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_FLOAT)
        a.jcc("e", lab_iflt)
        a.cmp_ri32("r11", Gen.K_STR)
        a.jcc("e", lab_istr)
        a.label(lab_inum)
        a.add_ri32("rsp", 8)
        self.raise_unop(4, ln)
        a.label(lab_ibool)
        a.cmp_ri32("rax", Gen.HS_TRUE)
        a.setcc_al("e")
        a.movzx_eax_al()
        a.shl_ri8("rax", 2)
        a.or_ri8("rax", 1)
        a.add_ri32("rsp", 8)
        a.jmp(lab_iok)
        a.label(lab_iflt)
        a.movq_xm(0, "rax", 8)
        a.cvttsd2si("rax", 0)
        a.mov_rr("rcx", "rax")
        a.mov_ri64("r11", 0x2000000000000000)
        a.add_rr("rcx", "r11")
        a.mov_ri64("r11", 0x4000000000000000)
        a.cmp_rr("rcx", "r11")
        a.jcc("ae", lab_inum)
        self.tag_box()
        a.add_ri32("rsp", 8)
        a.jmp(lab_iok)
        a.label(lab_istr)
        a.mov_rr("rdi", "rax")
        a.call("x_trim")
        a.mov_rr("rdi", "rax")
        a.mov_rr("rsi", "rdx")
        a.call("x_int_parse")
        a.test_rr("rdx", "rdx")
        a.jcc("e", lab_iquote)
        a.mov_rr("rcx", "rax")
        a.mov_ri64("r11", 0x2000000000000000)
        a.add_rr("rcx", "r11")
        a.mov_ri64("r11", 0x4000000000000000)
        a.cmp_rr("rcx", "r11")
        a.jcc("ae", lab_iquote)
        self.tag_box()
        a.add_ri32("rsp", 8)
        a.jmp(lab_iok)
        a.label(lab_iquote)
        a.lea_rip("rdi", self.rstr("cannot convert '"))
        a.mov_ri32("rsi", 16)
        a.call("x_str_at")
        a.mov_rr("rdi", "rax")
        a.mov_rm("rsi", "rsp", 0)
        a.call("x_str_cat")
        a.push_r("rax")
        a.lea_rip("rdi", self.rstr("' to Int"))
        a.mov_ri32("rsi", 8)
        a.call("x_str_at")
        a.mov_rr("rsi", "rax")
        a.pop_r("rdi")
        a.call("x_str_cat")
        a.mov_rr("rdi", "rax")
        a.mov_ri32("rsi", ln)
        a.jmp("hs_raise_msg")
        a.label(lab_iint)
        a.add_ri32("rsp", 8)
        a.jmp(lab_iok)
        a.label(lab_iok)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _inline_range(self, fr, dest, args, ln):
        a = self.a
        if len(args) == 1:
            self._load(fr, args[0], ln)
            self.check_int(lambda: self.raise_static(
                "range wants range(n) or range(a, b) with Ints", ln))
            a.mov_rr("rdi", "rax")
            a.call("x_range1")
        elif len(args) == 2:
            self._load(fr, args[0], ln)
            self.check_int(lambda: self.raise_static(
                "range wants range(n) or range(a, b) with Ints", ln))
            a.push_r("rax")
            self._load(fr, args[1], ln)
            self.check_int(lambda: self.raise_static(
                "range wants range(n) or range(a, b) with Ints", ln))
            a.mov_rr("rsi", "rax")
            a.pop_r("rdi")
            a.call("x_range2")
        else:
            raise HSErr("range wants range(n) or range(a, b)", ln)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _inline_append(self, fr, dest, args, ln):
        a = self.a
        if len(args) != 2:
            raise HSErr("append wants append(list, x)", ln)
        self._load(fr, args[0], ln)
        lab_apok, lab_apbad = self.new_tmp("ap"), self.new_tmp("ap")
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        a.jcc("ne", lab_apbad)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_LIST)
        a.jcc("e", lab_apok)
        a.label(lab_apbad)
        self.raise_static("append wants append(list, x)", ln)
        a.label(lab_apok)
        a.push_r("rax")
        self._load(fr, args[1], ln)
        a.mov_rr("rsi", "rax")
        a.pop_r("rdi")
        a.call("x_append")
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _inline_has(self, fr, dest, args, ln):
        a = self.a
        if len(args) != 2:
            raise HSErr("has wants has(dict, key)", ln)
        self._load(fr, args[0], ln)
        a.push_r("rax")
        self._load(fr, args[1], ln)
        a.mov_rr("rsi", "rax")
        a.pop_r("rdi")
        lab_bad, lab_k, lab_ok = (self.new_tmp("hs"), self.new_tmp("hs"),
                                  self.new_tmp("hs"))
        a.mov_rr("r11", "rdi")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        a.jcc("ne", lab_bad)
        a.mov_rm("r11", "rdi", 0)
        a.cmp_ri32("r11", Gen.K_DICT)
        a.jcc("ne", lab_bad)
        a.mov_rr("r11", "rsi")
        a.and_ri32("r11", 3)
        a.cmp_ri32("r11", Gen.TAG_INT)
        a.jcc("e", lab_ok)
        a.test_rr("r11", "r11")
        a.jcc("ne", lab_k)
        a.mov_rm("r11", "rsi", 0)
        a.cmp_ri32("r11", Gen.K_STR)
        a.jcc("e", lab_ok)
        a.label(lab_k)
        self.raise_static("dict key must be Str or Int", ln)
        a.label(lab_bad)
        self.raise_static("has wants has(dict, key)", ln)
        a.label(lab_ok)
        a.call("x_dict_find")
        lab_f, lab_d = self.new_tmp("hs"), self.new_tmp("hs")
        a.test_rr("rax", "rax")
        a.jcc("s", lab_f)
        a.mov_ri64("rax", Gen.HS_TRUE)
        a.jmp(lab_d)
        a.label(lab_f)
        a.mov_ri64("rax", Gen.HS_FALSE)
        a.label(lab_d)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _inline_file(self, fr, dest, name, args, ln):
        # transliterated ev_call whole-file-helper arm (hosted only;
        # freestanding builds refuse, exactly like Gen's fs group).
        a = self.a
        want = {"read_text": (1, "read_text wants read_text(path)"),
                "read_bytes": (1, "read_bytes wants read_bytes(path)"),
                "write_text": (2, "write_text wants write_text(path, str)"),
                "append_text": (2,
                                "append_text wants append_text(path, str)"),
                "exists": (1, "exists wants exists(path)"),
                "ls": (1, "ls wants ls(dir)"),
                "mkdir": (1, "mkdir wants mkdir(path)"),
                "remove": (1, "remove wants remove(path)"),
                "rename": (2, "rename wants rename(path, newpath)")}[name]
        n_want, msg = want
        lab_fsbad, lab_fsret = self.new_tmp("fs"), self.new_tmp("fs")
        if len(args) != n_want:
            raise HSErr(msg, ln)
        if self.freestanding:
            raise HSErr(f"builtin '{name}' not in x64 subset", ln)
        for ar in args:
            self._load(fr, ar, ln)
            a.push_r("rax")
        for _ in range(len(args)):
            a.pop_r("rcx")
            a.test_rr("rcx", "rcx")
            a.jcc("e", lab_fsbad)
            a.mov_rm("rax", "rcx", 0)
            a.cmp_ri32("rax", Gen.K_STR)
            a.jcc("ne", lab_fsbad)
            a.push_r("rcx")
        if name in ("read_text", "read_bytes"):
            a.pop_r("rdi")
            a.mov_ri32("rsi", 0)
            a.mov_ri32("rdx", ln)
            a.call("file_open")
            a.push_r("rax")
            a.mov_rr("rdi", "rax")
            a.mov_ri32("rdx", ln)
            a.call("file_read_all")
            a.push_r("rax")
            a.mov_rm("rdi", "rsp", 8)
            a.call("file_close")
            a.pop_r("rax")
            a.add_ri32("rsp", 8)
            if name == "read_bytes":
                # re-tag the fresh, exclusively-owned content as Bytes
                a.mov_ri32("r11", Gen.K_BYTES)
                a.mov_mr("rax", "r11", 0)
            a.jmp(lab_fsret)
        if name in ("write_text", "append_text"):
            a.pop_r("rsi")
            a.pop_r("rdi")
            a.push_r("rdi")
            a.push_r("rsi")
            a.mov_ri32("rsi", 1 if name == "write_text" else 2)
            a.mov_ri32("rdx", ln)
            a.call("file_open")
            a.push_r("rax")
            a.mov_ri32("rdx", ln)
            a.mov_rm("rsi", "rsp", 8)
            a.mov_rm("rdi", "rsp", 0)
            a.call("file_write_all")
            a.mov_rm("rdi", "rsp", 0)
            a.add_ri32("rsp", 24)
            a.call("file_close")
            a.jmp(lab_fsret)
        if name == "remove":
            a.pop_r("rdi")
            a.mov_ri32("rsi", ln)
            a.call("fs_remove")
            a.jmp(lab_fsret)
        if name == "rename":
            a.pop_r("rsi")
            a.pop_r("rdi")
            a.mov_ri32("rdx", ln)
            a.call("fs_rename")
            a.jmp(lab_fsret)
        a.pop_r("rdi")
        a.mov_ri32("rsi", ln)
        if name == "exists":
            a.call("fs_exists")
            a.jmp(lab_fsret)
        if name == "mkdir":
            a.call("fs_mkdirs")
            a.jmp(lab_fsret)
        a.call("fs_ls")
        a.jmp(lab_fsret)
        a.label(lab_fsbad)
        self.raise_static(msg, ln)
        a.label(lab_fsret)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _inline_write_bytes(self, fr, dest, args, ln):
        a = self.a
        msg = "write_bytes wants write_bytes(path, [Int 0..255]|bytes)"
        if len(args) != 2:
            raise HSErr(msg, ln)
        bad, bytebad, loop, done = (self.new_tmp("wb") for _ in range(4))
        listpath = self.new_tmp("wb")
        bytespath = self.new_tmp("wb")
        end2 = self.new_tmp("wb")
        self._load(fr, args[0], ln)
        a.push_r("rax")
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        a.jcc("ne", bad)
        a.test_rr("rax", "rax")
        a.jcc("e", bad)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_STR)
        a.jcc("ne", bad)
        self._load(fr, args[1], ln)
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        a.jcc("ne", bad)
        a.test_rr("rax", "rax")
        a.jcc("e", bad)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_LIST)
        a.jcc("e", listpath)
        if self.uses_bytes:
            a.cmp_ri32("r11", Gen.K_BYTES)
            a.jcc("e", bytespath)
        a.jmp(bad)
        if self.uses_bytes:
            a.label(bytespath)
            # Bytes consumer: no malloc, no packing, no list validation -
            # the object layout matches what file_write_all reads (len at
            # +8, payload at +16), so it goes straight through.
            a.push_r("rax")  # [rsp]=bytes, [rsp+8]=path
            a.mov_rm("rdi", "rsp", 8)
            a.mov_ri32("rsi", 3)
            a.mov_ri32("rdx", ln)
            a.call("file_open")
            a.push_r("rax")  # [rsp]=file, [rsp+8]=bytes, [rsp+16]=path
            a.mov_rr("rdi", "rax")
            a.mov_rm("rsi", "rsp", 8)
            a.mov_ri32("rdx", ln)
            a.call("file_write_all")
            a.mov_rm("rdi", "rsp", 0)
            a.call("file_close")
            a.add_ri32("rsp", 24)
            a.mov_ri32("rax", Gen.HS_NULL)
            a.jmp(end2)
        a.label(listpath)
        a.push_r("rax")
        a.mov_rm("rdi", "rax", 8)
        a.add_ri32("rdi", 24)
        a.call("x_malloc")
        a.push_r("rax")
        a.mov_ri32("r11", Gen.K_STR)
        a.mov_mr("rax", "r11", 0)
        a.mov_rm("rsi", "rsp", 8)
        a.mov_rm("rcx", "rsi", 8)
        a.mov_mr("rax", "rcx", 8)
        a.mov_rm("rsi", "rsi", 24)
        a.lea_m("rdi", "rax", 16)
        a.mov_ri32("r8", 0)
        a.label(loop)
        a.cmp_rr("r8", "rcx")
        a.jcc("ae", done)
        a.mov_rmx("rax", "rsi", "r8", 8, 0)
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.cmp_ri32("r11", Gen.TAG_INT)
        a.jcc("ne", bytebad)
        a.sar_ri8("rax", 2)
        a.cmp_ri32("rax", 255)
        a.jcc("a", bytebad)
        a.mov_mr8("rdi", 0, 0)
        a.add_ri32("rdi", 1)
        a.add_ri32("r8", 1)
        a.jmp(loop)
        a.label(done)
        a.mov_ri32("rax", 0)
        a.mov_mr8("rdi", 0, 0)
        a.mov_rm("rdi", "rsp", 16)
        a.mov_ri32("rsi", 3)
        a.mov_ri32("rdx", ln)
        a.call("file_open")
        a.push_r("rax")
        a.mov_rr("rdi", "rax")
        a.mov_rm("rsi", "rsp", 8)
        a.mov_ri32("rdx", ln)
        a.call("file_write_all")
        a.mov_rm("rdi", "rsp", 0)
        a.call("file_close")
        a.add_ri32("rsp", 32)
        a.mov_ri32("rax", Gen.HS_NULL)
        end = self.new_tmp("wb")
        a.jmp(end)
        a.label(bytebad)
        self.raise_static("write_bytes wants a list of Ints 0..255", ln)
        a.label(bad)
        self.raise_static(msg, ln)
        a.label(end)
        a.label(end2)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _inline_append_bytes(self, fr, dest, args, ln):
        a = self.a
        msg = "append_bytes wants append_bytes(path, [Int 0..255]|bytes)"
        if len(args) != 2:
            raise HSErr(msg, ln)
        bad, bytebad, loop, done = (self.new_tmp("ab") for _ in range(4))
        listpath = self.new_tmp("ab")
        bytespath = self.new_tmp("ab")
        end2 = self.new_tmp("ab")
        self._load(fr, args[0], ln)
        a.push_r("rax")
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        a.jcc("ne", bad)
        a.test_rr("rax", "rax")
        a.jcc("e", bad)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_STR)
        a.jcc("ne", bad)
        self._load(fr, args[1], ln)
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.test_rr("r11", "r11")
        a.jcc("ne", bad)
        a.test_rr("rax", "rax")
        a.jcc("e", bad)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_LIST)
        a.jcc("e", listpath)
        if self.uses_bytes:
            a.cmp_ri32("r11", Gen.K_BYTES)
            a.jcc("e", bytespath)
        a.jmp(bad)
        if self.uses_bytes:
            a.label(bytespath)
            # Bytes consumer: no malloc, no packing, no list validation -
            # the object layout matches what file_write_all reads (len at
            # +8, payload at +16), so it goes straight through.
            a.push_r("rax")  # [rsp]=bytes, [rsp+8]=path
            a.mov_rm("rdi", "rsp", 8)
            a.mov_ri32("rsi", 2)
            a.mov_ri32("rdx", ln)
            a.call("file_open")
            a.push_r("rax")  # [rsp]=file, [rsp+8]=bytes, [rsp+16]=path
            a.mov_rr("rdi", "rax")
            a.mov_rm("rsi", "rsp", 8)
            a.mov_ri32("rdx", ln)
            a.call("file_write_all")
            a.mov_rm("rdi", "rsp", 0)
            a.call("file_close")
            a.add_ri32("rsp", 24)
            a.mov_ri32("rax", Gen.HS_NULL)
            a.jmp(end2)
        a.label(listpath)
        a.push_r("rax")
        a.mov_rm("rdi", "rax", 8)
        a.add_ri32("rdi", 24)
        a.call("x_malloc")
        a.push_r("rax")
        a.mov_ri32("r11", Gen.K_STR)
        a.mov_mr("rax", "r11", 0)
        a.mov_rm("rsi", "rsp", 8)
        a.mov_rm("rcx", "rsi", 8)
        a.mov_mr("rax", "rcx", 8)
        a.mov_rm("rsi", "rsi", 24)
        a.lea_m("rdi", "rax", 16)
        a.mov_ri32("r8", 0)
        a.label(loop)
        a.cmp_rr("r8", "rcx")
        a.jcc("ae", done)
        a.mov_rmx("rax", "rsi", "r8", 8, 0)
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.cmp_ri32("r11", Gen.TAG_INT)
        a.jcc("ne", bytebad)
        a.sar_ri8("rax", 2)
        a.cmp_ri32("rax", 255)
        a.jcc("a", bytebad)
        a.mov_mr8("rdi", 0, 0)
        a.add_ri32("rdi", 1)
        a.add_ri32("r8", 1)
        a.jmp(loop)
        a.label(done)
        a.mov_ri32("rax", 0)
        a.mov_mr8("rdi", 0, 0)
        a.mov_rm("rdi", "rsp", 16)
        a.mov_ri32("rsi", 2)
        a.mov_ri32("rdx", ln)
        a.call("file_open")
        a.push_r("rax")
        a.mov_rr("rdi", "rax")
        a.mov_rm("rsi", "rsp", 8)
        a.mov_ri32("rdx", ln)
        a.call("file_write_all")
        a.mov_rm("rdi", "rsp", 0)
        a.call("file_close")
        a.add_ri32("rsp", 32)
        a.mov_ri32("rax", Gen.HS_NULL)
        end = self.new_tmp("ab")
        a.jmp(end)
        a.label(bytebad)
        self.raise_static("append_bytes wants a list of Ints 0..255", ln)
        a.label(bad)
        self.raise_static(msg, ln)
        a.label(end)
        a.label(end2)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _inline_read_mem(self, fr, dest, args, ln):
        a = self.a
        if len(args) != 2:
            raise HSErr("read_mem wants read_mem(ptr, nbytes)", ln)
        self._load(fr, args[0], ln)
        self.check_int(lambda: self.raise_static(
            "read_mem wants read_mem(ptr, nbytes)", ln))
        a.sar_ri8("rax", 2)
        a.push_r("rax")
        self._load(fr, args[1], ln)
        self.check_int(lambda: self.raise_static(
            "read_mem wants read_mem(ptr, nbytes)", ln))
        a.sar_ri8("rax", 2)
        a.mov_rr("rsi", "rax")
        a.pop_r("rdi")
        lab_rmok = self.new_tmp("rm")
        a.test_rr("rsi", "rsi")
        a.jcc("ns", lab_rmok)
        self.raise_static("read_mem length must be >= 0", ln)
        a.label(lab_rmok)
        a.call("x_str_at")
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _js_entry(self, name, ln):
        key = self.js_entries.get(name)
        if key is None:
            raise HSErr("IR: json entry missing", ln)
        return self.flabel[key]

    def _js_finish(self, dest, ln, fr, parse=False):
        # rax = [err_or_null, payload]: payload to dest, else raise at ln
        # (transliterated Gen.js_finish verbatim).
        a = self.a
        lab_ok = self.new_tmp("js")
        a.mov_rm("r11", "rax", 24)
        a.mov_rm("r10", "r11", 0)
        a.cmp_ri32("r10", Gen.HS_NULL)
        a.jcc("e", lab_ok)
        a.mov_rr("rcx", "r10")
        if parse:
            pre = "json_parse failed: "
            a.push_r("rcx")
            a.lea_rip("rdi", self.rstr(pre))
            a.mov_ri32("rsi", len(pre))
            a.call("x_str_at")
            a.pop_r("rsi")
            a.mov_rr("rdi", "rax")
            a.call("x_str_cat")
            a.mov_rr("rdi", "rax")
        else:
            a.mov_rr("rdi", "rcx")
        a.mov_ri32("rsi", ln)
        a.jmp("hs_raise_msg")
        a.label(lab_ok)
        a.mov_rm("rax", "r11", 8)
        a.mov_mr("rbp", "rax", fr["slots"][dest])

    def _utf8_decode_call(self, fr, dest, args, ln):
        # transliterated Gen.ev_utf8_decode over temps: kind-check arg 1
        # (Str passes, Bytes converts through x_bytes_as_str), require a
        # Str mode when one is given, call the <json> u8_decode entry
        # with the call_js_entry convention, unwrap like _js_finish.
        a = self.a
        if len(args) < 1 or len(args) > 2:
            raise HSErr("utf8_decode wants utf8_decode(bytes)", ln)
        a.call(self._init_label(self.modtab["<json>"]))
        lab_str = self.new_tmp("u8")
        lab_go = self.new_tmp("u8")
        lab_bad = self.new_tmp("u8")
        lab_mok = self.new_tmp("u8")
        lab_mbad = self.new_tmp("u8")
        self._load(fr, args[0], ln)
        a.mov_rr("r11", "rax")
        a.and_ri32("r11", 3)
        a.jcc("ne", lab_bad)
        a.mov_rm("r11", "rax", 0)
        a.cmp_ri32("r11", Gen.K_STR)
        a.jcc("e", lab_str)
        if self.uses_bytes:
            a.cmp_ri32("r11", Gen.K_BYTES)
            a.jcc("ne", lab_bad)
            a.mov_rr("rdi", "rax")
            a.call("x_bytes_as_str")
        else:
            a.jmp(lab_bad)
        a.label(lab_str)
        a.jmp(lab_go)
        a.label(lab_bad)
        self.raise_static("utf8_decode wants utf8_decode(bytes)", ln)
        a.label(lab_go)
        a.push_r("rax")
        if len(args) == 2:
            self._load(fr, args[1], ln)
            a.mov_rr("r11", "rax")
            a.and_ri32("r11", 3)
            a.jcc("ne", lab_mbad)
            a.mov_rm("r11", "rax", 0)
            a.cmp_ri32("r11", Gen.K_STR)
            a.jcc("e", lab_mok)
            a.label(lab_mbad)
            self.raise_static("utf8_decode wants utf8_decode(bytes, mode)", ln)
            a.label(lab_mok)
        else:
            a.mov_ri64("rax", Gen.HS_NULL)
        a.push_r("rax")
        a.pop_r("rcx")
        a.pop_r("rdx")
        a.push_r("rax")
        a.push_r("rcx")
        a.push_r("rdx")
        a.push_r("rax")
        a.mov_ri32("rsi", ln)
        a.call(self._js_entry("u8_decode", ln))
        a.add_ri32("rsp", 32)
        self._js_finish(dest, ln, fr)

    def _json_call(self, fr, dest, name, args, ln):
        # transliterated Gen.ev_json over temps (same checks, messages,
        # lines; entries are normal merged IR funcs reached through the
        # shared call_js_entry convention).
        a = self.a
        if name == "utf8_decode":
            self._utf8_decode_call(fr, dest, args, ln)
            return
        want = {"json_parse": (1, "json_parse wants json_parse(str)"),
                "json_str": (1, "json_str wants json_str(x)"),
                "json_load": (1, "json_load wants json_load(path)"),
                "json_save": (2, "json_save wants json_save(path, x)")}[name]
        if len(args) != want[0]:
            raise HSErr(want[1], ln)
        a.call(self._init_label(self.modtab["<json>"]))
        lab_ok = self.new_tmp("js")
        lab_bad = self.new_tmp("js")
        lab_go = self.new_tmp("js")
        for ar in args:
            self._load(fr, ar, ln)
            a.push_r("rax")
        if name in ("json_parse", "json_load", "json_save"):
            for i in range(len(args)):
                if name == "json_save" and i == 1:
                    continue
                off = 8 * (len(args) - 1 - i)
                a.mov_rm("r11", "rsp", off)
                a.and_ri32("r11", 3)
                a.jcc("ne", lab_bad)
                a.mov_rm("r11", "rsp", off)
                a.mov_rm("r11", "r11", 0)
                a.cmp_ri32("r11", Gen.K_STR)
                a.jcc("ne", lab_bad)
            a.jmp(lab_go)
            a.label(lab_bad)
            self.raise_static(want[1], ln)
            a.label(lab_go)
        if name == "json_save":
            a.pop_r("rax")
            self.call_js_entry(self._js_entry("js_encode", ln), "rax", ln)
            self._js_finish(dest, ln, fr)
            a.push_r("rax")
            a.mov_rm("rdi", "rsp", 8)
            a.mov_ri32("rsi", 1)
            a.mov_ri32("rdx", ln)
            a.call("file_open")
            a.push_r("rax")
            a.mov_ri32("rdx", ln)
            a.mov_rm("rsi", "rsp", 8)
            a.mov_rm("rdi", "rsp", 0)
            a.call("file_write_all")
            a.mov_rm("rdi", "rsp", 0)
            a.add_ri32("rsp", 24)
            a.call("file_close")
            a.mov_ri64("rax", Gen.HS_NULL)
            a.mov_mr("rbp", "rax", fr["slots"][dest])
            return
        if name == "json_load":
            a.mov_rm("rdi", "rsp", 0)
            a.mov_ri32("rsi", 0)
            a.mov_ri32("rdx", ln)
            a.call("file_open")
            a.push_r("rax")
            a.mov_rr("rdi", "rax")
            a.mov_ri32("rdx", ln)
            a.call("file_read_all")
            a.push_r("rax")
            a.mov_rm("rdi", "rsp", 8)      # the File (one slot up)
            a.call("file_close")
            # stack: content, File, path. Pop the content FIRST; popping
            # after dropping a slot handed js_decode the closed File.
            a.pop_r("rax")
            a.add_ri32("rsp", 16)
            self.call_js_entry(self._js_entry("js_decode", ln), "rax", ln)
            self._js_finish(dest, ln, fr, parse=True)
            return
        a.pop_r("rax")
        if name == "json_parse":
            self.call_js_entry(self._js_entry("js_decode", ln), "rax", ln)
            self._js_finish(dest, ln, fr, parse=True)
            return
        self.call_js_entry(self._js_entry("js_encode", ln), "rax", ln)
        self._js_finish(dest, ln, fr)
        return

    def _ffi_sym(self, name):
        if name not in self.ffi_syms:
            self.ffi_syms.append(name)
        return self.ffi_syms.index(name)

    def _ffi_lib(self, lib, ln):
        import ctypes.util as _cu
        if lib is None:
            so = "libc.so.6"
        elif lib.endswith(".c"):
            raise HSErr(f"extern from '{lib}': a C source needs a C compiler; "
                        "xbuild calls none (pass a prebuilt .so)", ln)
        elif "/" in lib or lib.endswith(".so") or ".so." in lib:
            so = lib
        else:
            so = _cu.find_library(lib)
            if so is None:
                raise HSErr(f"cannot find ffi library '{lib}'", ln)
        if so not in self.ffi_libs:
            self.ffi_libs.append(so)
        return so

    def _ffi(self, fr, ins, ln):
        """extern call: tagged hs values -> C ABI (rdi rsi rdx rcx r8 r9),
        call through the GOT slot ld.so fills, convert rax back, then
        fflush(NULL) so C stdio and hs output stay in program order."""
        a = self.a
        name, pt, rt = ins["sym"], ins["ptypes"], ins["rtype"]
        nf = pt.count("F64")
        if len(pt) > 32:
            raise HSErr(f"ffi '{name}': xbuild passes at most 32 args", ln)
        owner = self._ffi_lib(ins["lib"], ln)
        if name == "fflush" and owner != "libc.so.6":
            raise HSErr("ffi: fflush is reserved for libc output ordering", ln)
        if name in self.ffi_owners and self.ffi_owners[name] != owner:
            raise HSErr(f"ffi '{name}': conflicting library owners", ln)
        self.ffi_owners[name] = owner
        gi = self._ffi_sym(name)
        fl = self._ffi_sym("fflush")
        for i, (pn, ft) in enumerate(zip(ins["pnames"], pt)):
            self._load(fr, pn, ln)
            msg = f"ffi '{name}' arg {i + 1} wants {ft}, got "
            lab_bad = self.new_tmp("ff")
            lab_after = self.new_tmp("ff")
            if ft == "F64":
                lab_fi, lab_fok = self.new_tmp("ff"), self.new_tmp("ff")
                a.mov_rr("r11", "rax")
                a.and_ri32("r11", 3)
                a.cmp_ri32("r11", Gen.TAG_INT)
                a.jcc("e", lab_fi)
                a.test_rr("r11", "r11")
                a.jcc("ne", lab_bad)
                a.mov_rm("r11", "rax", 0)
                a.cmp_ri32("r11", Gen.K_FLOAT)
                a.jcc("ne", lab_bad)
                a.mov_rm("rax", "rax", 8)
                a.jmp(lab_fok)
                a.label(lab_fi)
                a.sar_ri8("rax", 2)
                a.cvtsi2sd(0, "rax")
                a.movq_rx("rax", 0)
                a.label(lab_fok)
                a.push_r("rax")
            elif ft == "Str":
                lab_ok = self.new_tmp("ff")
                a.mov_rr("r11", "rax")
                a.and_ri32("r11", 3)
                a.test_rr("r11", "r11")
                a.jcc("ne", lab_bad)
                a.mov_rm("r11", "rax", 0)
                a.cmp_ri32("r11", Gen.K_STR)
                a.jcc("e", lab_ok)
                a.jmp(lab_bad)
                a.label(lab_ok)
                a.push_r("rax")
                a.mov_rm("rdi", "rax", 8)
                a.add_ri32("rdi", 24)
                a.call("x_malloc")           # zeroed: NUL terminator for free
                a.pop_r("rsi")
                a.mov_rm("rcx", "rsi", 8)
                a.add_ri32("rsi", 16)
                a.mov_rr("rdi", "rax")
                a.push_r("rax")
                self.copy_bytes()
            else:
                self.check_int(lambda lb=lab_bad: a.jmp(lb))
                if ft == "U64":
                    a.test_rr("rax", "rax")
                    a.jcc("s", lab_bad)
                a.sar_ri8("rax", 2)
                a.push_r("rax")
            a.jmp(lab_after)
            # bad argument (rax = the value): "... wants T, got <type>"
            a.label(lab_bad)
            a.mov_rr("rdi", "rax")
            a.call("x_tname")
            a.push_r("rax")
            a.lea_rip("rdi", self.rstr(msg))
            a.mov_ri32("rsi", len(msg.encode()))
            a.call("x_str_at")
            a.mov_rr("rdi", "rax")
            a.pop_r("rsi")
            a.call("x_str_cat")
            a.mov_rr("rdi", "rax")
            a.mov_rm("rsi", "rbp", fr["slots"]["%cline"])
            a.jmp("hs_raise_msg")
            a.label(lab_after)
        iregs = ["rdi", "rsi", "rdx", "rcx", "r8", "r9"]
        fi, ii = 0, 0
        stack_args = []
        for i, ft in enumerate(pt):
            offset = 8 * (len(pt) - 1 - i)
            if ft == "F64":
                if fi < 8:
                    a.mov_rm("rax", "rsp", offset)
                    a.movq_xr(fi, "rax")
                else:
                    stack_args.append(offset)
                fi += 1
            else:
                if ii < 6:
                    a.mov_rm(iregs[ii], "rsp", offset)
                else:
                    stack_args.append(offset)
                ii += 1

        def ccall(idx, nfl=0, offsets=None):
            if offsets is None:
                offsets = []
            save_offset = (8 * len(offsets) + 15) & ~15
            a.mov_rr("r10", "rsp")
            a.and_ri32("rsp", -16)
            a.sub_ri32("rsp", save_offset + 16)
            a.mov_mr("rsp", "r10", save_offset)
            for i, offset in enumerate(offsets):
                a.mov_rm("rax", "r10", offset)
                a.mov_mr("rsp", "rax", 8 * i)
            a.lea_rip("r11", "ffi_got_")
            a.mov_rm("r11", "r11", 8 * idx)
            a.mov_ri32("rax", nfl)
            a.call_r11()
            a.mov_rm("rsp", "rsp", save_offset)
        ccall(gi, min(nf, 8), stack_args)
        a.add_ri32("rsp", 8 * len(pt))
        if rt == "F64":
            a.movq_rx("rax", 0)
        a.push_r("rax")
        a.mov_ri32("rdi", 0)
        ccall(fl, 0, [])
        a.pop_r("rax")
        if rt == "F64":
            a.mov_rr("rdi", "rax")
            a.call("x_float_new")
        elif rt == "U0":
            a.mov_ri64("rax", Gen.HS_NULL)
        elif rt == "Str":
            lab_nn, lab_done = self.new_tmp("ff"), self.new_tmp("ff")
            lab_lt, lab_le = self.new_tmp("ff"), self.new_tmp("ff")
            a.test_rr("rax", "rax")
            a.jcc("ne", lab_nn)
            a.mov_ri64("rax", Gen.HS_NULL)
            a.jmp(lab_done)
            a.label(lab_nn)
            a.mov_rr("rdi", "rax")
            a.mov_ri32("rcx", 0)
            a.label(lab_lt)
            a.movzx_eax_mx("rdi", "rcx", 1, 0)
            a.test_rr("rax", "rax")
            a.jcc("e", lab_le)
            a.add_ri32("rcx", 1)
            a.jmp(lab_lt)
            a.label(lab_le)
            a.mov_rr("rsi", "rcx")
            a.call("x_str_at")
            a.label(lab_done)
        else:
            self.tag_box()
        a.mov_mr("rbp", "rax", fr["slots"][ins["dest"]])

    def _mkfunc(self, fr, dest, qname, ln):
        # transliterated Gen ex-def: captures evaluated in the defining
        # frame, Func = [kind][code][nparams][name][caps...].
        a = self.a
        child = self.allfuncs[qname]
        cfr = self.frames[qname]
        # A nested def that calls itself captures its own name. That slot
        # is still UNBOUND here (the stvar that binds the name comes after
        # this instruction), so the capture takes the object being built
        # instead of the frame -- the same value the name will hold.
        selfcap = cfr["caps"].index(child["dispname"]) \
            if child["dispname"] in cfr["caps"] else None
        for i, nm in enumerate(cfr["caps"]):
            if i == selfcap:
                continue
            self._load(fr, nm, ln)
            a.push_r("rax")
        n = len(cfr["caps"])
        a.mov_ri32("rdi", 8 * (4 + n))
        a.call("x_malloc")
        for i in reversed(range(n)):
            if i == selfcap:
                a.mov_mr("rax", "rax", 8 * (i + 4))
                continue
            a.pop_r("rcx")
            a.mov_mr("rax", "rcx", 8 * (i + 4))
        a.mov_ri32("rcx", Gen.K_FUNC)
        a.mov_mr("rax", "rcx", 0)
        a.lea_rip("rcx", self.flabel[qname])
        a.mov_mr("rax", "rcx", 8)
        a.mov_ri32("rcx", len(child["params"]))
        a.mov_mr("rax", "rcx", 16)
        a.push_r("rax")
        fname = child.get("xname", child["dispname"])
        a.lea_rip("rdi", self.rstr(fname))
        a.mov_ri32("rsi", len(fname.encode()))
        a.call("x_str_at")
        a.mov_rr("rcx", "rax")
        a.pop_r("rax")
        a.mov_mr("rax", "rcx", 24)
        a.mov_mr("rbp", "rax", fr["slots"][dest])
        # the name binding itself is a normal store done by the caller

    # ----- blocks and functions -----

    def _blabel(self, key, blab):
        if getattr(self, "_rawabi_emit", False):
            return f"{self.rawlabel[key]}_{blab}"
        return f"{self.flabel[key]}_{blab}"

    def _phi_moves(self, fr, from_lab, to_blk):
        ir = fr.get("iraw")
        for ins in to_blk["instrs"]:
            if ins["op"] != "phi":
                continue
            for al, at in ins["arms"]:
                if al == from_lab:
                    if ir is not None and ins["dest"] in ir:
                        self._raw_load(fr, at)
                    else:
                        self._load(fr, at, ins["line"])
                    self.a.mov_mr("rbp", "rax", fr["slots"][ins["dest"]])
                    break

    def _gc_point(self):
        if self.freestanding:
            return
        # safe point: collect when the allocator asked for it. rax is
        # saved around the flag test (x_gc itself saves every register).
        a = self.a
        skip = self.new_tmp("gcp")
        a.push_r("rax")
        a.mov_rm_rip("rax", "gc_pend_")
        a.test_rr("rax", "rax")
        a.pop_r("rax")
        a.jcc("e", skip)
        a.call("x_gc")
        a.label(skip)

    def _gc_heads(self, by):
        # labels targeted by a backward (or self) jump: loop headers
        c = getattr(self, "_gc_head_cache", None)
        if c is None:
            c = self._gc_head_cache = {}
        k = id(by)
        if k not in c:
            order = {lab: i for i, lab in enumerate(by)}
            heads = set()
            for lab, b in by.items():
                tm = b["term"]
                outs = []
                if tm["term"] == "jmp":
                    outs = [tm["to"]]
                elif tm["term"] == "br":
                    outs = [tm["then"], tm["els"]]
                for t in outs:
                    if order[t] <= order[lab]:
                        heads.add(t)
            c[k] = (by, heads)  # keep `by` alive so id() stays unique
        return c[k][1]

    def _emit_block(self, fr, key, blk, by):
        a = self.a
        a.label(self._blabel(key, blk["label"]))
        if self._gc_heads(by).__contains__(blk["label"]):
            self._gc_point()
        for ins in blk["instrs"]:
            op = ins["op"]
            ln = ins["line"]
            if op == "const":
                if ins["dest"] in fr.get("iraw", ()):
                    a.mov_ri64("rax", ins["val"])
                else:
                    self._const(ins["val"], ln)
                a.mov_mr("rbp", "rax", fr["slots"][ins["dest"]])
            elif op == "load":
                if ins["dest"] in fr["floattemps"]:
                    a.mov_ri32("rax", 0)  # dummy: inline call ignores it
                    a.mov_mr("rbp", "rax", fr["slots"][ins["dest"]])
                elif ins["dest"] in fr.get("deadloads", ()):
                    pass  # chain-only alias use: nothing to materialize
                elif self._alias_visible(fr, ins["name"]) is not None and \
                        fr["uses"].get(ins["dest"], []) and all(
                            u in {("attr", "obj"), ("print", "arg"),
                                  ("setattr", "obj"), ("stvar", "src"),
                                  ("stglobal", "src")} for u in
                            fr["uses"][ins["dest"]]):
                    pass  # copy-alias use: static only (aliases can be
                    # recorded mid-emission by an earlier copy)
                elif getattr(self, "_rawabi_emit", False) and \
                        ins["dest"] in fr.get("rawskips", ()):
                    pass  # cap load only feeding raw direct calls
                else:
                    iv = fr.get("ivars")
                    if getattr(self, "_rawabi_emit", False) and \
                            ins["name"] in fr["pmap"]:
                        a.mov_rm("rax", "rbp", fr["pmap"][ins["name"]])
                    elif iv is not None and ins["name"] in iv:
                        if fr["is_entry"]:
                            a.lea_rip("rax", self._glabel(ins["name"],
                                                          fr["mod"]))
                            a.mov_rm("rax", "rax", 0)
                        else:
                            a.mov_rm("rax", "rbp",
                                     fr["slots"][ins["name"]])
                    else:
                        self._load(fr, ins["name"], ln)
                    a.mov_mr("rbp", "rax", fr["slots"][ins["dest"]])
            elif op == "stvar":
                r = self._modref(fr, ins["src"])
                sub = None
                if r is not None and r[0] == "mod":
                    sub = r[1]
                elif r is not None:
                    rr = self._mod_attr(r[1], r[2], ln)
                    if rr[0] == "sub":
                        sub = rr[1]
                if sub is not None:
                    # module alias copy: rebind, no code (x64gen parity);
                    # a later plain write drops it again below.
                    fr.setdefault("aliases", {})[ins["name"]] = sub
                    continue
                iv = fr.get("ivars")
                if getattr(self, "_rawabi_emit", False) and \
                        ins["name"] in fr["pmap"]:
                    self._raw_load(fr, ins["src"])
                    a.mov_mr("rbp", "rax", fr["pmap"][ins["name"]])
                elif iv is not None and ins["name"] in iv:
                    self._raw_load(fr, ins["src"])
                    if fr["is_entry"]:
                        lab = self._glabel(ins["name"], fr["mod"])
                        a.lea_rip("rcx", lab)
                        a.mov_mr("rcx", "rax", 0)
                    else:
                        a.mov_mr("rbp", "rax", fr["slots"][ins["name"]])
                else:
                    self._load(fr, ins["src"], ln)
                    fr.get("aliases", {}).pop(ins["name"], None)
                    self._store(fr, ins["name"], ln)
            elif op == "stglobal":
                self._load(fr, ins["src"], ln)
                fr.get("aliases", {}).pop(ins["name"], None)
                lab = self._glabel(ins["name"], fr["mod"])
                a.lea_rip("rcx", lab)
                a.mov_mr("rcx", "rax", 0)
            elif op == "ffi":
                self._ffi(fr, ins, ln)
            elif op == "mkfunc":
                self._mkfunc(fr, ins["dest"], ins["func"], ln)
            elif op == "bin":
                self._bin(fr, ins["binop"], ins["l"], ins["r"], ln)
                a.mov_mr("rbp", "rax", fr["slots"][ins["dest"]])
            elif op == "un":
                self._un(fr, ins["unop"], ins["v"], ln)
                a.mov_mr("rbp", "rax", fr["slots"][ins["dest"]])
            elif op == "call":
                self._call(fr, ins["dest"], ins["fn"], ins["args"], ln)
            elif op == "print":
                self._print(fr, ins["args"], ln)
            elif op == "contract":
                self._contract(fr, ins, ln)
            elif op == "try_push":
                a.call("hs_try_push0")
                a.test_rr("rax", "rax")
                a.jcc("ne", self._blabel(key, ins["handler"]))
            elif op == "try_pop":
                a.call("hs_try_pop")
            elif op == "exc_str":
                a.call("hs_exc_str")
                a.mov_mr("rbp", "rax", fr["slots"][ins["dest"]])
            elif op == "exc_pop":
                a.call("hs_exc_pop")
            elif op == "unbind":
                # bound via stvar in the same function, so a slot exists;
                # at module level the binding lives in a data global.
                if ins["name"] in fr["slots"]:
                    a.mov_ri64("rax", Gen.HS_UNBOUND)
                    a.mov_mr("rbp", "rax", fr["slots"][ins["name"]])
                else:
                    lab = self._glabel(ins["name"], fr["mod"])
                    a.mov_ri64("rax", Gen.HS_UNBOUND)
                    a.lea_rip("rcx", lab)
                    a.mov_mr("rcx", "rax", 0)
            elif op == "reraise":
                a.call("hs_reraise")
            elif op == "import":
                for m in ins.get("_chain", []):
                    a.call(self._init_label(m))
            elif op == "attr":
                r = self._modref(fr, ins["obj"])
                basemod = None
                if r is not None and r[0] == "mod":
                    basemod = r[1]
                elif r is not None:
                    rr = self._mod_attr(r[1], r[2], ln)
                    if rr[0] != "sub":
                        raise HSErr("IR: attribute needs a direct m.attr "
                                    "chain", ln)
                    basemod = rr[1]
                if basemod is None:
                    raise HSErr("IR: attribute needs a direct m.attr "
                                "chain", ln)
                rr = self._mod_attr(basemod, ins["name"], ln)
                if rr[0] == "lab":
                    a.lea_rip("rax", rr[1])
                    a.mov_rm("rax", "rax", 0)
                    a.mov_mr("rbp", "rax", fr["slots"][ins["dest"]])
                else:
                    # submodule: no runtime value (x64gen parity); the
                    # temp is a phantom — any value-use fails at build.
                    fr.setdefault("phantoms", {})[ins["dest"]] = \
                        rr[1]["name"]
            elif op == "setattr":
                r = self._modref(fr, ins["obj"])
                target = None
                if r is not None and r[0] == "mod":
                    target = r[1]
                elif r is not None:
                    rr = self._mod_attr(r[1], r[2], ln)
                    if rr[0] != "sub":
                        raise HSErr("IR: attribute assignment only "
                                    "supported on modules (x64)", ln)
                    target = rr[1]
                else:
                    raise HSErr("IR: attribute assignment only supported "
                                "on modules (x64)", ln)
                rr = self._mod_attr(target, ins["name"], ln)
                if rr[0] is None or rr[0] != "lab":
                    raise HSErr(f"module '{target['name']}' is not a "
                                "first-class value in x64 subset (use "
                                "mod.attr)", ln)
                self._load(fr, ins["val"], ln)
                a.push_r("rax")
                a.lea_rip("rcx", rr[1])
                a.pop_r("rax")
                a.mov_mr("rcx", "rax", 0)
            elif op == "build_list":
                self._build_list(fr, ins["dest"], ins["items"], ln)
            elif op == "build_dict":
                self._build_dict(fr, ins["dest"], ins["pairs"], ln)
            elif op == "index":
                self._index(fr, ins["dest"], ins["obj"], ins["idx"], ln)
            elif op == "slice":
                self._slice(fr, ins["dest"], ins["obj"], ins["start"],
                            ins["stop"], ln)
            elif op == "setindex":
                self._setindex(fr, ins["obj"], ins["idx"], ins["val"], ln)
            elif op == "iterseq":
                self._iterseq(fr, ins["dest"], ins["src"], ln)
            elif op == "phi":
                pass  # lowered as moves on incoming edges, not here
            elif op == "sconst":
                self._sconst(fr, ins["dest"], ins["stype"], ins["val"], ln)
            elif op == "sload":
                self._sload(fr, ins["dest"], ins["name"], ln)
            elif op == "sdecl":
                self._sdecl(fr, ins["name"], ins["src"], ln)
            elif op == "sset":
                self._sset(fr, ins["name"], ins["src"], ln)
            elif op == "sstore":
                self._sstore(fr, ins["ptr"], ins["val"], ln)
            elif op == "sfstore":
                self._sfstore(fr, ins["obj"], ins["name"], ins["idx"],
                              ins["val"], ln)
            elif op == "sbin":
                self._sbin(fr, ins["dest"], ins["binop"], ins["l"],
                           ins["r"], ln)
            elif op == "sun":
                self._sun(fr, ins["dest"], ins["unop"], ins["v"], ln)
            elif op == "scall":
                self._scall(fr, ins["dest"], ins["name"], ins["args"], ln)
            elif op == "svarptr":
                self._svarptr(fr, ins["dest"], ins["conv"], ins["var"], ln)
            elif op == "sderef":
                self._sderef(fr, ins["dest"], ins["v"], ln)
            elif op == "sfield":
                self._sfield(fr, ins["dest"], ins["obj"], ins["name"],
                             ins["idx"], ln)
            elif op == "box":
                self._sbox(fr, ins["dest"], ins["src"], ln)
            elif op == "sraw":
                self._sraw(fr, ins["dest"], ins["src"], ln)
            elif op == "snz":
                ir = fr.get("iraw")
                if ir is not None and ins["src"] in ir:
                    self._raw_load(fr, ins["src"])
                else:
                    self._load(fr, ins["src"], ln)
                a.test_rr("rax", "rax")
                a.setcc_al("ne")
                a.movzx_eax_al()
                a.mov_mr("rbp", "rax", fr["slots"][ins["dest"]])
            elif op == "sstr":
                raise HSErr("strings not allowed in unsafe (use unsafe: "
                            "outside)", ln)
            elif op == "serr":
                raise HSErr(ins["xmsg"], ln)
            elif op == "ssizeof":
                from interp import HS_STRUCTS
                st = ins["stype"]
                if st not in ("I64", "U64", "Ptr") and st not in HS_STRUCTS:
                    raise HSErr(f"unknown struct '{st}'", ln)
                a.mov_ri32("rax", 8 if st in ("I64", "U64", "Ptr")
                           else HS_STRUCTS[st]["size"])
                a.mov_mr("rbp", "rax", fr["slots"][ins["dest"]])
            else:
                raise HSErr(f"IR: '{op}' not in irx64 subset yet", ln)
        tm = blk["term"]
        ln = tm["line"]
        if tm["term"] == "jmp":
            self._phi_moves(fr, blk["label"], by[tm["to"]])
            a.jmp(self._blabel(key, tm["to"]))
        elif tm["term"] == "br":
            ir = fr.get("iraw")
            lab_e = self.new_tmp("bre")
            if ir is not None and tm["cond"] in ir:
                self._raw_load(fr, tm["cond"])
                a.test_rr("rax", "rax")
                a.jcc("e", lab_e)
            else:
                self._load(fr, tm["cond"], ln)
                if self._is_raw_temp(fr, tm["cond"]):
                    # unsafe conditions are raw words (sev `!= 0`): plain
                    # test, not the tagged truthiness path (raw 0 must be
                    # falsy; the tag check would misread it).
                    a.test_rr("rax", "rax")
                    a.jcc("e", lab_e)
                else:
                    self.truthy_br(lab_e)
            self._phi_moves(fr, blk["label"], by[tm["then"]])
            a.jmp(self._blabel(key, tm["then"]))
            a.label(lab_e)
            self._phi_moves(fr, blk["label"], by[tm["els"]])
            a.jmp(self._blabel(key, tm["els"]))
        elif tm["term"] == "ret":
            if getattr(self, "_rawabi_emit", False):
                if tm["val"] is None:
                    raise HSErr("IR: raw-abi function needs a value on "
                                "every return", ln)
                self._raw_load(fr, tm["val"])
            elif tm["val"] is not None:
                self._load(fr, tm["val"], ln)
            elif key == "<main>":
                a.mov_ri32("rax", 0)  # hosted exit code, like emit_main
            else:
                a.mov_ri64("rax", Gen.HS_NULL)
            if key != "<main>":
                self.cs_pop()
            a.mov_rr("rsp", "rbp")
            a.pop_r("rbp")
            a.ret()
        elif tm["term"] == "raise":
            if tm["src"] is not None:
                self._load(fr, tm["src"], ln)
                lab_rstr = self.new_tmp("rz")
                a.mov_rr("r11", "rax")
                a.and_ri32("r11", 3)
                a.test_rr("r11", "r11")
                lab_rbad = self.new_tmp("rz")
                a.jcc("ne", lab_rbad)
                a.mov_rm("r11", "rax", 0)
                a.cmp_ri32("r11", Gen.K_STR)
                a.jcc("e", lab_rstr)
                a.label(lab_rbad)
                self.raise_static("raise wants Str", ln)
                a.label(lab_rstr)
                a.mov_rm("rsi", "rax", 8)
                a.lea_m("rdi", "rax", 16)
                a.mov_ri32("rdx", ln)
                a.call("hs_error")
            else:
                a.call("hs_reraise")
        else:
            raise HSErr("IR: bad terminator", ln)

    def _emit_initfunc(self, modrec):
        # guarded one-time module body (shape mirrors emit_mod_init):
        # flag check, frame setup, entry blocks, done label.
        ekey = self.mod_entries[modrec["name"]]
        fdef = self.allfuncs[ekey]
        fr = self.frames[ekey]
        a = self.a
        done = self._init_done_label(modrec)
        a.data_label(done)
        a.data_qword(0)
        a.label(self._init_label(modrec))
        a.lea_rip("rax", done)
        a.mov_rm("rcx", "rax", 0)
        a.test_rr("rcx", "rcx")
        lab_done = self.new_tmp("mi")
        a.jcc("ne", lab_done)
        a.mov_ri32("rcx", 1)
        a.mov_mr("rax", "rcx", 0)
        a.push_r("rbp")
        a.mov_rr("rbp", "rsp")
        if fr["nloc"]:
            a.sub_ri32("rsp", 8 * fr["nloc"])
        self.frame_init_unbound(fr["nloc"])
        by = {b["label"]: b for b in fdef["blocks"]}
        for blk in fdef["blocks"]:
            self._emit_block(fr, ekey, blk, by)
        a.label(lab_done)
        a.ret()

    def _emit_ifunc(self, key):
        fdef = self.allfuncs[key]
        fr = self.frames[key]
        a = self.a
        self._rawabi_emit = False
        if key == "<main>":
            a.label("hs_main")
        else:
            a.label(self.flabel[key])
        self._emit_frame_body(key, fdef, fr)
        if key in getattr(self, "rawabi", ()):
            saved = (fr["iraw"], fr["ivars"], fr["rawcalls"])
            fr["iraw"], fr["ivars"], fr["rawcalls"] = \
                fr["iraw_r"], fr["ivars_r"], fr["rawcalls_r"]
            self._rawabi_emit = True
            a.label(self.rawlabel[key])
            self._emit_frame_body(key, fdef, fr)
            self._rawabi_emit = False
            fr["iraw"], fr["ivars"], fr["rawcalls"] = saved

    def _emit_frame_body(self, key, fdef, fr):
        a = self.a
        a.push_r("rbp")
        a.mov_rr("rbp", "rsp")
        if key != "<main>":
            # the frame an uncaught error reports; the call line is in rsi
            self.cs_push(fdef.get("dispname") or key, self.cs_file_ir(key))
        if fr["nloc"]:
            a.sub_ri32("rsp", 8 * fr["nloc"])
        a.mov_rr("r10", "rsi")           # caller line (ffi errors report it)
        self.frame_init_unbound(fr["nloc"])
        if "%cline" in fr["slots"]:
            a.mov_mr("rbp", "r10", fr["slots"]["%cline"])
        self._gc_point()
        by = {b["label"]: b for b in fdef["blocks"]}
        for blk in fdef["blocks"]:
            self._emit_block(fr, key, blk, by)

    def sev(self, e, sc, mod):
        if e.get("t") == "irtemp":
            self._load(self._kernel_frame, e["ref"], e["line"])
            if getattr(self, "_kernel_raw_dynamic", False):
                self.a.sar_ri8("rax", 2)
            return
        return Gen.sev(self, e, sc, mod)

    def ev(self, e, sc, mod):
        if e.get("t") == "irtemp":
            self._load(self._kernel_frame, e["ref"], e["line"])
            return
        return Gen.ev(self, e, sc, mod)

    def emit_main(self, mod):
        if not self.freestanding:
            return Gen.emit_main(self, mod)
        self.emit_longmode_tail(mod)
        inits = {ek for mp, ek in self.mod_entries.items() if mp != ""}
        for key in self.allorder:
            if key not in inits:
                self._emit_ifunc(key)
        for rec in self.modtab.values():
            if not rec.get("shell"):
                self._emit_initfunc(rec)
        self.a.label("hs_kernel_main")
        self.a.jmp("hs_main")

    def build_kernel_image(self):
        if not self.freestanding:
            raise HSErr("kernel image requires freestanding generator", 1)
        self._plan()
        for nm in sorted(self.mglob):
            self._glabel(nm, "")
        mod = {"name": "<main>", "prog": [], "pfx": "ir",
               "scope": Gen.Scope(), "dir": self.prog_dir}
        return Gen.build_image(self, mod)

    # ----- image -----

    def build_ir_image(self):
        self.a.data_label("gc_data_lo")
        self.a.data_label("cs_depth_")
        self.a.data_qword(0)
        self.a.data_label("cs_ring_")
        self.a.data_bytes(b"\0" * (Gen.CS_RING * 64))
        self._plan()
        # Closed-world Bytes scan (mirrors Gen.scan_uses_bytes): the IR is
        # fully parsed and classified by _plan, before any emission. Any
        # read_bytes reference that does not resolve to a user binding
        # ("bound"/"cap"/"global") can only mean the builtin - the sole
        # K_BYTES producer - so enable the Bytes runtime conservatively.
        for _key, _fr in self.frames.items():
            _res = _fr.get("res", {})
            if any(_res.get(_p) in ("builtin", "novalue", "auto")
                   for _p in Gen.BYTES_PRODUCERS):
                self.uses_bytes = True
                break
        for nm in sorted(self.mglob):
            self._glabel(nm, "")
        inits = {ek for mp, ek in self.mod_entries.items() if mp != ""}
        for key in self.allorder:
            if key in inits:
                continue  # module bodies emit guarded, on import
            self._emit_ifunc(key)
        for _dotted, rec in self.modtab.items():
            if not rec.get("shell"):
                self._emit_initfunc(rec)
        a = self.a
        self.emit_trace_printer({"name": "<main>",
                                 "path": getattr(self, "prog_path", None)})
        # _start: same contract as Gen.emit_main's tail
        a.label("_start")
        a.mov_rm("rdi", "rsp", 0)
        a.lea_rip("rax", "cmd_argc_")
        a.mov_mr("rax", "rdi", 0)
        a.lea_m("rax", "rsp", 8)
        a.lea_rip("rcx", "cmd_argv_")
        a.mov_mr("rcx", "rax", 0)
        a.and_ri32("rsp", -16)
        a.mov_mr_rip("gc_stk_", "rsp")
        # runaway recursion: report instead of dying on SIGSEGV. Costs nothing
        # per call (a guard compare cost ~15% on fib). rt_sigaction needs
        # SA_RESTORER on x86-64; the handler never returns, so the restorer
        # is just a valid address. Unknown syscalls (kernel user mode)
        # return -ENOSYS, which is harmless here.
        a.lea_rip("rdi", "segv_stack_")
        a.lea_rip("rax", "segv_ss_")
        a.mov_mr("rax", "rdi", 0)          # ss_sp
        a.mov_ri32("rdi", 0)
        a.mov_mr("rax", "rdi", 8)          # ss_flags (+pad)
        a.mov_ri32("rdi", 8192)
        a.mov_mr("rax", "rdi", 16)         # ss_size
        a.mov_rr("rdi", "rax")
        a.mov_ri32("rsi", 0)
        a.mov_ri32("rax", 131)             # sigaltstack
        a.syscall()
        a.lea_rip("rax", "segv_sa_")
        a.lea_rip("rdi", "segv_handler")
        a.mov_mr("rax", "rdi", 0)          # sa_handler
        a.mov_ri64("rdi", 0x8C000004)      # +SA_RESETHAND
        a.mov_mr("rax", "rdi", 8)
        a.lea_rip("rdi", "segv_rest")
        a.mov_mr("rax", "rdi", 16)         # sa_restorer
        a.mov_ri32("rdi", 0)
        a.mov_mr("rax", "rdi", 24)         # sa_mask
        a.mov_ri32("rdi", 11)              # SIGSEGV
        a.mov_rr("rsi", "rax")
        a.mov_ri32("rdx", 0)
        a.mov_ri32("r10", 8)
        a.mov_ri32("rax", 13)              # rt_sigaction
        a.syscall()
        a.call("hs_main")
        a.mov_rr("rdi", "rax")
        a.mov_ri32("rax", 60)
        a.syscall()
        # SIGSEGV handler (rsi = siginfo, rdx = ucontext): a fault within 64KB
        # of the faulting rsp is runaway recursion (exit 70, like interp and
        # native: it died rather than saying it failed); any other fault
        # re-raises.
        msg1 = "error: stack overflow (recursion too deep)\n"
        a.label("segv_handler")
        a.mov_rm("rax", "rsi", 16)         # si_addr
        a.mov_rm("rcx", "rdx", 160)        # uc_mcontext.gregs[REG_RSP]
        a.mov_rr("rdx", "rax")
        a.sub_rr("rdx", "rcx")             # addr - rsp (wraps when below)
        a.add_ri32("rdx", 65536)
        a.cmp_ri32("rdx", 131072)
        a.jcc("a", "segv_other")
        a.jmp("segv_stack_out")
        a.label("segv_other")
        # not recursion: return, so the default action re-raises SIGSEGV
        # (SA_RESETHAND) and the process dies exactly as a native one would
        a.ret()
        a.label("segv_rest")
        a.mov_ri32("rax", 15)
        a.syscall()
        a.label("segv_stack_out")
        a.lea_rip("rsi", self.rstr(msg1))
        a.mov_ri32("rdx", len(msg1))
        a.mov_ri32("rdi", 2)
        a.mov_ri32("rax", 1)
        a.syscall()
        # the same trace an ordinary uncaught error prints, with the innermost
        # frame's own call line standing in for the line a fault does not have
        a.mov_ri32("rdi", 0)
        a.call("hs_print_trace")
        a.mov_ri32("rdi", 70)
        a.mov_ri32("rax", 60)
        a.syscall()
        a.mov_ri32("r8", 70)
        a.label("segv_out")
        a.mov_ri32("rdi", 2)
        a.mov_ri32("rax", 1)
        a.syscall()
        a.mov_rr("rdi", "r8")
        a.mov_ri32("rax", 60)
        a.syscall()
        self.emit_runtime()
        self.emit_fatal_line()
        self.emit_err_builders()
        if self.exc_used:
            self.emit_exc_runtime()
        # builtin-value stubs evaluate synthetic AST and need a real Scope
        # chain + module dict (only for name resolution, never emitted)
        _stubmod = {"name": "<main>", "pfx": "ir", "scope": Gen.Scope()}
        self.emit_builtin_runtime(_stubmod)
        self.emit_str_table()
        # print buffer + bump allocator state in data (hosted values,
        # copied from Gen.build_image)
        a.data_label("pbuf_")
        a.data_bytes(b"\0" * 32)
        a.data_label("pbuf_e")
        a.data_label("nbuf_")
        a.data_bytes(b"\0" * 32)
        a.data_label("nbuf_e")
        a.data_label("bump_ptr_")
        a.data_qword(0)
        a.data_label("bump_end_")
        a.data_qword(0)
        if self.exc_used:
            # exception handler stack + active-error value stack
            a.data_label("exc_depth")
            a.data_qword(0)
            a.data_label("exc_frames")
            a.data_bytes(b"\0" * (Gen.EXC_FRSZ * Gen.EXC_MAX))
            a.data_label("exc_vlen")
            a.data_qword(0)
            a.data_label("exc_vals")
            a.data_bytes(b"\0" * (Gen.EXC_VSZ * Gen.EXC_VMAX))
        a.data_label("gc_data_hi")
        import gcrt
        a.data_label("segv_ss_")
        a.data_bytes(b"\0" * 24)
        a.data_label("segv_sa_")
        a.data_bytes(b"\0" * 32)
        a.data_label("segv_stack_")
        a.data_bytes(b"\0" * 8192)
        gcrt.gc_data(a)
        a.label("sp_")
        a.code += b" "
        a.label("nl_")
        a.code += b"\n"
        a.label("wspace_")
        ws = bytearray(256)
        for c in b" \t\n\v\f\r\x1c\x1d\x1e\x1f":
            ws[c] = 1
        a.code += bytes(ws)
        if getattr(self, "sections_only", False):
            if self.ffi_syms:
                if not getattr(self, "allow_extern_sections", False):
                    raise HSErr("jit: extern symbols are not supported", 1)
                a.data_label("ffi_got_")
                a.data_bytes(b"\0" * (8 * len(self.ffi_syms)))
            return {"code": bytes(self.a.code), "data": bytes(self.a.data),
                    "entry": self.a.labels["_start"]}
        from x64 import layout, pack, layout_dyn, pack_dyn
        if self.ffi_syms:
            # dynamically linked image: ld.so + libc fill the GOT slots
            a.data_label("ffi_got_")
            a.data_bytes(b"\0" * (8 * len(self.ffi_syms)))
            lo = layout_dyn(len(self.a.code), len(self.a.data))
            code = self.a.resolve(lo["text_vaddr"], lo["data_vaddr"])
            libs = ["libc.so.6"] + [l for l in self.ffi_libs if l != "libc.so.6"]
            return pack_dyn(code, bytes(self.a.data),
                            self.a.labels["_start"], lo, libs,
                            self.ffi_syms, self.a.data_labels["ffi_got_"])
        lo = layout(len(self.a.code), len(self.a.data))
        code = self.a.resolve(lo["text_vaddr"], lo["data_vaddr"])
        start_off = self.a.labels["_start"]
        return pack(code, bytes(self.a.data), start_off, lo)

    def build_ir_sections(self):
        self.sections_only = True
        return self.build_ir_image()

    def build_ir_extern_sections(self):
        self.allow_extern_sections = True
        return self.build_ir_sections()


def build_irx64(prog_path, out_path):
    import os as _os
    interp.reset_parse_state()
    try:
        with open(prog_path, encoding="utf-8") as f:
            src = f.read()
    except OSError as e:
        print(f"error: cannot read {prog_path}: {e.strerror or e}",
              file=sys.stderr)
        return 1
    try:
        prog = interp.parse_program(src)
        # B72b: the same static scan the C route and the CLI run.
        import hs as _hs
        _hs.scan_program(prog, prog_path)
        irm = IR.build_module(prog)
        IR.verify_module(irm)
    except HSErr as e:
        print(str(e), file=sys.stderr)
        return 1
    g = GenIR(irm, _os.path.dirname(_os.path.abspath(prog_path)), False,
              prog_path)
    try:
        img = g.build_ir_image()
    except HSErr as e:
        print(str(e), file=sys.stderr)
        return 1
    with open(out_path, "wb") as f:
        f.write(img)
    _os.chmod(out_path, 0o755)
    print(f"ok: irx64 -> {out_path} ({len(img)} bytes, via IR, no gcc)")
    return 0


if __name__ == "__main__":
    import sys as _sys
    if len(_sys.argv) < 2:
        print("usage: irx64.py prog.holy [-o out]", file=_sys.stderr)
        _sys.exit(2)
    prog = _sys.argv[1]
    out = prog.rsplit(".", 1)[0] + ".irx64"
    if "-o" in _sys.argv:
        out = _sys.argv[_sys.argv.index("-o") + 1]
    _sys.exit(build_irx64(prog, out))
