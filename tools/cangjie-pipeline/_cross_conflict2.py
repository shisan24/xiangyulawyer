# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
'''跨书同主题冲突扫描 v2（只读）。
改动：①认新文件名「民事指导速查_*」并按 5 列格式解析；②用 n-gram 倒排做候选分块，
避免 1.2 万条两两比较；③输出极性相反 / 数字不同两类候选，供人工逐对读。
'''
import os, re, glob, json, difflib, collections

ROOT = r'[本地路径]'
OUTDIR = r'[本地路径]'
EXCL = ('00-索引', '00-总索引', '重复清单', '重叠对照', '定位表')
BOOKS = {
    '刑事证据审查速查': '刑事证据', '涉税刑案速查': '涉税刑案', '辩护人认为速查': '辩护人认为',
    '全案无罪速查': '全案无罪', '公司股权转让裁判规则': '股权转让', '公司法速查': '公司法',
    '婚姻家庭审判思路速查': '婚姻家庭', '合同审查要点速查': '合同审查', '民事争点归纳速查': '争点归纳',
    '庭上制胜速查': '庭上制胜', '调岗调薪与裁员速查': '调岗裁员', '交通事故争点速查': '交通事故',
    '法律文书写作速查': '文书范本', '民事指导速查': '民事指导', '民事审判指导速查': '民事指导',
}
NEG = ['不予支持', '不予准许', '不成立', '无效', '不得', '不能', '不属于', '不适用', '无需', '不以', '不支持', '不予受理', '驳回']
POS = ['应予支持', '支持', '成立', '有效', '可以', '属于', '适用', '应当', '予以支持']
NUM = re.compile(r'\d+(?:\.\d+)?\s*(?:个月|月|年|日|天|周|%|倍|万元|元|次|‰)')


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
                if len(c) == 5:            # 卷|分组|规则|要点|出处
                    title, rule, tag = c[2], c[3], c[4]
                    m = re.search(r'（(M\d+-p\d+-\d+)）', tag)
                    i = m.group(1) if m else tag
                elif len(c) == 6:          # id|kind|title|rule|source|note 类
                    i, title, rule = c[0], c[2], c[3]
                elif len(c) == 3:
                    i, title, rule = '', c[0], c[1]
                elif len(c) == 2:
                    i, title, rule = '', c[0].split('（')[0], c[1]
                else:
                    continue
                if not re.search(r'[\u4e00-\u9fff]', title) or len(title) < 5:
                    continue
                # 出处列里的页码
                pm = re.search(r'p\d+', rule) or re.search(r'p\d+', tag) if len(c) == 5 else re.search(r'p\d+', c[4] if len(c) > 4 else '')
                items.append({'book': book, 'file': b, 'id': i, 'title': title,
                              'rule': rule, 'page': pm.group(0) if pm else ''})
    return items


def grams(s, n=3):
    s = re.sub(r'[^\u4e00-\u9fff]', '', s)
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))}


def polar(text):
    return sum(text.count(x) for x in NEG), sum(text.count(x) for x in POS)


def main():
    items = load()
    by_book = collections.Counter(i['book'] for i in items)
    print('载入 %d 条，%d 本书：%s' % (len(items), len(by_book), dict(by_book)))
    # 倒排分块
    idx = collections.defaultdict(list)
    for k, it in enumerate(items):
        for g in grams(it['title']):
            idx[g].append(k)
    cand = collections.Counter()
    for g, ks in idx.items():
        if len(ks) > 300:            # 过泛的 gram 跳过
            continue
        for a in range(len(ks)):
            for b in range(a + 1, len(ks)):
                i, j = ks[a], ks[b]
                if items[i]['book'] == items[j]['book']:
                    continue
                cand[(i, j)] += 1
    print('分块后候选对 %d（未去重前）' % len(cand))
    pairs = []
    for (i, j), shared in cand.items():
        if shared < 2:
            continue
        a, b = items[i], items[j]
        s = difflib.SequenceMatcher(None, a['title'], b['title']).ratio()
        if s < 0.45:
            continue
        na, pa = polar(a['rule']); nb, pb = polar(b['rule'])
        opp = (na > pa and pb > nb) or (nb > pb and pa > na)
        nums_a, nums_b = set(NUM.findall(a['rule'])), set(NUM.findall(b['rule']))
        numdiff = bool(nums_a and nums_b and nums_a != nums_b)
        if not (opp or numdiff):
            continue
        score = s + (0.35 if opp else 0) + (0.15 if numdiff else 0)
        pairs.append({'score': round(score, 2), 'sim': round(s, 2), 'opp': opp, 'numdiff': numdiff,
                      'a': a, 'b': b, 'na': [sorted(nums_a)[:3], sorted(nums_b)[:3]]})
    pairs.sort(key=lambda x: -x['score'])
    print('候选对 %d，其中极性相反 %d' % (len(pairs), sum(1 for p in pairs if p['opp'])))
    cnt = collections.Counter('%s×%s' % (p['a']['book'], p['b']['book']) for p in pairs)
    print('配对分布 top12：', cnt.most_common(12))
    lines = ['# 跨书同主题冲突候选（2026-10-26 重跑，含民事 100 册全量）', '',
             '> 只读扫描：标题相似度 ≥0.45 且（结论极性相反 或 关键数字不同）。',
             '> 极性判定用词表（支持/不予支持、有效/无效 等），**必然有假阳性**，须逐对读原文判。',
             '> 民事指导条目为 100 册全量（金额 条），其余书为既有速查。', '']
    for k, p in enumerate(pairs[:150], 1):
        lines.append('## %d. [%.2f] %s vs %s' % (k, p['score'], p['a']['book'], p['b']['book']))
        lines.append('')
        lines.append('- **%s**｜%s｜%s｜%s' % (p['a']['book'], p['a']['id'], p['a']['page'], p['a']['title'][:40]))
        lines.append('  %s' % p['a']['rule'][:220])
        lines.append('- **%s**｜%s｜%s｜%s' % (p['b']['book'], p['b']['id'], p['b']['page'], p['b']['title'][:40]))
        lines.append('  %s' % p['b']['rule'][:220])
        lines.append('- 极性相反：%s｜数字不同：%s %s' % (p['opp'], p['numdiff'], p['na'] if p['numdiff'] else ''))
        lines.append('')
    open(os.path.join(OUTDIR, '跨书冲突候选_20261026.md'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    json.dump(pairs, open(os.path.join(OUTDIR, '跨书冲突候选_20261026.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print('写出', os.path.join(OUTDIR, '跨书冲突候选_20261026.md'))


if __name__ == '__main__':
    main()
