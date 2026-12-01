"""Run a repl binary over the Stage A fixtures; classify. Usage: run_baseline.py BIN OUT.json
Per sentence in a fresh dir. correct=extraction equals clean (S,O); false=extraction with other S/O;
miss=none. Reports precision/recall-style counts separately, with per-class and lost-correct lists."""
import json, os, re, subprocess, sys, tempfile, collections
env = dict(os.environ, LD_LIBRARY_PATH=os.path.expanduser('~/gcdev/lib'))
rows = json.load(open(os.path.join(os.path.dirname(__file__), 'stageA_v1.fixtures.json')))
def run(b, s):
    with tempfile.TemporaryDirectory() as d:
        out = subprocess.run([b], input='read %s\nreadings\nquit\n' % s, capture_output=True, text=True, cwd=d, env=env).stdout
    return [(m.group(1).strip(), m.group(2).strip()) for m in re.finditer(r'^\([a-z]\) (.+?) \| is-a \| (.+?) - ', out, re.M)]
res = []
for r in rows:
    t = run(sys.argv[1], r['text'])
    st = 'miss' if not t else ('correct' if t == [(r['S'], r['O'])] else 'false')
    res.append(dict(r, extracted=t, status=st))
json.dump(res, open(sys.argv[2], 'w'), ensure_ascii=False, indent=0)
c = collections.Counter((r['split'], r['kind'], r.get('cls', ''), r['status']) for r in res)
for k in sorted(c): print(*k, c[k])
