# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
'''跨书同主题冲突扫描：找同一问题上不同书给出相反/不同尺度的条目对。
只读，不改任何速查；结果写 verify 目录供人工判读。'''
import os, re, glob, json, difflib, collections

ROOT = r'[本地路径]'
OUTDIR = r'[本地路径]'
CJK = re.compile(r'[\u4e00-\u9fff]')
EXCL = ('00-索引', '重复清单', '重叠对照', '定位表')
BOOKS = {
 '刑事证据审查速查': '刑事证据', '涉税刑案速查': '涉税刑案', '辩护人认为速查': '辩护人认为',
 '全案无罪速查': '全案无罪', '公司股权转让裁判规则': '股权转让', '公司法速查': '公司法',
 '婚姻家庭审判思路速查': '婚姻家庭', '合同审查要点速查': '合同审查', '民事争点归纳速查': '争点归纳',
 '庭上制胜速查': '庭上制胜', '调岗调薪与裁员速查': '调岗裁员', '交通事故争点速查': '交通事故',
 '法律文书写作速查': '文书范本', '民事审判指导速查': '民事指导',
}
NEG = ['不予支持', '不予准许', '不成立', '无效', '不得', '不能', '不属于', '不适用', '无需', '不以', '不支持']
POS = ['应予支持', '支持', '成立', '有效', '可以', '属于', '适用', '应当']
NUM = re.compile(r'\d+(?:\.\d+)?\s*(?:个月|月|年|日|天|周|%|倍|万元|元|次)')


def load():
    items = []
    bases = glob.glob(os.path.join(ROOT, '*', 'references')) + glob.glob(os.path.join(ROOT, '*', '*', 'references'))
    for base in bases:
        for f in glob.glob(os.path.join(base, '*.md')):
            b = os.path.basename(f)
            book = next((v for k, v in BOOKS.items() if b.startswith(k)), None)
            if not book or any(x in b for x in EXCL):
                continue
            for line in open(f, encoding='utf-8', errors='ignore'):
                if not line.startswith('|'):
                    continue
                c = [x.strip() for x in line.strip().strip('|').split('|')]
                if len(c) == 6:
                    i, title, rule = c[0], c[2], c[3]
                elif len(c) == 3:
                    i, title, rule = '', c[0], c[1]
                elif len(c) == 2:
                    i, title, rule = '', c[0].split('（')[0], c[1]
                else:
                    continue
                if not re.search(r'[\u4e00-\u9fff]', title) or len(title) < 4:
                    continue
                items.append({'book': book, 'file': b, 'id': i, 'title': title, 'rule': rule})
    return items


def polar(text):
    n = sum(text.count(x) for x in NEG)
    p = sum(text.count(x) for x in POS)
    return n, p


def main():
    items = load()
    print('载入条目', len(items), '本书', len({i['book'] for i in items}))
    pairs = []
    for i in range(len(items)):
        a = items[i]
        for j in range(i + 1, len(items)):
            b = items[j]
            if a['book'] == b['book']:
                continue
            ta, tb = a['title'], b['title']
            if len(ta) < 6 or len(tb) < 6:
                continue
            s = difflib.SequenceMatcher(None, ta, tb).ratio()
            if s < 0.42:
                continue
            na, pa = polar(a['rule']); nb, pb = polar(b['rule'])
            opp = (na > pa and pb > nb) or (pb > nb and na > pa) or ((na > 0) != (nb > 0) and s >= 0.6)
            nums_a, nums_b = set(NUM.findall(a['rule'])), set(NUM.findall(b['rule']))
            numdiff = bool(nums_a and nums_b and nums_a != nums_b)
            score = s + (0.35 if opp else 0) + (0.15 if numdiff else 0)
            if opp or numdiff:
                pairs.append({'score': round(score, 2), 'sim': round(s, 2), 'opp': opp, 'numdiff': numdiff,
                              'a': a, 'b': b, 'na': [sorted(nums_a)[:3], sorted(nums_b)[:3]]})
    pairs.sort(key=lambda x: -x['score'])
    print('候选对', len(pairs), '其中极性相反', sum(1 for p in pairs if p['opp']))
    lines = ['# 跨书同主题冲突候选（2026-10-24 机器扫描）', '',
             '> 只读扫描：标题相似度 ≥0.42 且（结论极性相反 或 关键数字不同）的跨书条目对。',
             '> 极性判定用词表（支持/不予支持、有效/无效、可以/不得 等），**必然有假阳性**，须逐对读原文判。',
             '> 用途：找出两本书对同一问题给不同尺度的条目，供办案时选口径。', '']
    for k, p in enumerate(pairs[:120], 1):
        lines.append('## %d. [%.2f] %s vs %s' % (k, p['score'], p['a']['book'], p['b']['book']))
        lines.append('')
        lines.append('- **%s**｜%s｜%s' % (p['a']['book'], p['a']['id'], p['a']['title'][:40]))
        lines.append('  %s' % p['a']['rule'][:200])
        lines.append('- **%s**｜%s｜%s' % (p['b']['book'], p['b']['id'], p['b']['title'][:40]))
        lines.append('  %s' % p['b']['rule'][:200])
        lines.append('- 极性相反：%s｜数字不同：%s %s' % (p['opp'], p['numdiff'], p['na'] if p['numdiff'] else ''))
        lines.append('')
    open(os.path.join(OUTDIR, '跨书冲突候选.md'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    json.dump(pairs, open(os.path.join(OUTDIR, '跨书冲突候选.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('写出', os.path.join(OUTDIR, '跨书冲突候选.md'))
    # 主题聚类概览
    cnt = collections.Counter()
    for p in pairs:
        cnt['%s×%s' % (p['a']['book'], p['b']['book'])] += 1
    print('配对分布 top10：', cnt.most_common(10))


if __name__ == '__main__':
    main()
