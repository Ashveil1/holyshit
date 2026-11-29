#!/usr/bin/env python3
"""Polite, bounded Wikipedia article fetch for the L2 track (AI-authored pipeline / not human-validated).

Why this is a script and not agent/fetch.holy: the in-language fetch is plain http only (no TLS) and
Wikipedia is https-only. This script does the network step; the agent reads the cached plain text
through its existing offline-corpus path (`read corpus <lineage>: <text>`), as DATA.

Politeness: identifying User-Agent, one request per second, disk cache (a cached article is never
re-fetched), hard cap of 20 articles per run, no crawling (explicit titles only, API not scraping),
revision pinned by id once recorded in the manifest.
Licence: Wikipedia text is CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/). The cache
stays OUTSIDE git (tests/l2/cache/ is gitignored); the manifest records title, revid, url, sha256.
"""
import hashlib, json, sys, time, urllib.parse, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / 'tests/l2/cache'
UA = 'holyshit-agent/0.1 (AI-authored research reader; https://github.com/Ashveil1/holyshit; polite, cached, 1 req/s)'
MAX_PER_RUN = 20

def api(lang, params):
    url = 'https://%s.wikipedia.org/w/api.php?%s' % (lang, urllib.parse.urlencode(params))
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode('utf-8'))

def fetch(lang, title, revid=None):
    CACHE.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256((lang + ':' + title).encode()).hexdigest()[:16]
    f = CACHE / (key + '.json')
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8')), False
    p = {'action': 'query', 'prop': 'extracts|revisions', 'explaintext': 1, 'rvprop': 'ids',
         'format': 'json', 'formatversion': 2, 'redirects': 1}
    if revid:
        p['revids'] = revid
    else:
        p['titles'] = title
    d = api(lang, p)
    pg = d['query']['pages'][0]
    rec = {'lang': lang, 'title': pg['title'], 'revid': pg['revisions'][0]['revid'], 'text': pg['extract'],
           'url': 'https://%s.wikipedia.org/wiki/%s' % (lang, urllib.parse.quote(pg['title'].replace(' ', '_'))),
           'license': 'CC BY-SA 4.0', 'retrieved': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
    rec['sha256'] = hashlib.sha256(rec['text'].encode('utf-8')).hexdigest()
    f.write_text(json.dumps(rec, ensure_ascii=False), encoding='utf-8')
    time.sleep(1.0)
    return rec, True

if __name__ == '__main__':
    man = json.loads((ROOT / 'tests/l2/articles.json').read_text(encoding='utf-8'))
    arts = man['articles'][:MAX_PER_RUN]
    out = []
    for a in arts:
        rec, fresh = fetch(a['lang'], a['title'], a.get('revid'))
        out.append({k: rec[k] for k in ('lang', 'title', 'revid', 'url', 'sha256', 'license')} | {'chars': len(rec['text'])})
        print(('fetched ' if fresh else 'cached  ') + rec['lang'], rec['title'], rec['revid'], len(rec['text']))
    (ROOT / 'tests/l2/articles.pinned.json').write_text(json.dumps(out, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
