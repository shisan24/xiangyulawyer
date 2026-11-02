# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""逐单元提交增量（不推送）。"""
import json
import os
import subprocess

W = r'[本地路径]'
REPO = os.path.join(W, 'repo')


def git(*args, check=True):
    r = subprocess.run(['git'] + list(args), cwd=REPO, capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    if check and r.returncode != 0:
        print('FAIL', args, (r.stderr or '')[:300])
        raise SystemExit(1)
    return r


d = json.load(open(os.path.join(W, 'reports', 'delta-20261026.json'), encoding='utf-8'))
commits = 0

for n in d['added'] + d['changed']:
    slug = n.split('/')[-1]
    git('add', 'skills/' + slug)
    st = git('diff', '--cached', '--name-only').stdout.strip()
    if not st:
        continue
    git('commit', '-q', '-m', 'skill: ' + slug)
    commits += 1
print('技能提交', commits)

for slug in d['orphan']:
    git('add', '-A', 'skills/' + slug, check=False)
st = git('diff', '--cached', '--name-only').stdout.strip()
if st:
    git('commit', '-q', '-m', 'skill: 移除已改名/合并的旧单元')
    print('删除提交 1')

for grp in ['tools/skill-publish-pipeline', 'tools/hermes-personal-scripts', 'tools/tang-assistant',
            'tools/mineru', 'plugins/lawyer-workbench', 'plugins/digest-board',
            'plugins/memory-dashboard', 'plugins/provider-limits']:
    p = os.path.join(REPO, grp.replace('/', os.sep))
    if not os.path.isdir(p):
        continue
    git('add', grp)
    st = git('diff', '--cached', '--name-only').stdout.strip()
    if not st:
        continue
    git('commit', '-q', '-m', 'tools: ' + grp.split('/')[-1] if grp.startswith('tools') else 'plugins: ' + grp.split('/')[-1])
    print('提交', grp, len(st.splitlines()), '文件')

git('add', '-A')
st = git('diff', '--cached', '--name-only').stdout.strip()
if st:
    git('commit', '-q', '-m', 'docs: 库说明、技能总览与目录说明')
    print('收尾提交', len(st.splitlines()), '文件')

log = git('log', '--oneline').stdout.count('\n')
print('git log 行数', log)
print('status:', git('status', '--short').stdout.strip()[:300] or '(clean)')
