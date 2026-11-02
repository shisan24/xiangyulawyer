# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
import json, os, hashlib, time, datetime

SEP = chr(92)
BASE_TS = time.mktime(time.strptime('2026-10-26 15:29:00', '%Y-%m-%d %H:%M:%S'))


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


base = {x['name']: x for x in json.load(open('reports/units-fingerprint-20261026.json', encoding='utf-8'))}

res = []
for namejson in ['reports/units-publishable.json', 'reports/tools-units-src.json']:
    for u in json.load(open(namejson, encoding='utf-8')):
        p = u['path']
        if not os.path.isdir(p):
            res.append({'group': namejson, 'name': u['name'], 'fp': None, 'files': 0, 'mtime': '', 'state': 'MISSING'})
            continue
        f, n, mx = fp(p)
        mt = datetime.datetime.fromtimestamp(mx).strftime('%m-%d %H:%M') if mx else ''
        b = base.get(u['name'])
        if b is None:
            state = 'NEW'
        elif b.get('files') != n:
            state = 'FILECOUNT'
        elif b.get('mtime') != mt:
            state = 'MTIME'
        else:
            state = 'same'
        res.append({'group': namejson, 'name': u['name'], 'fp': f, 'files': n, 'mtime': mt,
                    'base_files': (b or {}).get('files'), 'base_mtime': (b or {}).get('mtime'),
                    'state': state})

for namejson in ['reports/units-publishable.json', 'reports/tools-units-src.json']:
    ch = [r for r in res if r['group'] == namejson and r['state'] != 'same']
    tot = [r for r in res if r['group'] == namejson]
    print('==', namejson, 'total', len(tot), 'changed', len(ch))
    for r in ch:
        print('   %-12s %-55s files %s->%s mtime %s->%s' % (r['state'], r['name'], r.get('base_files'), r['files'], r.get('base_mtime'), r['mtime']))
print('MISSING:', [r['name'] for r in res if r['state'] == 'MISSING'])
json.dump(res, open('reports/units-fingerprint-20261102.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
