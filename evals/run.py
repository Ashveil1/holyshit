#!/usr/bin/env python3
"""Programming-task eval for hs. No model calls: this is the checker.

  python3 evals/run.py --reference            # validate the suite with ref/*.holy
  python3 evals/run.py --solutions DIR        # score DIR/<task id>.holy (pass@1)
  add --json for machine output, --task ID to run one task

A task passes when every case (command-line args -> exact stdout, exit 0)
matches. Missing solution file = fail. Prompts are in tasks.json."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HS = os.path.join(os.path.dirname(HERE), "hs.py")


def run_case(path, args):
    try:
        r = subprocess.run([sys.executable, HS, "run", path] + args,
                           capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return None, "timeout", "timeout", None
    # The first line, not the last: an uncaught error now prints its call
    # chain after the message, so the message is the first line and the last
    # one is a frame. Tasks match on err_has against the message. The tail is
    # kept as well - it is where a host-level refusal shows up ("Exec format
    # error"), and the CI skip rule reads it from the printed output.
    lines = r.stderr.strip().split("\n") if r.returncode else [""]
    return r.stdout, lines[0], lines[-1], r.returncode


def warm(path, args):
    """Pay the one-time build outside any case's timeout.

    The first `hs run` of a tree builds the JIT driver (about a minute, and
    more on a loaded runner). Counted inside run_case's 60s hang guard, a cold
    cache reads as a hung program: it did, on CI, as soon as the source key
    changed and the cache missed. The guard is about the program.
    """
    try:
        subprocess.run([sys.executable, HS, "run", path] + args,
                       capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        pass


def score(tasks, dirpath):
    res = []
    for t in tasks:
        path = os.path.join(dirpath, t["id"] + ".holy")
        item = {"id": t["id"], "passed": False, "cases": 0, "failed": []}
        if not os.path.exists(path):
            item["failed"].append("missing solution")
            res.append(item)
            continue
        ok = True
        for i, c in enumerate(t["cases"]):
            out, err, err_tail, rc = run_case(path, c["args"])
            item["cases"] += 1
            # a case may expect a failure: "rc" (default 0) and "err_has"
            # (a fragment the last stderr line must contain). This is how a
            # task can require a contract: only a clause prints that text.
            want_rc = c.get("rc", 0)
            frag = c.get("err_has")
            bad = out != c["out"] or rc != want_rc or \
                (frag is not None and frag not in (err or "")) or \
                (frag is None and err)
            if bad:
                ok = False
                item["failed"].append({"case": i, "args": c["args"], "want": c["out"],
                                       "got": out, "err": err, "rc": rc,
                                       "stderr_tail": err_tail if rc else ""})
        item["passed"] = ok
        res.append(item)
    return res


def main(argv):
    as_json = "--json" in argv
    tasks = json.load(open(os.path.join(HERE, "tasks.json")))
    if "--task" in argv:
        tid = argv[argv.index("--task") + 1]
        tasks = [t for t in tasks if t["id"] == tid]
    if "--reference" in argv:
        d = os.path.join(HERE, "ref")
    elif "--solutions" in argv:
        d = argv[argv.index("--solutions") + 1]
    else:
        print(__doc__)
        return 2
    # the one-time driver build is not a case: warm it first, if there is a
    # program to warm it with
    for t in tasks:
        wpath = os.path.join(d, t["id"] + ".holy")
        if os.path.exists(wpath):
            warm(wpath, t["cases"][0]["args"] if t["cases"] else [])
            break
    res = score(tasks, d)
    n = sum(1 for r in res if r["passed"])
    if as_json:
        print(json.dumps({"passed": n, "total": len(res), "pass_at_1": n / max(1, len(res)),
                          "tasks": res}, indent=1))
    else:
        for r in res:
            print(("ok   " if r["passed"] else "FAIL ") + r["id"],
                  "" if r["passed"] else json.dumps(r["failed"])[:300])
            if not r["passed"]:
                # the tail on its own line: a host refusal is reported there,
                # and the CI skip rule reads the suite's output, not its JSON
                for f in r["failed"]:
                    if f.get("stderr_tail"):
                        print("  stderr: " + f["stderr_tail"][:300])
        print(f"{n}/{len(res)} passed")
    return 0 if n == len(res) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
