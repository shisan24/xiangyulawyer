# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""把工具/插件增量（本轮排除 tools/cangjie-pipeline 逐书脚本）落入 repo。"""
import filecmp
import os
import shutil

S = 'staging-tools-pub-20261026'
R = 'repo'
SEP = chr(92)
SKIP = {'README.md', '.gitignore', 'LICENSE', '技能总览.md'}
DEFER_PREFIX = 'tools/cangjie-pipeline/'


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

deferred = [f for f in add + chg if f.startswith(DEFER_PREFIX)]
todo = [f for f in add + chg if not f.startswith(DEFER_PREFIX)]

copied = []
for f in todo:
    dst = os.path.join(R, f.replace('/', SEP))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(os.path.join(S, f), dst)
    copied.append(f)

print('已复制', len(copied), '；延后(cangjie)', len(deferred))
for f in copied:
    print('  ->', f)
for f in deferred:
    print('  .. defer', f)
