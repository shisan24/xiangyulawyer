# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
import json, os, hashlib, datetime, sys

SEP = chr(92)
PUB = sys.argv[1] if len(sys.argv) > 1 else 'reports/units-publishable-20261102.json'
OUT = sys.argv[2] if len(sys.argv) > 2 else 'reports/units-fingerprint-20261102.json'


def unit_files(p):
    out = []
    for r, ds, fs in os.walk(p):
        ds[:] = [d for d in ds if d not in ('__pycache__', '.git')]
        for f in fs:
            if f.endswith(('.bak', '.pyc')):
                continue
            fp_ = os.path.join(r, f)
            try:
                if os.path.getsize(fp_) == 0:
                    continue
            except OSError:
                continue
            out.append(fp_)
    return out


def fp(p):
    h = hashlib.sha256()
    n = 0
    mx = 0
    for fp_ in sorted(unit_files(p)):
        rel = os.path.relpath(fp_, p).replace(SEP, '/')
        b = open(fp_, 'rb').read()
        h.update(rel.encode())
        h.update(str(len(b)).encode())
        h.update(hashlib.sha256(b).digest())
        n += 1
        mx = max(mx, os.path.getmtime(fp_))
    return h.hexdigest()[:16], n, mx


base = {}
for bf in ('reports/units-fingerprint-20261026.json', 'reports/units-fingerprint-20261102.json'):
    if os.path.isfile(bf):
        for x in json.load(open(bf, encoding='utf-8')):
            base.setdefault(x['name'], x)

res = []
for u in json.load(open(PUB, encoding='utf-8')):
    p = u['path']
    if not os.path.isfile(os.path.join(p, 'SKILL.md')):
        res.append({'name': u['name'], 'fp': None, 'files': 0, 'mtime': '', 'state': 'NOSKILL'})
        continue
    f, n, mx = fp(p)
    mt = datetime.datetime.fromtimestamp(mx).strftime('%m-%d %H:%M') if mx else ''
    b = base.get(u['name'])
    if b is None or b.get('fp') is None and b.get('files') in (None, 0):
        state = 'NEW'
    elif b.get('files') != n:
        state = 'FILECOUNT'
    elif b.get('mtime') != mt:
        state = 'MTIME'
    elif b.get('fp') and b.get('fp') != f:
        state = 'FP'
    else:
        state = 'same'
    res.append({'name': u['name'], 'fp': f, 'files': n, 'mtime': mt,
                'base_files': (b or {}).get('files'), 'base_mtime': (b or {}).get('mtime'),
                'state': state})

ch = [r for r in res if r['state'] not in ('same', 'NOSKILL')]
print('publishable', len(res), 'with SKILL.md', len([r for r in res if r['state'] != 'NOSKILL']), 'changed', len(ch))
for r in ch:
    print('%-10s %-55s files %s->%s mtime %s->%s' % (r['state'], r['name'], r.get('base_files'), r['files'], r.get('base_mtime'), r['mtime']))
print('NOSKILL:', [r['name'] for r in res if r['state'] == 'NOSKILL'])
json.dump(res, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
