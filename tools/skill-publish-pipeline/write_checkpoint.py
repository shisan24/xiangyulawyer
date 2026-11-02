# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""写本轮留痕与断点。"""
import json
import os

W = r'[本地路径]'
fp = json.load(open(os.path.join(W, 'reports', 'units-fingerprint-20261026.json'), encoding='utf-8'))
frozen = json.load(open(os.path.join(W, 'reports', 'frozen-manifest.json'), encoding='utf-8'))
delta = json.load(open(os.path.join(W, 'reports', 'delta-20261026.json'), encoding='utf-8'))

skills = [r for r in fp if r['group'] == 'reports/units-publishable.json' and r.get('changed') is True]
toolsgrp = [r for r in fp if r['group'] == 'reports/tools-units-src.json' and r.get('changed') is True]

ck = {
    'date': '2026-10-26',
    'remote_head_before': 'df08ee1b49a520547955b59e68d66f30f6b65bf0',
    'remote_head_after': '5342d034a168dcfee4acaf9707e391916dfb8eff',
    'frozen': {k: v for k, v in frozen['trees'].items()},
    'skills_done': [{'name': r['name'], 'files': r['files'], 'mtime': r['mtime']} for r in skills],
    'tools_groups_done': [r['name'] for r in toolsgrp if 'cangjie' not in r['name']],
    'deferred': {
        'tools/cangjie-pipeline': '逐书一次性脚本（87 新增 + 约 55 变更）未发布：属各书工作目录内的一次性 build/ocr/review 脚本，'
                                  '复用价值低、文件名即书名片段。需先定「是否把逐书目录写进 gen_units_tools.py 的 skip_dirs」再放行。',
        'tools/skill-publish-pipeline/sanitize.py': '本轮回滚未发布：新增 LITERAL_FIXES 条目含原文串（楼盘名/区县名），'
                                                    'code_frame 的 FORCE_BLANK 未覆盖 LITERAL_FIXES，直接发布等于把真名再写回公开工具。需先扩展外置规则。',
    },
    'next_run_hint': '先读本断点；skills 侧 91 单元已全部过闸，仅 cangjie 逐书脚本与 sanitize.py 待放行。',
}
json.dump(ck, open(os.path.join(W, 'reports', 'sync-checkpoint.json'), 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)
print('checkpoint written; skills_done', len(ck['skills_done']))
