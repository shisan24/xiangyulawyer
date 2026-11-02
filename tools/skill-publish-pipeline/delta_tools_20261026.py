# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""工具/插件公开稿与 repo 现有件的增量比对。"""
import filecmp
import os

S = 'staging-tools-pub-20261026'
R = 'repo'
SEP = chr(92)
SKIP = {'README.md', '.gitignore', 'LICENSE', '技能总览.md'}


def files(root):
    out = set()
    for r, ds, fs in os.walk(root):
        if '.git' in r.split(os.sep):
            continue
        for f in fs:
            out.add(os.path.relpath(os.path.join(r, f), root).replace(SEP, '/'))
    return out


sf = files(S) - SKIP
rf = files(R) - SKIP
add = sorted(sf - rf)
chg = [f for f in sorted(sf & rf)
       if not filecmp.cmp(os.path.join(S, f), os.path.join(R, f), shallow=False)]
gone = sorted(rf - sf)
print('ADD', len(add))
for f in add[:60]:
    print('  +', f, os.path.getsize(os.path.join(S, f)))
print('ADD groups:', sorted({f.split('/')[1] if f.startswith(('tools/', 'plugins/')) else f for f in add}))
print('CHG', len(chg))
for f in chg:
    print('  ~', f)
print('ONLY-IN-REPO', len(gone))
for f in gone[:20]:
    print('  -', f)
