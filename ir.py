#!/usr/bin/env python3
"""holyshit IR: architecture-neutral flat CFG built from the interp AST.

    python3 ir.py prog.holy [args...]   # execute via the IR (reference check)

Every backend (x86-64 now, ARM64 later, JIT later) will consume this IR
instead of reading AST. `interp.py` stays the parser + reference
semantics; this module must be byte-identical to it on stdout/stderr/rc.

Design: expression temporaries are pure SSA (`%1`, `%2`, ...); source
variables live in frames (`stvar`/`load`, like memory). Control flow is
explicit blocks. That split is deliberate: no mem2reg yet (Task 3), so
closures, forward refs and path-dependent definedness all behave exactly
like interp by construction.

Subset (Tasks 1-2): num/str/var, list/dict literals, index/slice,
setindex, bin (arith/cmp/bitwise/and/or), not/neg/unot, call, print, set,
def/return, global, if/elif/else, while/for/break/continue, pass. Anything
else fails fast with `IR: unsupported '<t>'` so gaps are loud, never silent.

Deliberate divergences from interp (both rc=1, different stderr):
`break`/`continue` outside a loop and top-level `return` are clean
`error:` lines here; interp lets BreakExc/ContinueExc/ReturnExc escape
as a Python traceback. Matching a traceback byte-for-byte would couple
the IR to interp.py's file layout, so the IR defines the sane behavior.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import interp
from interp import HSErr, HSOvf, chk62

# Builtins the IR runtime reuses verbatim (same function objects as interp,
# so messages match by construction). Anything else fails at call time.
IR_BUILTINS = {"len", "str", "int", "float", "range", "append",
               "split", "find", "join", "has", "contains", "keys", "values",
               "exit"}

# read_mem is special: it reads the *simulated* memory, so the IR needs
# its own copy bound to _US_MEM (reusing interp's would read the wrong
# image).
def _b_read_mem(args, ln):
    if len(args) != 2 or not is_int(args[0]) or not is_int(args[1]):
        raise HSErr("read_mem wants read_mem(ptr, nbytes)", ln)
    p, n = args
    if n < 0:
        raise HSErr("read_mem length must be >= 0", ln)
    if n == 0:
        return ""
    _us_check(p, n, ln)
    return bytes(_US_MEM[p:p + n]).decode("latin-1")


def _n(op, line, **kw):
    d = {"op": op, "line": line}
    d.update(kw)
    return d


def _t(term, line, **kw):
    d = {"term": term, "line": line}
    d.update(kw)
    return d


# ---------- builder: AST -> flat CFG ----------

class _FuncBuild:
    def __init__(self, b, name, params, dispname, ast=None):
        self.b = b
        self.name = name
        self.dispname = dispname
        self.params = list(params)
        self.ast = ast if ast is not None else []
        self.blocks = []
        self.tmp = 0
        self.cur = None
        self.loops = []  # {header_exit...}: {"header": blk, "exit": blk}
        self.gnames = set()
        self.ux = 0  # >0 inside unsafe: blocks (lexical, like interp)
        self.exceptdepth = 0
        # try/finally stack: [(fbody_stmts, owner_id, loopdepth)] innermost
        # last. Mirrors x64gen._fin_stack for abrupt-exit inlining.
        self.trystack = []
        self.finactive = set()
        self.sdecl = set()

    def block(self, hint):
        lab = f"b_{hint}_{len(self.blocks)}"
        blk = {"label": lab, "instrs": [], "term": None}
        self.blocks.append(blk)
        return blk

    def start(self, blk):
        self.cur = blk

    def temp(self):
        self.tmp += 1
        return f"%{self.tmp}"

    def emit(self, ins):
        assert self.cur is not None and self.cur["term"] is None
        self.cur["instrs"].append(ins)

    def end(self, term):
        assert self.cur is not None and self.cur["term"] is None
        self.cur["term"] = term
        self.cur = None

    def alive(self):
        if self.cur is None:
            self.start(self.block("dead"))


class Builder:
    def __init__(self, pfx=""):
        self.funcs = {}
        self.order = []
        self.pfx = pfx

    def build(self, prog, pfx=""):
        pfx = pfx or self.pfx
        fb = _FuncBuild(self, f"{pfx}<main>", [], "<main>", ast=prog)
        entry = fb.block("entry")
        fb.start(entry)
        self._body(fb, prog)
        if fb.cur is not None:
            fb.end(_t("ret", prog[-1]["line"] if prog else 0, val=None))
        fn = {"name": f"{pfx}<main>", "dispname": "<main>", "params": [],
              "blocks": fb.blocks, "entry": entry["label"],
              "globals": sorted(fb.gnames)}
        self.funcs[f"{pfx}<main>"] = fn
        self.order.append(f"{pfx}<main>")
        return {"funcs": self.funcs, "order": self.order,
                "entry": f"{pfx}<main>"}

    # ----- statements -----

    def _body(self, fb, stmts):
        for s in stmts:
            fb.alive()
            self._stmt(fb, s)

    def _finallies(self, fb, ln, for_break=False):
        # Inline pending finally bodies, innermost first (mirrors
        # x64gen._emit_finallies), then pop every exited try region.
        # return exits every enclosing try; break/continue only those
        # inside the current loop.
        nloops = len(fb.loops)
        for entry in reversed(fb.trystack):
            if for_break and entry["loopdepth"] != nloops:
                continue
            fbody = entry["fbody"]
            if fbody is not None and id(fbody) not in fb.finactive:
                fb.finactive.add(id(fbody))
                try:
                    self._body(fb, fbody)
                finally:
                    fb.finactive.discard(id(fbody))
            if fb.cur is not None:
                if not entry.get("caught") or entry.get("handler_guard"):
                    fb.emit(_n("try_pop", ln))
                if entry.get("caught"):
                    fb.emit(_n("exc_pop", ln))

    def _stmt(self, fb, s):
        t = s["t"]
        ln = s["line"]
        if t == "pass":
            return
        if t == "unsafe":
            fb.ux += 1
            try:
                self._body(fb, s["body"])
            finally:
                fb.ux -= 1
            return
        if t == "struct":
            return  # layouts registered at parse; no runtime code
        if t == "udecl":
            init = self._sexpr(fb, s["init"]) if s["init"] is not None \
                else None
            if init is None:
                init = fb.temp()
                fb.emit(_n("sconst", ln, dest=init, stype=s["utype"], val=0))
            fb.emit(_n("sdecl", ln, name=s["name"], utype=s["utype"],
                       src=init))
            fb.sdecl.add(s["name"])
            return
        if t == "store":
            pv = self._sexpr(fb, s["ptr"])
            vv = self._sexpr(fb, s["val"])
            fb.emit(_n("sstore", ln, ptr=pv, val=vv))
            return
        if t == "fstore":
            obj = self._sexpr(fb, s["obj"])
            idx = self._sexpr(fb, s["idx"]) if s["idx"] is not None else None
            vv = self._sexpr(fb, s["val"])
            fb.emit(_n("sfstore", ln, obj=obj, name=s["name"], idx=idx,
                       val=vv))
            return
        if t == "global":
            fb.gnames.update(s["names"])
            return
        if t == "set":
            if fb.ux:
                v = self._sexpr(fb, s["val"])
                fb.emit(_n("sset", ln, name=s["name"], src=v))
            elif s["name"] in fb.sdecl:
                v = self._expr(fb, s["val"])
                fb.emit(_n("dset", ln, name=s["name"], src=v))
            else:
                v = self._expr(fb, s["val"])
                if s["name"] in fb.gnames:
                    fb.emit(_n("stglobal", ln, name=s["name"], src=v))
                else:
                    fb.emit(_n("stvar", ln, name=s["name"], src=v))
            return
        if t == "expr":
            if fb.ux:
                self._sexpr(fb, s["val"])
            else:
                self._expr(fb, s["val"])
            return
        if t == "print":
            if fb.ux:
                args = []
                for a in s["args"]:
                    if a["t"] == "str":
                        d = fb.temp()
                        fb.emit(_n("sstr", ln, dest=d, val=a["val"]))
                        args.append(d)
                    else:
                        v = self._sexpr(fb, a)
                        b = fb.temp()
                        fb.emit(_n("box", ln, dest=b, src=v))
                        args.append(b)
            else:
                args = [self._expr(fb, a) for a in s["args"]]
            fb.emit(_n("print", ln, args=args))
            return
        if t == "return":
            if s["val"] is not None:
                if fb.ux:
                    v = self._sexpr(fb, s["val"])
                    b = fb.temp()
                    fb.emit(_n("box", ln, dest=b, src=v))
                    v = b
                else:
                    v = self._expr(fb, s["val"])
            else:
                v = None
            self._finallies(fb, ln)
            if fb.cur is None:
                return  # a finally already transferred control
            self._ret(fb, ln, v)
            return
        if t == "break":
            if not fb.loops:
                raise HSErr("break outside loop", ln)
            self._finallies(fb, ln, for_break=True)
            if fb.cur is None:
                return
            fb.end(_t("jmp", ln, to=fb.loops[-1]["exit"]["label"]))
            return
        if t == "continue":
            if not fb.loops:
                raise HSErr("continue outside loop", ln)
            self._finallies(fb, ln, for_break=True)
            if fb.cur is None:
                return
            lp = fb.loops[-1]
            to = lp["incr"]["label"] if lp["incr"] is not None else \
                lp["header"]["label"]
            fb.end(_t("jmp", ln, to=to))
            return
        if t == "def":
            self._def(fb, s)
            return
        if t == "if":
            self._if(fb, s)
            return
        if t == "while":
            self._while(fb, s)
            return
        if t == "for":
            self._for(fb, s)
            return
        if t == "extern":
            self._extern(fb, s)
            return
        if t == "try":
            self._try(fb, s)
            return
        if t == "raise":
            if s["val"] is None:
                if not fb.exceptdepth:
                    raise HSErr("raise without active exception", ln)
                fb.end(_t("raise", ln, src=None))
            else:
                v = self._expr(fb, s["val"])
                fb.end(_t("raise", ln, src=v))
            return
        if t == "import":
            import re as _re
            if not _re.match(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_]"
                             r"[A-Za-z0-9_]*)*$", s["name"]):
                raise HSErr(f"bad module name '{s['name']}'", ln)
            fb.emit(_n("import", ln, name=s["name"]))
            return
        if t == "setindex":
            obj = self._expr(fb, s["obj"])
            idx = self._expr(fb, s["idx"])
            val = self._expr(fb, s["val"])
            fb.emit(_n("setindex", ln, obj=obj, idx=idx, val=val))
            return
        if t == "setattr":
            obj = self._expr(fb, s["obj"])
            val = self._expr(fb, s["val"])
            fb.emit(_n("setattr", ln, obj=obj, name=s["name"], val=val))
            return
        raise HSErr(f"IR: unsupported '{t}'", ln)

    def _extern(self, fb, s):
        """Each extern decl becomes a function whose body is one `ffi`
        instruction over its own parameters, bound like an ordinary def."""
        for d in s["decls"]:
            ln = d["line"]
            if d["name"] in interp.BUILTINS:
                raise HSErr(f"cannot shadow builtin '{d['name']}'", ln)
            qname = f"{self.pfx}{d['name']}$L{ln}"
            pn = [p for p, _ in d["params"]]
            child = _FuncBuild(self, qname, pn, d["name"], ast=[])
            entry = child.block("entry")
            child.start(entry)
            r = child.temp()
            child.emit(_n("ffi", ln, dest=r, sym=d["name"], lib=s["lib"],
                          rtype=d["rtype"], ptypes=[t for _, t in d["params"]],
                          pnames=pn))
            if "fixed" in d:
                child.cur["instrs"][-1]["fixed"] = d["fixed"]
            child.end(_t("ret", ln, val=r))
            self.funcs[qname] = {"name": qname, "dispname": d["name"],
                                 "params": pn, "blocks": child.blocks,
                                 "entry": entry["label"], "globals": [],
                                 "xname": f"ffi '{d['name']}'"}
            self.order.append(qname)
            t = fb.temp()
            fb.emit(_n("mkfunc", ln, dest=t, func=qname))
            if d["name"] in fb.gnames:
                fb.emit(_n("stglobal", ln, name=d["name"], src=t))
            else:
                fb.emit(_n("stvar", ln, name=d["name"], src=t))

    def _def(self, fb, s):
        ln = s["line"]
        qname = f"{self.pfx}{s['name']}$L{ln}"
        child = _FuncBuild(self, qname, s["params"], s["name"],
                           ast=s["body"])
        child.defnode = s
        entry = child.block("entry")
        child.start(entry)
        self._contract(child, s, "requires")
        self._body(child, s["body"])
        if child.cur is not None:
            last = s["body"][-1]["line"] if s["body"] else ln
            self._ret(child, last, None)
        self.funcs[qname] = {"name": qname, "dispname": s["name"],
                             "params": list(s["params"]),
                             "blocks": child.blocks,
                             "entry": entry["label"],
                             "globals": sorted(child.gnames)}
        self.order.append(qname)
        d = fb.temp()
        fb.emit(_n("mkfunc", ln, dest=d, func=qname))
        if s["name"] in fb.gnames:
            fb.emit(_n("stglobal", ln, name=s["name"], src=d))
        else:
            fb.emit(_n("stvar", ln, name=s["name"], src=d))

    # ----- contracts (B61) -----

    def _contract(self, fb, s, kind):
        """One `contract` op: evaluate the clause, hand the condition and the
        values it reads to the runtime, which raises on false. The op carries
        the clause's text and source line, so every backend builds the same
        message without re-parsing anything."""
        expr = s.get(kind)
        if expr is None:
            return
        ln = s.get(kind + "_line") or s["line"]
        cond = self._expr(fb, expr)
        names = list(s.get(kind + "_names") or [])
        vals = []
        for n in names:
            d = fb.temp()
            fb.emit(_n("load", ln, dest=d, name=n))
            vals.append(d)
        fb.emit(_n("contract", ln, cond=cond, kind=kind,
                   eid="contract." + kind, fn=s["name"],
                   text=s.get(kind + "_text") or "",
                   file=s.get("file"), cline=s.get(kind + "_line") or ln,
                   names=names, vals=vals))

    def _ret(self, fb, ln, v):
        """A return: an ensures clause runs on the value first, with
        `result` bound, so every path out of the function is checked."""
        node = getattr(fb, "defnode", None)
        if node is not None and node.get("ensures") is not None \
                and fb.cur is not None:
            if v is None:
                v = fb.temp()
                fb.emit(_n("const", ln, dest=v, val=None))
            fb.emit(_n("stvar", ln, name="result", src=v))
            self._contract(fb, node, "ensures")
        if fb.cur is None:
            return
        fb.end(_t("ret", ln, val=v))

    def _if(self, fb, s):
        ln = s["line"]
        join = fb.block("join")
        branches = [(s["cond"], s["then"])]
        branches += s["elifs"]
        for cond, body in branches:
            c = self._cond(fb, cond)
            tb = fb.block("then")
            nb = fb.block("next")
            fb.end(_t("br", cond["line"], cond=c, then=tb["label"],
                       els=nb["label"]))
            fb.start(tb)
            self._body(fb, body)
            if fb.cur is not None:
                fb.end(_t("jmp", ln, to=join["label"]))
            fb.start(nb)
        self._body(fb, s["els"])
        if fb.cur is not None:
            fb.end(_t("jmp", ln, to=join["label"]))
        fb.start(join)

    def _while(self, fb, s):
        ln = s["line"]
        header = fb.block("loop")
        fb.end(_t("jmp", ln, to=header["label"]))
        fb.start(header)
        c = self._cond(fb, s["cond"])
        bodyb = fb.block("body")
        exitb = fb.block("exit")
        fb.end(_t("br", s["cond"]["line"], cond=c, then=bodyb["label"],
                   els=exitb["label"]))
        fb.loops.append({"header": header, "exit": exitb, "incr": None})
        fb.start(bodyb)
        self._body(fb, s["body"])
        if fb.cur is not None:
            fb.end(_t("jmp", ln, to=header["label"]))
        fb.loops.pop()
        fb.start(exitb)

    def _for(self, fb, s):
        # Desugar to len/index/while over private frame slots. The sequence
        # object itself is shared (like interp's `seq = it`), so mutation
        # during iteration stays visible on both sides.
        ln = s["line"]
        tag = fb.temp()[1:]  # unique per loop, e.g. "7" -> $it7/$i7
        it = f"$it{tag}"
        ix = f"$i{tag}"
        t = self._expr(fb, s["iter"])
        d = fb.temp()
        fb.emit(_n("iterseq", ln, dest=d, src=t))
        fb.emit(_n("stvar", ln, name=it, src=d))
        z = fb.temp()
        fb.emit(_n("const", ln, dest=z, val=0))
        fb.emit(_n("stvar", ln, name=ix, src=z))
        header = fb.block("loop")
        fb.end(_t("jmp", ln, to=header["label"]))
        fb.start(header)
        a = fb.temp()
        fb.emit(_n("load", ln, dest=a, name=ix))
        b = fb.temp()
        fb.emit(_n("load", ln, dest=b, name=it))
        n = fb.temp()
        fn = fb.temp()
        fb.emit(_n("load", ln, dest=fn, name="len"))
        fb.emit(_n("call", ln, dest=n, fn=fn, args=[b]))
        c = fb.temp()
        fb.emit(_n("bin", ln, dest=c, binop="<", l=a, r=n))
        bodyb = fb.block("body")
        exitb = fb.block("exit")
        fb.end(_t("br", ln, cond=c, then=bodyb["label"], els=exitb["label"]))
        incrb = fb.block("incr")
        fb.loops.append({"header": header, "exit": exitb, "incr": incrb})
        fb.start(bodyb)
        e = fb.temp()
        fb.emit(_n("load", ln, dest=e, name=it))
        k = fb.temp()
        fb.emit(_n("load", ln, dest=k, name=ix))
        v = fb.temp()
        fb.emit(_n("index", ln, dest=v, obj=e, idx=k))
        if s["var"] in fb.gnames:
            fb.emit(_n("stglobal", ln, name=s["var"], src=v))
        else:
            fb.emit(_n("stvar", ln, name=s["var"], src=v))
        self._body(fb, s["body"])
        if fb.cur is not None:
            fb.end(_t("jmp", ln, to=incrb["label"]))
        fb.start(incrb)
        a2 = fb.temp()
        fb.emit(_n("load", ln, dest=a2, name=ix))
        one = fb.temp()
        fb.emit(_n("const", ln, dest=one, val=1))
        a3 = fb.temp()
        fb.emit(_n("bin", ln, dest=a3, binop="+", l=a2, r=one))
        fb.emit(_n("stvar", ln, name=ix, src=a3))
        fb.end(_t("jmp", ln, to=header["label"]))
        fb.loops.pop()
        fb.start(exitb)

    # ----- expressions -----

    def _expr(self, fb, e):
        t = e["t"]
        ln = e["line"]
        if t == "num" or t == "str":
            d = fb.temp()
            fb.emit(_n("const", ln, dest=d, val=e["val"]))
            return d
        if t == "var":
            d = fb.temp()
            fb.emit(_n("load", ln, dest=d, name=e["name"]))
            return d
        if t == "list":
            items = [self._expr(fb, x) for x in e["items"]]
            d = fb.temp()
            fb.emit(_n("build_list", ln, dest=d, items=items))
            return d
        if t == "dict":
            pairs = [(self._expr(fb, k), self._expr(fb, v))
                     for k, v in e["pairs"]]
            d = fb.temp()
            fb.emit(_n("build_dict", ln, dest=d, pairs=pairs))
            return d
        if t == "index" and e.get("tern"):
            return self._tern(fb, e)
        if t == "index":
            obj = self._expr(fb, e["obj"])
            idx = self._expr(fb, e["idx"])
            d = fb.temp()
            fb.emit(_n("index", ln, dest=d, obj=obj, idx=idx))
            return d
        if t == "attr":
            obj = self._expr(fb, e["obj"])
            d = fb.temp()
            fb.emit(_n("attr", ln, dest=d, obj=obj, name=e["name"]))
            return d
        if t == "slice":
            obj = self._expr(fb, e["obj"])
            start = self._expr(fb, e["start"]) \
                if e["start"] is not None else None
            stop = self._expr(fb, e["stop"]) \
                if e["stop"] is not None else None
            d = fb.temp()
            fb.emit(_n("slice", ln, dest=d, obj=obj, start=start, stop=stop))
            return d
        if t == "bin":
            if e["op"] == "and":
                return self._logic(fb, e, True)
            if e["op"] == "or":
                return self._logic(fb, e, False)
            l = self._expr(fb, e["l"])
            r = self._expr(fb, e["r"])
            d = fb.temp()
            fb.emit(_n("bin", ln, dest=d, binop=e["op"], l=l, r=r))
            return d
        if t in ("neg", "unot", "not"):
            v = self._expr(fb, e["val"])
            d = fb.temp()
            fb.emit(_n("un", ln, dest=d, unop=t, v=v))
            return d
        if t == "call":
            fn = self._expr(fb, e["fn"])
            args = [self._expr(fb, a) for a in e["args"]]
            d = fb.temp()
            fb.emit(_n("call", ln, dest=d, fn=fn, args=args))
            return d
        raise HSErr(f"IR: unsupported '{t}'", ln)

    def _sexpr(self, fb, e):
        # static expression inside unsafe: mirrors interp.sev shapes.
        # Errors that depend only on node shape (float/str literals,
        # collections, attr, slice) fail at BUILD, like x64gen-today;
        # value/type errors stay runtime, like interp.
        t = e["t"]
        ln = e["line"]
        if t == "num":
            v = e["val"]
            d = fb.temp()
            if v is None:
                fb.emit(_n("sconst", ln, dest=d, stype="Ptr", val=0))
            elif isinstance(v, bool):
                fb.emit(_n("sconst", ln, dest=d, stype="I64",
                           val=int(v)))
            elif isinstance(v, int):
                fb.emit(_n("sconst", ln, dest=d, stype="LIT", val=v))
            else:
                d = fb.temp()
                fb.emit(_n("serr", ln, dest=d,
                           imsg="float not allowed in unsafe",
                           xmsg="float not in x64 subset"))
            return d
        if t == "str":
            d = fb.temp()
            fb.emit(_n("serr", ln, dest=d,
                       imsg="strings not allowed in unsafe (use alloc + "
                            "store8)",
                       xmsg="strings not allowed in unsafe"))
            return d
        if t == "var":
            d = fb.temp()
            fb.emit(_n("sload", ln, dest=d, name=e["name"]))
            return d
        if t == "deref":
            v = self._sexpr(fb, e["val"])
            d = fb.temp()
            fb.emit(_n("sderef", ln, dest=d, v=v))
            return d
        if t == "sizeof":
            d = fb.temp()
            fb.emit(_n("ssizeof", ln, dest=d, stype=e["stype"]))
            return d
        if t == "field":
            obj = self._sexpr(fb, e["obj"])
            idx = self._sexpr(fb, e["idx"]) if e["idx"] is not None \
                else None
            d = fb.temp()
            fb.emit(_n("sfield", ln, dest=d, obj=obj, name=e["name"],
                       idx=idx))
            return d
        if t in ("neg", "unot", "not"):
            v = self._sexpr(fb, e["val"])
            d = fb.temp()
            fb.emit(_n("sun", ln, dest=d, unop=t, v=v))
            return d
        if t == "bin":
            if e["op"] in ("and", "or"):
                return self._slogic(fb, e, e["op"] == "and")
            l = self._sexpr(fb, e["l"])
            r = self._sexpr(fb, e["r"])
            d = fb.temp()
            fb.emit(_n("sbin", ln, dest=d, binop=e["op"], l=l, r=r))
            return d
        if t == "call":
            fn = e["fn"]
            if fn["t"] != "var":
                d = fb.temp()
                fb.emit(_n("serr", ln, dest=d,
                           imsg="cannot call result of expression from "
                                "unsafe",
                           xmsg="only alloc/load/store/as_* calls allowed "
                                "in unsafe (x64)"))
                return d
            if fn["name"] == "asm":
                # checked on the AST like interp (the literal is never
                # evaluated); the call itself always fails at runtime.
                if len(e["args"]) != 1 or e["args"][0]["t"] != "str":
                    raise HSErr('asm wants asm("...") with a string '
                                "literal", ln)
                d = fb.temp()
                fb.emit(_n("scall", ln, dest=d, name="asm", args=[]))
                return d
            if fn["name"] in ("as_ptr", "as_int") and len(e["args"]) == 1 \
                    and e["args"][0]["t"] == "var":
                # direct-var form bypasses sload: x64gen dispatches on the
                # tagged word itself (heap passes, Int unboxes); sload
                # would unbox first and reject heap values. `kind` keeps
                # interp's per-builtin type rules in the IR interpreter.
                d = fb.temp()
                fb.emit(_n("svarptr", ln, dest=d, conv=fn["name"],
                           var=e["args"][0]["name"]))
                return d
            args = [self._sexpr(fb, a) for a in e["args"]]
            d = fb.temp()
            fb.emit(_n("scall", ln, dest=d, name=fn["name"], args=args))
            return d
        if t in ("index", "list", "dict"):
            d = fb.temp()
            fb.emit(_n("serr", ln, dest=d,
                       imsg="collections not allowed in unsafe (use "
                            "alloc/load/store)",
                       xmsg=f"{t} not in x64 subset"))
            return d
        if t == "attr":
            d = fb.temp()
            fb.emit(_n("serr", ln, dest=d,
                       imsg="attribute access not allowed in unsafe",
                       xmsg="attr not in x64 subset"))
            return d
        if t == "slice":
            d = fb.temp()
            fb.emit(_n("serr", ln, dest=d,
                       imsg="slicing not allowed in unsafe",
                       xmsg="slice not in x64 subset"))
            return d
        raise HSErr(f"IR: unsupported '{t}'", ln)

    def _slogic(self, fb, e, is_and):
        # unsafe and/or yield strict I64 0/1 with short-circuit (sev_bin).
        # sraw exposes the raw word for br (an UnsafeVal object would
        # always test truthy); the rhs truth value comes from sbin !=
        # computed inside the rhs block so the phi stays valid.
        ln = e["line"]
        l = self._sexpr(fb, e["l"])
        lr = fb.temp()
        fb.emit(_n("sraw", ln, dest=lr, src=l))
        brb = fb.cur["label"]
        rb = fb.block("rhs")
        jb = fb.block("join")
        z = fb.temp()
        fb.emit(_n("sconst", ln, dest=z, stype="I64",
                   val=0 if is_and else 1))
        if is_and:
            fb.end(_t("br", ln, cond=lr, then=rb["label"], els=jb["label"]))
        else:
            fb.end(_t("br", ln, cond=lr, then=jb["label"], els=rb["label"]))
        fb.start(rb)
        r = self._sexpr(fb, e["r"])
        rnz = fb.temp()
        fb.emit(_n("snz", ln, dest=rnz, src=r))
        rl = fb.cur["label"]
        fb.end(_t("jmp", ln, to=jb["label"]))
        fb.start(jb)
        d = fb.temp()
        jb["instrs"].append(_n("phi", ln, dest=d,
                               arms=[(brb, z), (rl, rnz)]))
        return d
    def _cond(self, fb, cond):
        # branch condition: static raw word in unsafe (sev `!= 0`),
        # dynamic truthiness otherwise.
        if fb.ux:
            v = self._sexpr(fb, cond)
            d = fb.temp()
            fb.emit(_n("sraw", cond["line"], dest=d, src=v))
            return d
        return self._expr(fb, cond)

    def _tern(self, fb, e):
        """`a if c else b`, without the list the parser desugars it into.

        The parser rewrites the conditional expression to `((c and [a]) or
        [b])[0]` so that every consumer sees one shape, and keeps the three
        parts on the node. Compiling that shape literally builds a one-element
        list per evaluation: on the hosted routes the collector reclaims it, but
        the kernel's bump allocator cannot, so a conditional expression inside a
        hot loop is billed every time it runs - which is how a desktop's chrome
        ran the arena out in about fifty frames. The branch is emitted from the
        parts instead, and no list is built.
        """
        ln = e["line"]
        cond = self._expr(fb, e["c"])
        ab = fb.block("tern_a")
        bb = fb.block("tern_b")
        jb = fb.block("tern_join")
        fb.end(_t("br", ln, cond=cond, then=ab["label"], els=bb["label"]))
        fb.start(ab)
        av = self._expr(fb, e["a"])
        al = fb.cur["label"]
        fb.end(_t("jmp", ln, to=jb["label"]))
        fb.start(bb)
        bv = self._expr(fb, e["b"])
        bl = fb.cur["label"]
        fb.end(_t("jmp", ln, to=jb["label"]))
        fb.start(jb)
        d = fb.temp()
        jb["instrs"].append(_n("phi", ln, dest=d, arms=[(al, av), (bl, bv)]))
        return d

    def _logic(self, fb, e, is_and):
        # short-circuit like interp: only one side's value survives
        ln = e["line"]
        l = self._expr(fb, e["l"])
        brb = fb.cur["label"]
        rb = fb.block("rhs")
        jb = fb.block("join")
        if is_and:
            fb.end(_t("br", ln, cond=l, then=rb["label"], els=jb["label"]))
        else:
            fb.end(_t("br", ln, cond=l, then=jb["label"], els=rb["label"]))
        fb.start(rb)
        r = self._expr(fb, e["r"])
        rl = fb.cur["label"]
        fb.end(_t("jmp", ln, to=jb["label"]))
        fb.start(jb)
        d = fb.temp()
        jb["instrs"].append(_n("phi", ln, dest=d, arms=[(brb, l), (rl, r)]))
        return d

    def _try(self, fb, s):
        ln = s["line"]
        has_except = s["ebody"] is not None
        has_finally = s["fbody"] is not None
        ename = s.get("ename")
        fb.trystack.append({"loopdepth": len(fb.loops),
                            "fbody": s["fbody"] if has_finally else None,
                            "owner": id(s)})
        try:
            handler = fb.block("handler")
            done = fb.block("done")
            fb.emit(_n("try_push", ln, handler=handler["label"]))
            self._body(fb, s["body"])
            if fb.cur is not None:
                fb.emit(_n("try_pop", ln))
                if has_finally:
                    self._body(fb, s["fbody"])
                fb.end(_t("jmp", ln, to=done["label"]))
            fb.start(handler)
            fb.trystack[-1]["caught"] = True
            if has_except:
                if has_finally:
                    # an error inside the handler still runs this finally:
                    # guard the handler with its own frame, then reraise
                    hfail = fb.block("hfail")
                    hok = fb.block("hok")
                    fb.emit(_n("try_push", ln, handler=hfail["label"]))
                    fb.trystack[-1]["handler_guard"] = True
                    self._handler_body(fb, s, ename, ln)
                    if fb.cur is not None:
                        fb.emit(_n("try_pop", ln))
                        fb.end(_t("jmp", ln, to=hok["label"]))
                    fb.start(hfail)
                    self._body(fb, s["fbody"])
                    fb.emit(_n("reraise", ln))
                    if fb.cur is not None:
                        fb.end(_t("jmp", ln, to=hok["label"]))
                    fb.start(hok)
                else:
                    self._handler_body(fb, s, ename, ln)
                if fb.cur is not None:
                    fb.emit(_n("exc_pop", ln))
                    if has_finally:
                        self._body(fb, s["fbody"])
                    fb.end(_t("jmp", ln, to=done["label"]))
            else:
                if has_finally:
                    self._body(fb, s["fbody"])
                fb.emit(_n("reraise", ln))
                if fb.cur is not None:
                    fb.end(_t("jmp", ln, to=done["label"]))
            fb.start(done)
        finally:
            fb.trystack.pop()

    def _handler_body(self, fb, s, ename, ln):
        fb.exceptdepth += 1
        try:
            if ename is not None:
                t = fb.temp()
                fb.emit(_n("exc_str", ln, dest=t))
                if self._bound_in_func(fb, ename):
                    # save/shadow/restore, like x64gen's _eshadow path
                    old = fb.temp()
                    fb.emit(_n("load", ln, dest=old, name=ename))
                    fb.emit(_n("stvar", ln, name=ename, src=t))
                    self._body(fb, s["ebody"])
                    if fb.cur is not None:
                        fb.emit(_n("stvar", ln, name=ename, src=old))
                else:
                    fb.emit(_n("stvar", ln, name=ename, src=t))
                    self._body(fb, s["ebody"])
                    if fb.cur is not None:
                        fb.emit(_n("unbind", ln, name=ename))
            else:
                self._body(fb, s["ebody"])
        finally:
            fb.exceptdepth -= 1

    def _bound_in_func(self, fb, name):
        # True when `name` is otherwise visible anywhere in this function
        # (whole-body scan: shadowing is only observable through it).
        if name in fb.params:
            return True
        found = [False]

        def walk(ss):
            for x in ss:
                if found[0]:
                    return
                t = x["t"]
                if t == "set" and x.get("name") == name:
                    found[0] = True
                    return
                if t == "def":
                    if x.get("name") == name:
                        found[0] = True
                    continue
                if t == "for" and x.get("var") == name:
                    found[0] = True
                    return
                if t == "global" and name in x.get("names", []):
                    found[0] = True
                    return
                for k in ("then", "els", "body", "ebody", "fbody"):
                    if isinstance(x.get(k), list):
                        walk(x[k])
                for _, eb in x.get("elifs", []):
                    walk(eb)
        walk(fb.ast)
        return found[0]


# ---------- verifier ----------

def verify_module(m):
    if m["entry"] not in m["funcs"]:
        raise HSErr("IR: missing entry", 0)
    seen = set()
    for name in m["order"]:
        if name in seen:
            raise HSErr(f"IR: duplicate function '{name}'", 0)
        seen.add(name)
        if name not in m["funcs"]:
            raise HSErr(f"IR: missing function '{name}'", 0)
        _verify_func(m["funcs"][name], m["funcs"])


def _verify_func(fn, funcs):
    labels = [b["label"] for b in fn["blocks"]]
    if len(set(labels)) != len(labels):
        raise HSErr(f"IR: duplicate block label in '{fn['dispname']}'", 0)
    by = {b["label"]: b for b in fn["blocks"]}
    if fn["entry"] not in by:
        raise HSErr(f"IR: missing entry block in '{fn['dispname']}'", 0)
    defs = {}
    for b in fn["blocks"]:
        for ins in b["instrs"]:
            d = ins.get("dest")
            if d is not None:
                if d in defs:
                    raise HSErr(f"IR: temp '{d}' redefined", ins["line"])
                defs[d] = b["label"]
    preds = {l: set() for l in labels}
    succs = {l: [] for l in labels}

    def _edge(frm, to, tm):
        _need(by, to, tm)
        preds[to].add(frm)
        succs[frm].append(to)

    for b in fn["blocks"]:
        tm = b["term"]
        if tm is None:
            raise HSErr(f"IR: block '{b['label']}' has no terminator",
                        b["instrs"][-1]["line"] if b["instrs"] else 0)
        if tm["term"] == "jmp":
            _edge(b["label"], tm["to"], tm)
        elif tm["term"] == "br":
            _edge(b["label"], tm["then"], tm)
            _edge(b["label"], tm["els"], tm)
        elif tm["term"] != "ret" and tm["term"] != "raise":
            raise HSErr(f"IR: bad terminator '{tm['term']}'", tm["line"])

    # reachable set: dominance is only checked where execution can go.
    # Code after return lives in dead blocks and is exempt (but still
    # needs labels, terminators and well-formed instructions).
    reach = set()
    stack = [fn["entry"]]
    while stack:
        l = stack.pop()
        if l in reach:
            continue
        reach.add(l)
        stack.extend(succs[l])

    # Dominance. Fast path: reverse-postorder immediate dominators
    # (Cooper-Harvey-Kennedy) over reachable blocks, mirroring
    # selfhost/be/verify.holy so both verifiers accept/reject identical
    # IR. The iterative full-set fixpoint is kept as the exact fallback
    # for the one case where its all-labels init leaks into reachable
    # verdicts: a reachable block with an unreachable predecessor (which
    # irbuild never emits).
    need_naive = any(
        p not in reach for l in reach for p in preds[l])
    dom = None
    idom = None
    if need_naive:
        dom = {l: set(labels) for l in labels}
        dom[fn["entry"]] = {fn["entry"]}
        changed = True
        while changed:
            changed = False
            for l in labels:
                if l == fn["entry"]:
                    continue
                ps = preds[l]
                new = set.intersection(*(dom[p] for p in ps)) | {l} if ps \
                    else {l}
                if new != dom[l]:
                    dom[l] = new
                    changed = True
    else:
        order = []
        stack = [[fn["entry"], 0]]
        seen = {fn["entry"]}
        while stack:
            top = stack[-1]
            sl = succs[top[0]]
            if top[1] < len(sl):
                w = sl[top[1]]
                top[1] += 1
                if w not in seen:
                    seen.add(w)
                    stack.append([w, 0])
            else:
                order.append(top[0])
                stack.pop()
        rpo = order[::-1]
        rpo_num = {l: i for i, l in enumerate(rpo)}
        idom = {fn["entry"]: fn["entry"]}
        changed = True
        while changed:
            changed = False
            for b in rpo:
                if b == fn["entry"]:
                    continue
                ni = None
                for p in preds[b]:
                    if p not in idom:
                        continue
                    if ni is None:
                        ni = p
                    else:
                        b1, b2 = p, ni
                        while b1 != b2:
                            while rpo_num[b1] > rpo_num[b2]:
                                b1 = idom[b1]
                            while rpo_num[b2] > rpo_num[b1]:
                                b2 = idom[b2]
                        ni = b1
                if ni is not None and idom.get(b) != ni:
                    idom[b] = ni
                    changed = True

    def _use(t, at, ln):
        if t not in defs:
            raise HSErr(f"IR: undefined temp '{t}'", ln)
        if at in reach:
            if dom is not None:
                ok = defs[t] in dom[at]
            else:
                ok = False
                b = at
                while True:
                    if b == defs[t]:
                        ok = True
                        break
                    if b == fn["entry"]:
                        break
                    b = idom[b]
            if not ok:
                raise HSErr(f"IR: temp '{t}' does not dominate use", ln)

    for b in fn["blocks"]:
        tm = b["term"]
        if tm["term"] == "br":
            _use(tm["cond"], b["label"], tm["line"])
        elif tm["term"] == "ret":
            if tm["val"] is not None:
                _use(tm["val"], b["label"], tm["line"])
        elif tm["term"] == "raise":
            if tm["src"] is not None:
                _use(tm["src"], b["label"], tm["line"])
    for b in fn["blocks"]:
        for ins in b["instrs"]:
            op = ins["op"]
            ln = ins["line"]
            if op == "phi":
                if b["label"] == fn["entry"]:
                    raise HSErr("IR: phi in entry block", ln)
                if not ins["arms"]:
                    raise HSErr("IR: phi with no arms", ln)
                for al, at in ins["arms"]:
                    if al not in preds[b["label"]]:
                        raise HSErr(
                            f"IR: phi arm from non-predecessor '{al}'", ln)
                    # the arm value flows along the edge: its definition
                    # must dominate the predecessor it comes from
                    _use(at, al, ln)
            elif op in ("const", "load", "stvar", "stglobal", "import",
                          "sconst", "sload", "sstr", "ffi"):
                pass
            elif op == "sdecl":
                _use(ins["src"], b["label"], ln)
            elif op in ("sstore",):
                _use(ins["ptr"], b["label"], ln)
                _use(ins["val"], b["label"], ln)
            elif op == "sfstore":
                _use(ins["obj"], b["label"], ln)
                _use(ins["val"], b["label"], ln)
                if ins["idx"] is not None:
                    _use(ins["idx"], b["label"], ln)
            elif op in ("sset", "dset"):
                _use(ins["src"], b["label"], ln)
            elif op == "sbin":
                _use(ins["l"], b["label"], ln)
                _use(ins["r"], b["label"], ln)
            elif op == "sun":
                _use(ins["v"], b["label"], ln)
            elif op == "scall":
                for x in ins["args"]:
                    _use(x, b["label"], ln)
            elif op == "sderef":
                _use(ins["v"], b["label"], ln)
            elif op == "sfield":
                _use(ins["obj"], b["label"], ln)
                if ins["idx"] is not None:
                    _use(ins["idx"], b["label"], ln)
            elif op in ("box", "sraw", "snz"):
                _use(ins["src"], b["label"], ln)
            elif op == "svarptr":
                pass
            elif op in ("serr", "ssizeof"):
                pass
            elif op in ("try_push",):
                if ins["handler"] not in by:
                    raise HSErr(f"IR: jump to missing block "
                                f"'{ins['handler']}'", ln)
            elif op in ("try_pop", "exc_pop"):
                pass
            elif op == "exc_str":
                pass
            elif op == "unbind":
                pass
            elif op == "reraise":
                pass
            elif op == "attr":
                _use(ins["obj"], b["label"], ln)
            elif op == "setattr":
                _use(ins["obj"], b["label"], ln)
                _use(ins["val"], b["label"], ln)
            elif op == "mkfunc":
                if ins["func"] not in funcs:
                    raise HSErr(f"IR: unknown function '{ins['func']}'", ln)
            elif op == "build_list":
                for x in ins["items"]:
                    _use(x, b["label"], ln)
            elif op == "build_dict":
                for k, v in ins["pairs"]:
                    _use(k, b["label"], ln)
                    _use(v, b["label"], ln)
            elif op == "index":
                _use(ins["obj"], b["label"], ln)
                _use(ins["idx"], b["label"], ln)
            elif op == "slice":
                _use(ins["obj"], b["label"], ln)
                for k in ("start", "stop"):
                    if ins[k] is not None:
                        _use(ins[k], b["label"], ln)
            elif op == "setindex":
                for k in ("obj", "idx", "val"):
                    _use(ins[k], b["label"], ln)
            elif op == "iterseq":
                _use(ins["src"], b["label"], ln)
            elif op == "contract":
                # shape: one condition, the values the clause reads (one per
                # name), the clause text and its source line. Backends that
                # lower it build the failure message from exactly these.
                _use(ins["cond"], b["label"], ln)
                for v in ins["vals"]:
                    _use(v, b["label"], ln)
                if ins.get("kind") not in ("requires", "ensures"):
                    raise HSErr("IR: bad contract kind", ln)
                if len(ins.get("names") or []) != len(ins["vals"]):
                    raise HSErr("IR: contract values do not match its names", ln)
                if not isinstance(ins.get("text"), str) or not ins["text"]:
                    raise HSErr("IR: contract without clause text", ln)
                if not isinstance(ins.get("fn"), str):
                    raise HSErr("IR: contract without a function name", ln)
            elif op == "bin":
                _use(ins["l"], b["label"], ln)
                _use(ins["r"], b["label"], ln)
            elif op == "un":
                _use(ins["v"], b["label"], ln)
            elif op == "call":
                _use(ins["fn"], b["label"], ln)
                for a in ins["args"]:
                    _use(a, b["label"], ln)
            elif op == "print":
                for a in ins["args"]:
                    _use(a, b["label"], ln)
            else:
                raise HSErr(f"IR: bad op '{op}'", ln)


def contract_message(ins, vals):
    """One message shape for a failed clause, shared with the interpreter."""
    return interp.contract_line_msg(
        ins["fn"], ins["kind"], ins["text"], ins.get("names") or [], vals,
        ins.get("file"))


def _need(by, lab, tm):
    if lab not in by:
        raise HSErr(f"IR: jump to missing block '{lab}'", tm["line"])


# ---------- pretty printer ----------

def _q(v):
    if v is True:
        return "true"
    if v is False:
        return "false"
    if v is None:
        return "null"
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, str):
        out = []
        for ch in v:
            o = ord(ch)
            if ch == "\\":
                out.append("\\\\")
            elif ch == '"':
                out.append('\\"')
            elif ch == "\n":
                out.append("\\n")
            elif ch == "\t":
                out.append("\\t")
            elif ch == "\r":
                out.append("\\r")
            elif 32 <= o <= 126:
                out.append(ch)
            elif o <= 0xFFFF:
                out.append(f"\\u{o:04x}")
            else:
                o -= 0x10000
                out.append(f"\\u{(0xD800 + (o >> 10)):04x}")
                out.append(f"\\u{(0xDC00 + (o & 0x3FF)):04x}")
        return '"' + "".join(out) + '"'
    return str(v)


def _unq(lit, line):
    # inverse of _q for string literals (handles surrogate pairs)
    if len(lit) < 2 or not lit.startswith('"') or not lit.endswith('"'):
        raise HSErr("IR: bad string literal", line)
    body = lit[1:-1]
    out = []
    i = 0
    while i < len(body):
        c = body[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        i += 1
        if i >= len(body):
            raise HSErr("IR: bad string escape", line)
        e = body[i]
        i += 1
        if e == "n":
            out.append("\n")
        elif e == "t":
            out.append("\t")
        elif e == "r":
            out.append("\r")
        elif e == '"':
            out.append('"')
        elif e == "\\":
            out.append("\\")
        elif e == "u":
            hexd = body[i:i + 4]
            if len(hexd) != 4 or not all(ch in "0123456789abcdefABCDEF"
                                        for ch in hexd):
                raise HSErr("IR: bad string escape", line)
            i += 4
            cp = int(hexd, 16)
            if 0xD800 <= cp <= 0xDBFF and body[i:i + 2] == "\\u":
                hex2 = body[i + 2:i + 6]
                if len(hex2) == 4 and all(
                        ch in "0123456789abcdefABCDEF" for ch in hex2):
                    lo = int(hex2, 16)
                    if 0xDC00 <= lo <= 0xDFFF:
                        out.append(chr(0x10000 + ((cp - 0xD800) << 10) +
                                        (lo - 0xDC00)))
                        i += 6
                        continue
            out.append(chr(cp))
        else:
            raise HSErr("IR: bad string escape", line)
    return "".join(out)


def _const_val(text, line):
    if text in ("true", "false", "null"):
        return {"true": True, "false": False, "null": None}[text]
    if text.startswith('"'):
        return _unq(text, line)
    if text.lstrip("+-").isdigit():
        return int(text)
    try:
        return float(text)
    except ValueError:
        raise HSErr("IR: bad const value", line)


def dump_module(m):
    # Canonical text: `hs.py ir` prints this; parse_module reads it back.
    # Every instruction/terminator carries its source line as ` @N` so a
    # reparsed module executes with identical error lines. Function headers
    # use the unique key (`fib$L2`); the display name is re-derived.
    out = []
    for name in m["order"]:
        fn = m["funcs"][name]
        out.append(f"func {name}({', '.join(fn['params'])}):")
        for b in fn["blocks"]:
            out.append(f"{b['label']}:")
            for ins in b["instrs"]:
                out.append(f"  {dump_instr(ins)} @{ins['line']}")
            out.append(f"  {dump_term(b['term'])} @{b['term']['line']}")
    return "\n".join(out) + "\n"


def dump_instr(ins):
    op = ins["op"]
    if op == "const":
        return f"{ins['dest']} = const {_q(ins['val'])}"
    if op == "load":
        return f"{ins['dest']} = load {ins['name']}"
    if op == "stvar":
        return f"stvar {ins['name']} {ins['src']}"
    if op == "stglobal":
        return f"stglobal {ins['name']} {ins['src']}"
    if op == "mkfunc":
        return f"{ins['dest']} = mkfunc {ins['func']}"
    if op == "ffi":
        return (f"{ins['dest']} = ffi {ins['rtype']} {ins['sym']}("
                f"{', '.join(ins['ptypes'])}) from {_q(ins['lib'])}")
    if op == "bin":
        return f"{ins['dest']} = bin {ins['binop']} {ins['l']} {ins['r']}"
    if op == "un":
        return f"{ins['dest']} = un {ins['unop']} {ins['v']}"
    if op == "call":
        args = ", ".join(ins["args"])
        return f"{ins['dest']} = call {ins['fn']}({args})"
    if op == "print":
        return "print" + (" " + ", ".join(ins["args"]) if ins["args"] else "")
    if op == "sconst":
        return f"{ins['dest']} = sconst {ins['stype']} {ins['val']}"
    if op == "sload":
        return f"{ins['dest']} = sload {ins['name']}"
    if op == "sdecl":
        return f"sdecl {ins['name']} {ins['utype']} {ins['src']}"
    if op == "sstore":
        return f"sstore {ins['ptr']} {ins['val']}"
    if op == "sfstore":
        ix = ins["idx"] if ins["idx"] is not None else "-"
        return f"sfstore {ins['obj']} {ins['name']} {ix} {ins['val']}"
    if op == "sset":
        return f"sset {ins['name']} {ins['src']}"
    if op == "dset":
        return f"dset {ins['name']} {ins['src']}"
    if op == "sbin":
        return f"{ins['dest']} = sbin {ins['binop']} {ins['l']} {ins['r']}"
    if op == "sun":
        return f"{ins['dest']} = sun {ins['unop']} {ins['v']}"
    if op == "scall":
        args = ", ".join(ins["args"])
        return f"{ins['dest']} = scall {ins['name']}({args})"
    if op == "sderef":
        return f"{ins['dest']} = sderef {ins['v']}"
    if op == "sfield":
        ix = ins["idx"] if ins["idx"] is not None else "-"
        return f"{ins['dest']} = sfield {ins['obj']} {ins['name']} {ix}"
    if op == "box":
        return f"{ins['dest']} = box {ins['src']}"
    if op == "sraw":
        return f"{ins['dest']} = sraw {ins['src']}"
    if op == "snz":
        return f"{ins['dest']} = snz {ins['src']}"
    if op == "svarptr":
        return f"{ins['dest']} = svarptr {ins['conv']} {ins['var']}"
    if op == "sstr":
        return f"{ins['dest']} = sstr {_q(ins['val'])}"
    if op == "serr":
        return f"{ins['dest']} = serr {_q(ins['imsg'])} {_q(ins['xmsg'])}"
    if op == "ssizeof":
        return f"{ins['dest']} = ssizeof {ins['stype']}"
    if op == "import":
        return f"import {ins['name']}"
    if op == "try_push":
        return f"try_push {ins['handler']}"
    if op == "try_pop":
        return "try_pop"
    if op == "exc_str":
        return f"{ins['dest']} = exc_str"
    if op == "exc_pop":
        return "exc_pop"
    if op == "unbind":
        return f"unbind {ins['name']}"
    if op == "reraise":
        return "reraise"
    if op == "attr":
        return f"{ins['dest']} = attr {ins['obj']} {ins['name']}"
    if op == "setattr":
        return f"setattr {ins['obj']} {ins['name']} {ins['val']}"
    if op == "build_list":
        return f"{ins['dest']} = build_list [{', '.join(ins['items'])}]"
    if op == "build_dict":
        ps = " ".join(f"({k}: {v})" for k, v in ins["pairs"])
        return f"{ins['dest']} = build_dict" + (" " + ps if ps else "")
    if op == "index":
        return f"{ins['dest']} = index {ins['obj']} {ins['idx']}"
    if op == "setindex":
        return f"setindex {ins['obj']} {ins['idx']} {ins['val']}"
    if op == "slice":
        s = ins["start"] if ins["start"] is not None else "-"
        e = ins["stop"] if ins["stop"] is not None else "-"
        return f"{ins['dest']} = slice {ins['obj']} {s} {e}"
    if op == "setindex":
        return f"setindex {ins['obj']} {ins['idx']} {ins['val']}"
    if op == "iterseq":
        return f"{ins['dest']} = iterseq {ins['src']}"
    if op == "phi":
        arms = " ".join(f"[{a}: {t}]" for a, t in ins["arms"])
        return f"{ins['dest']} = phi {arms}"
    if op == "contract":
        vals = ", ".join(f"{n}={t}" for n, t in zip(ins["names"], ins["vals"]))
        f = _q(ins["file"]) if ins.get("file") else "-"
        return (f"contract {ins['cond']} {ins['kind']} {ins['fn']} "
                f"{_q(ins['text'])} {f} {ins['cline']}" +
                (f" {vals}" if vals else ""))
    return f"<bad {op}>"


def dump_term(tm):
    if tm["term"] == "jmp":
        return f"jmp {tm['to']}"
    if tm["term"] == "br":
        return f"br {tm['cond']} {tm['then']} {tm['els']}"
    if tm["term"] == "ret":
        return f"ret {tm['val']}" if tm["val"] is not None else "ret"
    if tm["term"] == "raise":
        return f"raise {tm['src']}" if tm["src"] is not None else "raise"
    return "<bad term>"


# ---------- text parser (inverse of dump_module) ----------

import re as _re

_FUNC_RE = _re.compile(r"func (\S+)\((.*)\):$")
_LABEL_RE = _re.compile(r"[A-Za-z_][A-Za-z0-9_$]*$")
_LINE_RE = _re.compile(r"^(.*) @(\d+)$")


def _disp_of(key):
    # qnames look like `fib$L2` or `pkg.mod.f$L12`; the display name is
    # the bare function name (what arity errors quote, like interp).
    if "$L" in key:
        head, tail = key.rsplit("$L", 1)
        if head and tail.isdigit():
            return head.rsplit(".", 1)[-1]
    return key


def _split_top(s):
    # split on ", " but not inside quotes/brackets/parens
    parts, depth, cur, instr = [], 0, "", False
    i = 0
    while i < len(s):
        c = s[i]
        if instr:
            cur += c
            if c == "\\" and i + 1 < len(s):
                cur += s[i + 1]
                i += 1
            elif c == '"':
                instr = False
        elif c == '"':
            instr = True
            cur += c
        elif c in "[(":
            depth += 1
            cur += c
        elif c in "])":
            depth -= 1
            cur += c
        elif c == "," and depth == 0 and s[i:i + 2] == ", ":
            parts.append(cur)
            cur = ""
            i += 1
        else:
            cur += c
        i += 1
    if cur != "" or parts:
        parts.append(cur)
    return parts


def parse_module(text):
    funcs = {}
    order = []
    fn = None
    blk = None
    for rawno, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("func "):
            m = _FUNC_RE.match(line)
            if not m:
                raise HSErr("IR: bad func header", 0)
            key, params = m.group(1), m.group(2)
            if key in funcs:
                raise HSErr(f"IR: duplicate function '{key}'", 0)
            ps = [] if params == "" else [p for p in params.split(", ")]
            for p in ps:
                if not _LABEL_RE.match(p or " "):
                    raise HSErr("IR: bad param", 0)
            fn = {"name": key, "dispname": _disp_of(key), "params": ps,
                  "blocks": [], "entry": None, "globals": []}
            funcs[key] = fn
            order.append(key)
            blk = None
            continue
        if fn is None:
            raise HSErr("IR: code outside function", 0)
        if not line.startswith((" ", "\t")) and line.endswith(":"):
            lab = line[:-1]
            if not _LABEL_RE.match(lab):
                raise HSErr("IR: bad block label", 0)
            blk = {"label": lab, "instrs": [], "term": None}
            fn["blocks"].append(blk)
            if fn["entry"] is None:
                fn["entry"] = lab
            continue
        if blk is None:
            raise HSErr("IR: code outside block", 0)
        m = _LINE_RE.match(line.strip())
        if not m:
            raise HSErr("IR: bad line (want `<code> @N`)", 0)
        code, lns = m.group(1), int(m.group(2))
        if blk["term"] is not None:
            raise HSErr("IR: code after terminator", lns)
        ins = _parse_code(code, lns)
        if "term" in ins:
            blk["term"] = ins
        else:
            blk["instrs"].append(ins)
    if "<main>" not in funcs:
        raise HSErr("IR: missing entry", 0)
    for fn in funcs.values():
        # `global` declarations are not printed; re-derive them from the
        # stores (the builder emits stglobal exactly for declared names,
        # and bare `global g` without a store needs no entry: reads use
        # load either way, matching interp's chain lookup)
        fn["globals"] = sorted({ins["name"] for b in fn["blocks"]
                                for ins in b["instrs"]
                                if ins["op"] == "stglobal"})
    return {"funcs": funcs, "order": order, "entry": "<main>"}


def _parse_code(code, ln):
    if code.startswith("jmp "):
        return _t("jmp", ln, to=_label(code[4:], ln))
    if code.startswith("br "):
        _, c, t, e = code.split()
        return _t("br", ln, cond=_temp(c, ln), then=_label(t, ln),
                   els=_label(e, ln))
    if code == "ret" or code.startswith("ret "):
        rest = code[3:].strip()
        return _t("ret", ln, val=_temp(rest, ln) if rest else None)
    if code == "raise" or code.startswith("raise "):
        rest = code[5:].strip()
        return _t("raise", ln, src=_temp(rest, ln) if rest else None)
    if code.startswith("try_push "):
        return _n("try_push", ln, handler=_label(code[9:], ln))
    if code == "try_pop":
        return _n("try_pop", ln)
    if code == "exc_pop":
        return _n("exc_pop", ln)
    if code == "reraise":
        return _n("reraise", ln)
    if code.startswith("unbind "):
        return _n("unbind", ln, name=code[7:])
    if code.startswith("print"):
        rest = code[5:].strip()
        args = [] if rest == "" else [_temp(a.strip(), ln)
                                     for a in _split_top(rest)]
        return _n("print", ln, args=args)
    if code.startswith("contract "):
        m = _re.match(r'^contract (%\d+) (requires|ensures) (\S+) '
                      r'("(?:[^"\\]|\\.)*") '
                      r'("(?:[^"\\]|\\.)*"|-) (\d+)(?: (.*))?$', code)
        if not m:
            raise HSErr("IR: bad contract", ln)
        vals, names = [], []
        if m.group(7):
            for part in m.group(7).split(", "):
                nm, _, tv = part.partition("=")
                if not nm or not tv:
                    raise HSErr("IR: bad contract values", ln)
                names.append(nm)
                vals.append(_temp(tv, ln))
        f = m.group(5)
        return _n("contract", ln, cond=_temp(m.group(1), ln),
                  kind=m.group(2), eid="contract." + m.group(2),
                  fn=m.group(3), text=_unq(m.group(4), ln),
                  file=None if f == "-" else _unq(f, ln),
                  cline=int(m.group(6)), names=names, vals=vals)
    if code.startswith("import "):
        return _n("import", ln, name=code[7:])
    if code.startswith("setattr "):
        _, o, nm, v = code.split()
        return _n("setattr", ln, obj=_temp(o, ln), name=nm,
                  val=_temp(v, ln))
    if code.startswith("sdecl "):
        _, nm, ut, src = code.split()
        _check_stype(ut, ln)
        return _n("sdecl", ln, name=nm, utype=ut, src=_temp(src, ln))
    if code.startswith("sstore "):
        _, pp, vv = code.split()
        return _n("sstore", ln, ptr=_temp(pp, ln), val=_temp(vv, ln))
    if code.startswith("sfstore "):
        _, o, nm, ix, vv = code.split()
        return _n("sfstore", ln, obj=_temp(o, ln), name=nm,
                  idx=None if ix == "-" else _temp(ix, ln), val=_temp(vv, ln))
    if code.startswith("sset "):
        _, nm, src = code.split()
        return _n("sset", ln, name=nm, src=_temp(src, ln))
    if code.startswith("dset "):
        _, nm, src = code.split()
        return _n("dset", ln, name=nm, src=_temp(src, ln))
    if code.startswith("stvar "):
        _, name, src = code.split()
        return _n("stvar", ln, name=name, src=_temp(src, ln))
    if code.startswith("stglobal "):
        _, name, src = code.split()
        return _n("stglobal", ln, name=name, src=_temp(src, ln))
    if code.startswith("setindex "):
        _, o, ix, v = code.split()
        return _n("setindex", ln, obj=_temp(o, ln), idx=_temp(ix, ln),
                  val=_temp(v, ln))
    m = _re.match(r"(%\d+) = (.*)$", code)
    if not m:
        raise HSErr("IR: bad instruction", ln)
    dest, rhs = m.group(1), m.group(2)
    if rhs.startswith("const "):
        return _n("const", ln, dest=dest, val=_const_val(rhs[6:], ln))
    if rhs.startswith("load "):
        return _n("load", ln, dest=dest, name=rhs[5:])
    if rhs.startswith("mkfunc "):
        return _n("mkfunc", ln, dest=dest, func=rhs[7:])
    if rhs.startswith("bin "):
        _, op, l, r = rhs.split()
        return _n("bin", ln, dest=dest, binop=op, l=_temp(l, ln),
                  r=_temp(r, ln))
    if rhs.startswith("un "):
        _, op, v = rhs.split()
        return _n("un", ln, dest=dest, unop=op, v=_temp(v, ln))
    if rhs == "exc_str":
        return _n("exc_str", ln, dest=dest)
    if rhs.startswith("call "):
        m2 = _re.match(r"(%\d+)\((.*)\)$", rhs[5:])
        if not m2:
            raise HSErr("IR: bad call", ln)
        args = [] if m2.group(2) == "" else [_temp(a.strip(), ln)
                                            for a in _split_top(m2.group(2))]
        return _n("call", ln, dest=dest, fn=_temp(m2.group(1), ln), args=args)
    if rhs.startswith("build_list "):
        inner = rhs[11:]
        if not (inner.startswith("[") and inner.endswith("]")):
            raise HSErr("IR: bad build_list", ln)
        inner = inner[1:-1]
        items = [] if inner == "" else [_temp(a.strip(), ln)
                                       for a in _split_top(inner)]
        return _n("build_list", ln, dest=dest, items=items)
    if rhs == "build_dict" or rhs.startswith("build_dict "):
        rest = rhs[10:].strip()
        pairs = []
        if rest != "":
            # pairs are `(temp: temp)` units joined by ") ("; temps never
            # nest, so a flat scan is exact (a ", "-split would not be:
            # the dump joins pairs with a space, not a comma)
            for pm in _re.finditer(r"\(([^()]*): ([^()]*)\)", rest):
                pairs.append((_temp(pm.group(1), ln),
                              _temp(pm.group(2), ln)))
            if " ".join(f"({k}: {v})" for k, v in pairs) != rest:
                raise HSErr("IR: bad build_dict", ln)
        return _n("build_dict", ln, dest=dest, pairs=pairs)
    if rhs.startswith("index "):
        _, o, ix = rhs.split()
        return _n("index", ln, dest=dest, obj=_temp(o, ln), idx=_temp(ix, ln))
    if rhs.startswith("attr "):
        _, o, nm = rhs.split()
        return _n("attr", ln, dest=dest, obj=_temp(o, ln), name=nm)
    if rhs.startswith("slice "):
        _, o, s, e = rhs.split()
        return _n("slice", ln, dest=dest, obj=_temp(o, ln),
                  start=None if s == "-" else _temp(s, ln),
                  stop=None if e == "-" else _temp(e, ln))
    if rhs.startswith("iterseq "):
        return _n("iterseq", ln, dest=dest, src=_temp(rhs[8:], ln))
    if rhs.startswith("sconst "):
        _, st, vv = rhs.split()
        _check_stype(st, ln)
        return _n("sconst", ln, dest=dest, stype=st, val=int(vv, 0))
    if rhs.startswith("sload "):
        return _n("sload", ln, dest=dest, name=rhs[6:])
    if rhs.startswith("sbin "):
        _, op, l, r = rhs.split()
        return _n("sbin", ln, dest=dest, binop=op, l=_temp(l, ln),
                  r=_temp(r, ln))
    if rhs.startswith("sun "):
        _, op, v = rhs.split()
        return _n("sun", ln, dest=dest, unop=op, v=_temp(v, ln))
    if rhs.startswith("scall "):
        m2 = _re.match(r"(\w[\w:]*)\((.*)\)$", rhs[6:])
        if not m2:
            raise HSErr("IR: bad scall", ln)
        args = [] if m2.group(2) == "" else [_temp(a.strip(), ln)
                                            for a in _split_top(m2.group(2))]
        return _n("scall", ln, dest=dest, name=m2.group(1), args=args)
    if rhs.startswith("sderef "):
        return _n("sderef", ln, dest=dest, v=_temp(rhs[7:], ln))
    if rhs.startswith("sfield "):
        _, o, nm, ix = rhs.split()
        return _n("sfield", ln, dest=dest, obj=_temp(o, ln), name=nm,
                  idx=None if ix == "-" else _temp(ix, ln))
    if rhs.startswith("box "):
        return _n("box", ln, dest=dest, src=_temp(rhs[4:], ln))
    if rhs.startswith("sraw "):
        return _n("sraw", ln, dest=dest, src=_temp(rhs[5:], ln))
    if rhs.startswith("snz "):
        return _n("snz", ln, dest=dest, src=_temp(rhs[4:], ln))
    if rhs.startswith("svarptr "):
        conv, var = rhs[8:].split()
        if conv not in ("as_ptr", "as_int"):
            raise HSErr("IR: bad svarptr", ln)
        return _n("svarptr", ln, dest=dest, conv=conv, var=var)
    if rhs.startswith("sstr "):
        return _n("sstr", ln, dest=dest, val=_unq(rhs[5:], ln))
    if rhs.startswith("ssizeof "):
        st = rhs[8:]
        _check_stype_dict(st, ln)
        return _n("ssizeof", ln, dest=dest, stype=st)
    if rhs.startswith("phi "):
        rest = rhs[4:]
        arms = []
        for pm in _re.finditer(r"\[([^]]*): (%\d+)\]", rest):
            arms.append((_label(pm.group(1), ln), pm.group(2)))
        if not arms or " ".join(f"[{a}: {t}]" for a, t in arms) != rest:
            raise HSErr("IR: bad phi", ln)
        return _n("phi", ln, dest=dest, arms=arms)
    raise HSErr("IR: bad instruction", ln)


def _check_stype_dict(st, ln):
    # ssizeof accepts plain scalar types and struct names (existence
    # checked at runtime, like interp)
    if st in ("I64", "U64", "Ptr"):
        return
    if not _re.match(r"[A-Za-z_][A-Za-z0-9_]*$", st):
        raise HSErr("IR: bad static type", ln)


def _check_stype(st, ln):
    if st in ("I64", "U64", "Ptr", "LIT"):
        return
    if st.startswith("Ptr:") and _LABEL_RE.match(st[4:]):
        return
    raise HSErr("IR: bad static type", ln)


def _temp(s, ln):
    if not _re.match(r"%\d+$", s):
        raise HSErr("IR: bad temp", ln)
    return s


def _label(s, ln):
    if not _LABEL_RE.match(s):
        raise HSErr("IR: bad label", ln)
    return s


# ---------- reference interpreter (must match interp.py) ----------

from interp import disp, wrap_i64, is_num, is_int, tname
from interp import HSBuiltin, UnsafeVal
from interp import coerce, unbox, box, wrap_u64, is_ptr, ptr_struct
from interp import struct_field, struct_size

_US_MEM = bytearray(1 << 20)
_US_TOP = 8


def _us_alloc(n, ln):
    global _US_TOP
    if n < 0:
        raise HSErr(f"alloc of negative size {n}", ln)
    n = (n + 7) & ~7
    if _US_TOP + n > len(_US_MEM):
        raise HSErr("unsafe: out of memory (1MB sim)", ln)
    addr = _US_TOP
    for i in range(addr, addr + n):
        _US_MEM[i] = 0
    _US_TOP += n
    return addr


def _us_check(addr, size, ln):
    if addr == 0:
        raise HSErr("null pointer dereference", ln)
    if interp.us_foreign(addr, size):
        return
    if addr < 0 or addr + size > len(_US_MEM):
        raise HSErr("unsafe: address out of bounds", ln)


def _us_load(addr, size, ln):
    _us_check(addr, size, ln)
    if interp.us_foreign(addr, size):
        return interp.us_load(addr, size, ln)
    return int.from_bytes(_US_MEM[addr:addr + size], "little")


def _us_store(addr, size, v, ln):
    _us_check(addr, size, ln)
    if interp.us_foreign(addr, size):
        return interp.us_store(addr, size, v, ln)
    _US_MEM[addr:addr + size] = (v & ((1 << (size * 8)) - 1)).to_bytes(
        size, "little")


def _sbinop(op, l, r, ln):
    # transcribe interp.sev_bin: l/r are UnsafeVal, result is UnsafeVal
    lt, lv = l.utype, l.val
    rt, rv = r.utype, r.val
    if op in ("==", "!="):
        if is_ptr(lt) or is_ptr(rt):
            if not (is_ptr(lt) and is_ptr(rt)):
                raise HSErr(f"cannot compare {lt} and {rt}", ln)
            eq = 1 if lv == rv else 0
        else:
            kinds = {lt, rt} - {"LIT"}
            if kinds == {"I64", "U64"}:
                raise HSErr("cannot compare I64 and U64 (convert "
                            "explicitly)", ln)
            tgt = (kinds.pop() if kinds else "I64")
            eq = 1 if coerce(lt, lv, tgt, ln) == coerce(rt, rv, tgt,
                                                       ln) else 0
        return UnsafeVal("I64", eq if op == "==" else 1 - eq)
    if op in ("<", ">", "<=", ">="):
        if is_ptr(lt) or is_ptr(rt):
            raise HSErr("cannot order pointers (use == / !=)", ln)
        if lt != rt and ("I64" in (lt, rt) and "U64" in (lt, rt)):
            raise HSErr("cannot compare I64 and U64 (convert explicitly)",
                        ln)
        tgt = lt if lt != "LIT" else (rt if rt != "LIT" else "I64")
        a = coerce(lt, lv, tgt, ln)
        b = coerce(rt, rv, tgt, ln)
        if op == "<":
            res = a < b
        elif op == ">":
            res = a > b
        elif op == "<=":
            res = a <= b
        else:
            res = a >= b
        return UnsafeVal("I64", 1 if res else 0)
    if is_ptr(lt) or is_ptr(rt):
        lxs, rxs = ptr_struct(lt), ptr_struct(rt)
        if op == "+" and lxs and rt in ("I64", "U64", "LIT"):
            return UnsafeVal(lt, (lv + coerce(rt, rv, "I64", ln) *
                                  struct_size(lxs, ln)) & ((1 << 64) - 1))
        if op == "+" and rxs and lt in ("I64", "U64", "LIT"):
            return UnsafeVal(rt, (rv + coerce(lt, lv, "I64", ln) *
                                  struct_size(rxs, ln)) & ((1 << 64) - 1))
        if op == "-" and lxs and rt in ("I64", "U64", "LIT"):
            return UnsafeVal(lt, (lv - coerce(rt, rv, "I64", ln) *
                                  struct_size(lxs, ln)) & ((1 << 64) - 1))
        if op == "-" and lxs and rxs and lxs == rxs:
            d = lv - rv
            q = abs(d) // struct_size(lxs, ln)
            return UnsafeVal("I64", wrap_i64(-q if d < 0 else q))
        if lt == "Ptr" or rt == "Ptr":
            if op == "+" and lt == "Ptr" and rt in ("I64", "U64", "LIT"):
                return UnsafeVal("Ptr", (lv + coerce(rt, rv, "I64", ln)) &
                                 ((1 << 64) - 1))
            if op == "+" and rt == "Ptr" and lt in ("I64", "U64", "LIT"):
                return UnsafeVal("Ptr", (rv + coerce(lt, lv, "I64", ln)) &
                                 ((1 << 64) - 1))
            if op == "-" and lt == "Ptr" and rt in ("I64", "U64", "LIT"):
                return UnsafeVal("Ptr", (lv - coerce(rt, rv, "I64", ln)) &
                                 ((1 << 64) - 1))
            if op == "-" and lt == "Ptr" and rt == "Ptr":
                return UnsafeVal("I64", wrap_i64(lv - rv))
        raise HSErr(f"cannot apply '{op}' to pointers", ln)
    tgt = lt if lt != "LIT" else (rt if rt != "LIT" else "I64")
    a = coerce(lt, lv, tgt, ln)
    b = coerce(rt, rv, tgt, ln)
    if op == "+":
        res = a + b
    elif op == "-":
        res = a - b
    elif op == "*":
        res = a * b
    elif op == "/":
        if b == 0:
            raise HSErr("division by zero", ln)
        res = abs(a) // abs(b)
        if (a < 0) != (b < 0):
            res = -res
    elif op == "%":
        if b == 0:
            raise HSErr("division by zero", ln)
        res = abs(a) % abs(b)
        if a < 0:
            res = -res
    elif op == "&":
        res = a & b
    elif op == "|":
        res = a | b
    elif op == "^":
        res = a ^ b
    elif op == "<<":
        if b < 0 or b > 63:
            raise HSErr(f"shift count {b} out of range (0..63)", ln)
        res = a << b
    elif op == ">>":
        if b < 0 or b > 63:
            raise HSErr(f"shift count {b} out of range (0..63)", ln)
        res = a >> b
    else:
        raise HSErr(f"bad operator {op}", ln)
    return UnsafeVal(tgt, wrap_i64(res) if tgt == "I64" else wrap_u64(res))


def _scallop(name, args, ln):
    # transcribe interp.sev_call (static builtins only)
    import interp as _interp
    if name not in _interp.UNSAFE_BUILTINS:
        raise HSErr(f"cannot call '{name}' from unsafe (only: "
                    f"{', '.join(sorted(_interp.UNSAFE_BUILTINS))})", ln)
    if name == "call0":
        if len(args) != 1:
            raise HSErr("call0 wants call0(p)", ln)
        return UnsafeVal("I64", _interp.us_call0(args[0].utype, args[0].val, ln))
    if name == "alloc":
        if len(args) != 1:
            raise HSErr("alloc wants alloc(n)", ln)
        at, av = args[0].utype, args[0].val
        n = coerce(at, av, "I64", ln)
        return UnsafeVal("Ptr", _us_alloc(n, ln))
    if name in ("load8", "load32", "load64"):
        if len(args) != 1:
            raise HSErr(f"{name} wants {name}(p)", ln)
        pt, pv = args[0].utype, args[0].val
        if not is_ptr(pt):
            raise HSErr(f"{name} needs Ptr, got {pt}", ln)
        return UnsafeVal("I64", wrap_i64(_us_load(
            pv, _interp.UNSAFE_SIZES[name], ln)))
    if name in ("store8", "store32", "store64"):
        if len(args) != 2:
            raise HSErr(f"{name} wants {name}(p, v)", ln)
        pt, pv = args[0].utype, args[0].val
        if not is_ptr(pt):
            raise HSErr(f"{name} needs Ptr, got {pt}", ln)
        vt, vv = args[1].utype, args[1].val
        vv = coerce(vt, vv, "I64", ln)
        size = _interp.UNSAFE_SIZES[name]
        _us_store(pv, size, vv, ln)
        return UnsafeVal("I64", wrap_i64(vv & ((1 << (size * 8)) - 1)))
    if name == "as_ptr":
        if len(args) != 1:
            raise HSErr("as_ptr wants as_ptr(int)", ln)
        at, av = args[0].utype, args[0].val
        if at not in ("LIT", "I64", "U64") and not is_ptr(at):
            raise HSErr(f"as_ptr needs an integer, got {at}", ln)
        return UnsafeVal("Ptr", unbox(av, "Ptr", ln))
    if name == "as_int":
        if len(args) != 1:
            raise HSErr("as_int wants as_int(p)", ln)
        pt, pv = args[0].utype, args[0].val
        if not is_ptr(pt):
            raise HSErr(f"as_int needs Ptr, got {pt}", ln)
        return UnsafeVal("U64", pv)
    if name == "asm":
        raise HSErr("asm requires native build (hs.py build)", ln)
    raise HSErr(f"bad unsafe call {name}", ln)


def _sdecl_exec(frame, name, utype, v, ln):
    if name in frame.vars:
        raise HSErr(f"'{name}' already defined in this scope", ln)
    frame.vars[name] = UnsafeVal(utype, coerce(v.utype, v.val, utype, ln))


def _sset_exec(frame, name, v, ln):
    # mirror ex() set in unsafe: coerce into an existing static, else
    # box into a dynamic binding (globals-aware like env.set).
    f = frame
    while f is not None:
        if name in f.vars:
            if isinstance(f.vars[name], UnsafeVal):
                f.vars[name] = UnsafeVal(
                    f.vars[name].utype,
                    coerce(v.utype, v.val, f.vars[name].utype, ln))
            else:
                frame.set(name, box(v.utype, v.val, ln))
            return
        f = f.parent
    frame.set(name, box(v.utype, v.val, ln))


def _sload_exec(frame, name, ln):
    f = frame
    while f is not None:
        if name in f.vars:
            v = f.vars[name]
            if isinstance(v, UnsafeVal):
                return v
            return UnsafeVal("I64", unbox(v, "I64", ln))
        f = f.parent
    raise HSErr(f"unknown variable '{name}'", ln)


def _sfield_exec(obj, name, idx, ln):
    st, sv = obj.utype, obj.val
    xs = ptr_struct(st)
    if xs is None:
        raise HSErr(f"cannot access field of {st} (need a struct "
                    "pointer)", ln)
    if sv == 0:
        raise HSErr("null pointer dereference", ln)
    ft, off, count = struct_field(xs, name, ln)
    if count > 1:
        if idx is None:
            raise HSErr(f"array field '{name}' needs an index", ln)
        i = coerce(idx.utype, idx.val, "I64", ln)
        if i < 0 or i >= count:
            raise HSErr(f"index {i} out of range for '{name}'[{count}]",
                        ln)
    else:
        if idx is not None:
            raise HSErr(f"field '{name}' is not an array", ln)
        i = 0
    v = _us_load(sv + off + i * 8, 8, ln)
    if ft in ("I64", "U64"):
        return UnsafeVal(ft, wrap_i64(v) if ft == "I64" else wrap_u64(v))
    return UnsafeVal(ft, v & ((1 << 64) - 1))


def _sunop(op, v, ln):
    st, sv = v.utype, v.val
    if op == "neg":
        if is_ptr(st):
            raise HSErr("cannot negate Ptr", ln)
        if st == "LIT":
            return UnsafeVal("LIT", -sv)
        if st == "I64":
            return UnsafeVal("I64", wrap_i64(-sv))
        return UnsafeVal("U64", wrap_u64(-sv))
    if op == "unot":
        if is_ptr(st):
            raise HSErr("cannot bitwise-not Ptr", ln)
        return UnsafeVal(st, wrap_i64(~sv) if st != "U64" else wrap_u64(~sv))
    if op == "not":
        return UnsafeVal("I64", 0 if sv != 0 else 1)
    raise HSErr(f"IR: bad sunop '{op}'", ln)


class IRFunc:
    def __init__(self, fdef, closure, line):
        self.fdef = fdef
        self.closure = closure
        self.line = line


class IRMod:
    def __init__(self, name, frame, basedir):
        self.name = name
        self.frame = frame
        self.basedir = basedir

    def __repr__(self):
        return f"<module {self.name}>"


_IR_MODS = {}  # abspath -> {"state": "busy"|"done", "mod": IRMod}
_IR_SHELL = {}  # dotted name -> IRMod (empty parent packages)
_BUILTIN_ROOT = None


def _ir_find(name, basedir, ln):
    rel = name.replace(".", "/")
    dirs = [basedir] + [d for d in os.environ.get("HSPATH", "").split(":")
                        if d] + [os.getcwd()]
    for d in dirs:
        if not d:
            continue
        for suffix in (".holy", ".hs"):
            p = os.path.join(d, rel + suffix)
            if os.path.isfile(p):
                return os.path.abspath(p)
    raise HSErr(f"cannot find module '{name}'", ln)


def _ir_shell(name):
    m = _IR_SHELL.get(name)
    if m is None:
        f = Frame(parent=_BUILTIN_ROOT, root=None, is_root=True)
        f.basedir = ""
        m = IRMod(name, f, "")
        _IR_SHELL[name] = m
    return m


def _ir_load(name, path, ln):
    ent = _IR_MODS.get(path)
    if ent is not None:
        if ent["state"] == "done":
            return ent["mod"]
        raise HSErr(f"circular import '{name}'", ln)
    with open(path, encoding="utf-8") as f:
        src = f.read()
    try:
        interp.reset_parse_state()
        prog = interp.parse_program(src, path=path)
    except HSErr as e:
        raise HSErr(f"in module '{name}': {e.msg}", e.line)
    mod = IRMod(name, None, os.path.dirname(path))
    _IR_MODS[path] = {"state": "busy", "mod": mod}
    try:
        pfx = name + "."
        sub = build_module(prog, pfx)
        verify_module(sub)
        _FUNCS.update(sub["funcs"])
        f = Frame(parent=_BUILTIN_ROOT, root=None, is_root=True,
                  gnames=sub["funcs"][sub["entry"]]["globals"])
        f.basedir = os.path.dirname(path)
        mod.frame = f
        try:
            _exec(sub["funcs"][sub["entry"]], f)
        except _Ret:
            pass  # module body finished (same as falling off the end)
    except HSErr as e:
        del _IR_MODS[path]
        raise HSErr(f"in module '{name}': {e.msg}", e.line)
    _IR_MODS[path] = {"state": "done", "mod": mod}
    return mod


def _ir_import(name, frame, ln):
    # returns (leafmod, topmod, topname); the caller binds topname.
    if "." in name:
        parent, _, leaf = name.rpartition(".")
        try:
            pmod = _ir_import(parent, frame, ln)[0]
        except HSErr as e:
            if f"cannot find module '{parent}'" not in str(e):
                raise
            pmod = _ir_shell(parent)
        path = _ir_find(name, frame.basedir, ln)
        leafmod = _ir_load(name, path, ln)
        pmod.frame.vars[leaf] = leafmod
        topname = name.split(".")[0]
        try:
            topmod = _ir_import(topname, frame, ln)[0]
        except HSErr:
            topmod = _ir_shell(topname)
        return leafmod, topmod, topname
    if name in _IR_SHELL:
        m = _IR_SHELL[name]
        return m, m, name
    path = _ir_find(name, frame.basedir, ln)
    m = _ir_load(name, path, ln)
    return m, m, name


class _Ret(Exception):
    def __init__(self, value):
        self.value = value


class _Jump(Exception):
    # transfer to a handler frame: unwinds _call frames until the _exec
    # loop owning the target frame catches it.
    def __init__(self, frame, label, err=None):
        self.frame = frame
        self.label = label
        self.err = err


_THANDLERS = []  # (frame, handler_label): innermost last
_ACTIVE = []  # (msg, line) of errors currently handled (bare raise)


def _owns(hframe, frame):
    f = frame
    while f is not None:
        if f is hframe:
            return True
        f = f.parent
    return False


class Frame:
    def __init__(self, parent=None, root=None, is_root=False, gnames=(),
                 basedir=""):
        self.vars = {}
        self.parent = parent
        self.root = self if is_root else root
        self.globals = set(gnames)
        self.basedir = basedir or (parent.basedir if parent is not None
                                   else "")

    def get(self, name, line):
        f = self
        while f is not None:
            if name in f.vars:
                return f.vars[name]
            f = f.parent
        raise HSErr(f"unknown variable '{name}'", line)

    def set(self, name, val):
        if name in self.globals:
            self.root.vars[name] = val
        else:
            self.vars[name] = val


def _binop(op, l, r, ln):
    if op in ("<<", ">>", "&", "|", "^"):
        if not is_int(l) or not is_int(r):
            raise HSErr(f"operator '{op}' needs Ints, got "
                        f"{tname(l)} and {tname(r)}", ln)
        if op == "&":
            return l & r
        if op == "|":
            return l | r
        if op == "^":
            return l ^ r
        if r < 0 or r > 63:
            raise HSErr(f"shift count {r} out of range (0..63)", ln)
        if op == "<<":
            return chk62(l << r)
        return l >> r
    if op == "+":
        if is_num(l) and is_num(r):
            if isinstance(l, float) or isinstance(r, float):
                return float(l) + float(r)
            return chk62(l + r)
        if isinstance(l, str) and isinstance(r, str):
            return l + r
        if isinstance(l, list) and isinstance(r, list):
            return l + r
        raise HSErr(f"cannot add {tname(l)} and {tname(r)}", ln)
    if op in ("-", "*", "/", "%"):
        if not (is_num(l) and is_num(r)):
            raise HSErr(f"operator '{op}' needs numbers, got "
                        f"{tname(l)} and {tname(r)}", ln)
        if op == "-":
            return (float(l) - float(r)) if isinstance(l, float) or \
                isinstance(r, float) else chk62(l - r)
        if op == "*":
            return (float(l) * float(r)) if isinstance(l, float) or \
                isinstance(r, float) else chk62(l * r)
        if op == "/":
            if r == 0:
                raise HSErr("division by zero", ln)
            return float(l) / float(r)
        if op == "%":
            if r == 0:
                raise HSErr("division by zero", ln)
            if isinstance(l, float) or isinstance(r, float):
                return float(l) % float(r)
            return l % r
    if op in ("==", "!="):
        try:
            eq = (l == r)
        except Exception:
            eq = False
        if isinstance(eq, bool):
            return eq if op == "==" else (not eq)
        return bool(eq) if op == "==" else (not bool(eq))
    if op in ("<", ">", "<=", ">="):
        if is_num(l) and is_num(r):
            a, b = (l, r) if (isinstance(l, int) and isinstance(r, int)) else (float(l), float(r))
        elif isinstance(l, str) and isinstance(r, str):
            a, b = l, r
        else:
            raise HSErr(f"cannot compare {tname(l)} and {tname(r)}", ln)
        if op == "<":
            return a < b
        if op == ">":
            return a > b
        if op == "<=":
            return a <= b
        return a >= b
    raise HSErr(f"IR: bad binop '{op}'", ln)


def _unop(op, v, ln):
    if op == "neg":
        if is_num(v):
            return -v
        raise HSErr(f"cannot negate {tname(v)}", ln)
    if op == "unot":
        if not is_int(v):
            raise HSErr(f"cannot bitwise-not {tname(v)}", ln)
        return wrap_i64(~v)
    if op == "not":
        return not v
    raise HSErr(f"IR: bad unop '{op}'", ln)


def _index(obj, idx, ln):
    if isinstance(obj, (list, str)):
        if not is_num(idx) or isinstance(idx, float):
            raise HSErr("index must be Int", ln)
        i = int(idx)
        if i < 0:
            i += len(obj)
        if i < 0 or i >= len(obj):
            raise HSErr("index out of range", ln)
        return obj[i]
    if isinstance(obj, dict):
        if not interp._keyok(idx):
            raise HSErr("dict key must be Str or Int", ln)
        if idx not in obj:
            raise HSErr(f"key {idx!r} not found", ln)
        return obj[idx]
    raise HSErr(f"cannot index {tname(obj)}", ln)


def _slice(obj, start, stop, ln):
    lo = start
    if lo is not None and (not isinstance(lo, int) or isinstance(lo, bool)):
        raise HSErr("slice index must be Int", ln)
    hi = stop
    if hi is not None and (not isinstance(hi, int) or isinstance(hi, bool)):
        raise HSErr("slice index must be Int", ln)
    if isinstance(obj, (list, str)):
        n = len(obj)
        a = lo if lo is not None else 0
        b = hi if hi is not None else n
        if a < 0:
            a += n
        if b < 0:
            b += n
        a = max(0, min(a, n))
        b = max(0, min(b, n))
        return obj[a:b] if a < b else obj[:0]
    raise HSErr(f"cannot slice {tname(obj)}", ln)


def _setindex(obj, idx, val, ln):
    if isinstance(obj, list):
        if not is_num(idx) or isinstance(idx, float):
            raise HSErr("index must be Int", ln)
        i = int(idx)
        if i < 0:
            i += len(obj)
        if i < 0 or i >= len(obj):
            raise HSErr("index out of range", ln)
        obj[i] = val
        return
    if isinstance(obj, dict):
        if not interp._keyok(idx):
            raise HSErr("dict key must be Str or Int", ln)
        obj[idx] = val
        return
    raise HSErr(f"cannot assign into {tname(obj)}", ln)


def _iterseq(v, ln):
    if isinstance(v, dict):
        return list(v.keys())
    if isinstance(v, (list, str)):
        return v
    raise HSErr(f"not iterable: {tname(v)}", ln)


def _call(fn, args, ln):
    if isinstance(fn, HSBuiltin):
        if fn.name == "read_mem":
            return _b_read_mem(args, ln)
        if fn.name not in IR_BUILTINS:
            raise HSErr(f"IR: builtin '{fn.name}' not in subset", ln)
        return fn.fn(args, ln)
    if isinstance(fn, IRFunc):
        fdef = fn.fdef
        if len(args) != len(fdef["params"]):
            raise HSErr(f"{fdef.get('xname', fdef['dispname'])} wants {len(fdef['params'])} "
                        f"args, got {len(args)}", ln)
        fr = Frame(parent=fn.closure, root=fn.closure.root,
                   gnames=fdef["globals"])
        for n, v in zip(fdef["params"], args):
            fr.vars[n] = v
        fr.call_ln = ln
        # the call trace an uncaught error prints, shared with the interpreter
        # so the two Python routes cannot drift: the frame goes on before the
        # body runs and comes off however it leaves
        import interp as _ip
        _name = fdef.get("dispname") or fdef.get("name") or "?"
        _qn = fdef.get("name") or ""
        _file = _qn.rsplit(".", 1)[0].split(".")[-1] + ".holy" if "." in _qn else None
        _ip.push_frame(_name, _file, ln)
        try:
            try:
                _exec(fdef, fr)
            except _Ret as r:
                return r.value
            return None
        except HSErr as e:
            if getattr(e, "trace", None) is None:
                e.trace = _ip.trace_lines(e.line)
            raise
        finally:
            _ip.pop_frame()
    raise HSErr(f"not callable: {tname(fn)}", ln)


_PROFILE = None


def _exec(fdef, frame):
    if _PROFILE is not None:
        _PROFILE.enter(fdef, frame)
    by = {b["label"]: b for b in fdef["blocks"]}
    temps = {}
    lab = fdef["entry"]
    prev = None
    while True:
        b = by[lab]
        if _PROFILE is not None:
            _PROFILE.block(fdef, lab)
        try:
            for ins in b["instrs"]:
                _step(ins, temps, frame, prev)
            tm = b["term"]
            if tm["term"] == "jmp":
                prev, lab = lab, tm["to"]
            elif tm["term"] == "br":
                prev = lab
                lab = tm["then"] if temps[tm["cond"]] else tm["els"]
            elif tm["term"] == "ret":
                raise _Ret(temps[tm["val"]]
                           if tm["val"] is not None else None)
            elif tm["term"] == "raise":
                _do_raise(temps[tm["src"]] if tm["src"] is not None
                          else None, tm["line"], bare=tm["src"] is None)
            else:
                raise HSErr("IR: bad terminator", tm["line"])
        except _Jump as j:
            if j.frame is not frame:
                raise
            _ACTIVE.append(j.err)
            lab, prev = j.label, None
        except HSErr as e:
            tgt = _unwind(frame)
            if tgt is None:
                raise
            hframe, hlab = tgt
            if hframe is not frame:
                raise _Jump(hframe, hlab, (e.msg, e.line))
            _ACTIVE.append((e.msg, e.line))
            lab, prev = hlab, None


def _unwind(frame):
    # drop handlers of dead frames; return (frame, label) of the
    # innermost handler owning this frame chain, or None.
    while _THANDLERS and not _owns(_THANDLERS[-1][0], frame):
        _THANDLERS.pop()
    if not _THANDLERS:
        return None
    return _THANDLERS.pop()


def _do_raise(v, ln, bare):
    if v is None:
        if not _ACTIVE:
            raise HSErr("raise without active exception", ln)
        msg, eline = _ACTIVE[-1]
        raise HSErr(msg, eline)
    if not isinstance(v, str):
        raise HSErr("raise wants Str", ln)
    raise HSErr(v, ln)


def _step(ins, temps, frame, prev):
    op = ins["op"]
    ln = ins["line"]
    if op == "const":
        v = ins["val"]
        temps[ins["dest"]] = chk62(v) if isinstance(v, int) else v
    elif op == "load":
        v = frame.get(ins["name"], ln)
        # dynamic reads auto-box statics, like interp's ev var
        if isinstance(v, UnsafeVal):
            v = box(v.utype, v.val, ln)
        temps[ins["dest"]] = v
    elif op == "stvar":
        frame.set(ins["name"], temps[ins["src"]])
    elif op == "stglobal":
        frame.root.vars[ins["name"]] = temps[ins["src"]]
    elif op == "mkfunc":
        temps[ins["dest"]] = IRFunc(_FUNCS[ins["func"]], frame, ln)
    elif op == "ffi":
        ex = ins.get("_ex")
        if ex is None:
            cdll = interp.ffi_load(ins["lib"], frame.basedir, ln)
            ex = ins["_ex"] = interp.HSExtern(
                ins["sym"], ins["rtype"],
                list(zip(ins["pnames"], ins["ptypes"])), cdll, ln, ins.get("fixed"))
        temps[ins["dest"]] = ex.call(
            [frame.get(n, ln) for n in ins["pnames"]],
            getattr(frame, "call_ln", ln))
    elif op == "bin":
        temps[ins["dest"]] = _binop(ins["binop"], temps[ins["l"]],
                                    temps[ins["r"]], ln)
    elif op == "un":
        temps[ins["dest"]] = _unop(ins["unop"], temps[ins["v"]],
                                   ln)
    elif op == "call":
        temps[ins["dest"]] = _call(temps[ins["fn"]],
                                  [temps[a] for a in ins["args"]], ln)
    elif op == "print":
        sys.stdout.write(" ".join(
            disp(temps[a]) for a in ins["args"]) + "\n")
    elif op == "import":
        _leaf, top, topname = _ir_import(ins["name"], frame, ln)
        frame.set(topname, top)
    elif op == "attr":
        obj = temps[ins["obj"]]
        if not isinstance(obj, IRMod):
            raise HSErr("only modules have attributes", ln)
        nm = ins["name"]
        if nm not in obj.frame.vars:
            raise HSErr(f"module '{obj.name}' has no attribute "
                        f"'{nm}'", ln)
        temps[ins["dest"]] = obj.frame.vars[nm]
    elif op == "setattr":
        obj = temps[ins["obj"]]
        if not isinstance(obj, IRMod):
            raise HSErr("only modules have attributes", ln)
        obj.frame.vars[ins["name"]] = temps[ins["val"]]
    elif op == "build_list":
        temps[ins["dest"]] = [temps[x] for x in ins["items"]]
    elif op == "build_dict":
        d = {}
        for k, v in ins["pairs"]:
            kk = temps[k]
            if not interp._keyok(kk):
                raise HSErr("dict key must be Str or Int", ln)
            d[kk] = temps[v]
        temps[ins["dest"]] = d
    elif op == "index":
        temps[ins["dest"]] = _index(temps[ins["obj"]],
                                    temps[ins["idx"]], ln)
    elif op == "slice":
        temps[ins["dest"]] = _slice(
            temps[ins["obj"]],
            temps[ins["start"]] if ins["start"] is not None else None,
            temps[ins["stop"]] if ins["stop"] is not None else None,
            ln)
    elif op == "setindex":
        _setindex(temps[ins["obj"]], temps[ins["idx"]],
                  temps[ins["val"]], ln)
    elif op == "iterseq":
        temps[ins["dest"]] = _iterseq(temps[ins["src"]], ln)
    elif op == "contract":
        if not temps[ins["cond"]]:
            raise HSErr(contract_message(ins, [temps[v] for v in ins["vals"]]), ln)
    elif op == "phi":
        for al, at in ins["arms"]:
            if al == prev:
                temps[ins["dest"]] = temps[at]
                break
        else:
            raise HSErr("IR: no phi arm for entry", ln)
    elif op == "try_push":
        _THANDLERS.append((frame, ins["handler"]))
    elif op == "try_pop":
        if _THANDLERS and _THANDLERS[-1][0] is frame:
            _THANDLERS.pop()
    elif op == "exc_str":
        if not _ACTIVE:
            raise HSErr("raise without active exception", ln)
        msg, eline = _ACTIVE[-1]
        temps[ins["dest"]] = msg + (f" at line {eline}" if eline
                                    else "")
    elif op == "exc_pop":
        if _ACTIVE:
            _ACTIVE.pop()
    elif op == "unbind":
        frame.vars.pop(ins["name"], None)
    elif op == "reraise":
        if not _ACTIVE:
            raise HSErr("raise without active exception", ln)
        msg, eline = _ACTIVE[-1]
        raise HSErr(msg, eline)
    elif op == "sconst":
        temps[ins["dest"]] = UnsafeVal(ins["stype"], ins["val"])
    elif op == "sload":
        temps[ins["dest"]] = _sload_exec(frame, ins["name"], ln)
    elif op == "sdecl":
        _sdecl_exec(frame, ins["name"], ins["utype"],
                    temps[ins["src"]], ln)
    elif op == "sset":
        _sset_exec(frame, ins["name"], temps[ins["src"]], ln)
    elif op == "dset":
        v = temps[ins["src"]]
        f = frame
        while f is not None:
            if ins["name"] in f.vars:
                if isinstance(f.vars[ins["name"]], UnsafeVal):
                    f.vars[ins["name"]] = UnsafeVal(
                        f.vars[ins["name"]].utype,
                        unbox(v, f.vars[ins["name"]].utype, ln))
                else:
                    f.vars[ins["name"]] = v
                break
            f = f.parent
        else:
            frame.set(ins["name"], v)
    elif op == "sstore":
        pv = temps[ins["ptr"]]
        vv = temps[ins["val"]]
        if not is_ptr(pv.utype):
            raise HSErr(f"cannot store through {pv.utype} (need Ptr)", ln)
        if vv.utype not in ("LIT", "I64", "U64"):
            raise HSErr(f"cannot store {vv.utype} to memory (need "
                        "integer)", ln)
        _us_store(pv.val, 8, coerce(vv.utype, vv.val, "I64", ln) &
                  ((1 << 64) - 1), ln)
    elif op == "sfstore":
        obj = temps[ins["obj"]]
        xs = ptr_struct(obj.utype)
        if xs is None:
            raise HSErr(f"cannot store field of {obj.utype} (need a "
                        "struct pointer)", ln)
        if obj.val == 0:
            raise HSErr("null pointer dereference", ln)
        ft, off, count = struct_field(xs, ins["name"], ln)
        if count > 1:
            if ins["idx"] is None:
                raise HSErr(f"array field '{ins['name']}' needs an index",
                            ln)
            ix = temps[ins["idx"]]
            i = coerce(ix.utype, ix.val, "I64", ln)
            if i < 0 or i >= count:
                raise HSErr(f"index {i} out of range for "
                            f"'{ins['name']}'[{count}]", ln)
        else:
            if ins["idx"] is not None:
                raise HSErr(f"field '{ins['name']}' is not an array", ln)
            i = 0
        vv = temps[ins["val"]]
        _us_store(obj.val + off + i * 8, 8,
                  coerce(vv.utype, vv.val, ft, ln) & ((1 << 64) - 1), ln)
    elif op == "sbin":
        temps[ins["dest"]] = _sbinop(ins["binop"], temps[ins["l"]],
                                     temps[ins["r"]], ln)
    elif op == "sun":
        temps[ins["dest"]] = _sunop(ins["unop"], temps[ins["v"]], ln)
    elif op == "scall":
        temps[ins["dest"]] = _scallop(
            ins["name"], [temps[a] for a in ins["args"]], ln)
    elif op == "sderef":
        v = temps[ins["v"]]
        if not is_ptr(v.utype):
            raise HSErr(f"cannot dereference {v.utype} (need Ptr)", ln)
        temps[ins["dest"]] = UnsafeVal(
            "I64", wrap_i64(_us_load(v.val, 8, ln)))
    elif op == "sfield":
        temps[ins["dest"]] = _sfield_exec(
            temps[ins["obj"]], ins["name"],
            temps[ins["idx"]] if ins["idx"] is not None else None, ln)
    elif op == "box":
        v = temps[ins["src"]]
        temps[ins["dest"]] = box(v.utype, v.val, ln)
    elif op == "sraw":
        temps[ins["dest"]] = temps[ins["src"]].val
    elif op == "snz":
        v = temps[ins["src"]]
        if not isinstance(v, UnsafeVal):
            raise HSErr("IR: snz of dynamic", ln)
        temps[ins["dest"]] = UnsafeVal("I64", 0 if v.val == 0 else 1)
    elif op == "svarptr":
        # as_ptr/as_int of a direct variable: interp evaluates the var
        # statically (sev) then applies the builtin's own type rule.
        v = _sload_exec(frame, ins["var"], ln)
        if ins["conv"] == "as_ptr":
            if v.utype not in ("LIT", "I64", "U64") and \
                    not is_ptr(v.utype):
                raise HSErr(f"as_ptr needs an integer, got {v.utype}", ln)
            temps[ins["dest"]] = UnsafeVal("Ptr", unbox(v.val, "Ptr", ln))
        else:
            if not is_ptr(v.utype):
                raise HSErr(f"as_int needs Ptr, got {v.utype}", ln)
            temps[ins["dest"]] = UnsafeVal("U64", v.val)
    elif op == "sstr":
        temps[ins["dest"]] = ins["val"]
    elif op == "serr":
        raise HSErr(ins["imsg"], ln)
    elif op == "ssizeof":
        st = ins["stype"]
        if st in ("I64", "U64", "Ptr"):
            temps[ins["dest"]] = UnsafeVal("I64", 8)
        else:
            import interp as _interp2
            temps[ins["dest"]] = UnsafeVal(
                "I64", _interp2.struct_size(st, ln))
    else:
        raise HSErr(f"IR: bad op '{op}'", ln)


_FUNCS = {}


def build_module(prog, pfx=""):
    b = Builder(pfx)
    m = b.build(prog, pfx)
    import iropt
    iropt.optimize_module(m)
    return m


def _run_module(m, basedir=""):
    global _FUNCS, _BUILTIN_ROOT, _US_TOP
    _FUNCS = m["funcs"]
    _IR_MODS.clear()
    _IR_SHELL.clear()
    _THANDLERS.clear()
    _ACTIVE.clear()
    _US_TOP = 8  # deterministic addresses per run (fresh-process parity)
    verify_module(m)
    root = Frame(is_root=True)
    for n, fn in interp.BUILTINS.items():
        root.vars[n] = interp.HSBuiltin(n, fn)
    root.basedir = basedir
    _BUILTIN_ROOT = root
    frame = Frame(parent=root, root=root,
                  gnames=m["funcs"][m["entry"]]["globals"])
    frame.basedir = basedir
    frame.root = frame  # `global` writes to the main frame, like interp's
    # gbase (the builtins env stays reachable as the parent chain)
    main = m["funcs"][m["entry"]]
    try:
        _exec(main, frame)
    except _Ret:
        pass  # top-level return ends the program (interp would traceback;
        # IR defines it as a clean exit — see plan Task 1)
    except RecursionError:
        raise HSErr("recursion too deep", None)


def run_module(m, basedir="", profile=None):
    # Collection is opt-in and is always cleared, including on runtime errors.
    global _PROFILE
    previous = _PROFILE
    _PROFILE = profile
    try:
        return _run_module(m, basedir)
    finally:
        _PROFILE = previous


def main(argv):
    if len(argv) < 2:
        print("usage: ir.py prog.holy [args...]", file=sys.stderr)
        return 2
    try:
        with open(argv[1], encoding="utf-8") as f:
            src = f.read()
    except OSError as e:
        print(f"error: cannot read {argv[1]}: {e.strerror or e}",
              file=sys.stderr)
        return 1
    try:
        interp.reset_parse_state()
        prog = interp.parse_program(src)
        # B72b: the same static scan every other route runs, so this driver
        # refuses an undefined name before running instead of dying on it.
        try:
            import hs as _hs
            _hs.scan_program(prog, argv[1])
        except HSErr as e:
            print(str(e), file=sys.stderr)
            return 1        # the driver refused the program
        interp.MAIN_PATH = os.path.basename(argv[1])
        run_module(build_module(prog),
                   os.path.dirname(os.path.abspath(argv[1])))
    except interp.HSExit as e:
        return e.code        # exit(code): the program's own code
    except HSOvf:
        sys.stderr.write("error: Int outside the 62-bit range\n")
        return 97
    except HSErr as e:
        print(str(e), file=sys.stderr)
        for _t in (getattr(e, "trace", None) or ()):
            print(_t, file=sys.stderr)
        return 70           # died rather than saying it failed
    except RecursionError:
        print("error: recursion too deep", file=sys.stderr)
        return 70
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
