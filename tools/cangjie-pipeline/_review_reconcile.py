# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""复核第三轮：逐本核对「汇报条数 vs 实际安装表格行数」，并区分 T3/T5。"""
import os, re, glob, collections

ROOT = r"[本地路径]"
HDR = re.compile(r"^\|\s*(id|规则|问题|审查要点|类型|条目|序号|争点|案号|案例)")
SEP = re.compile(r"^\|[\s\-:|]+\|$")
EXCL = ("00-索引", "重复清单", "重叠对照")

# 书名前缀 → (汇报条数, 归属)
CLAIM = [
    ("刑事证据审查速查", 354, "T4-1"),
    ("公司股权转让裁判规则", 405, "T4-2"),
    ("婚姻家庭审判思路速查", 212, "T4-3"),
    ("合同审查要点速查", 318, "T4-4"),
    ("民事争点归纳速查", 279, "T4-5"),
    ("庭上制胜速查", 292, "T4-6"),
    ("涉税刑案速查", 308, "T4-7"),
    ("调岗调薪与裁员速查", 250, "T4-8"),
    ("交通事故争点速查", 154, "T4-9"),
    ("辩护人认为速查", 265, "T4-10"),
    ("全案无罪速查", 156, "T4-11"),
    ("公司法速查", 248, "T4-12"),
    ("法律文书写作速查", 324, "T5"),
    ("民事审判指导速查", 546, "T3"),
]


def rows(path):
    out = []
    for line in open(path, encoding="utf-8", errors="ignore"):
        s = line.rstrip("\n")
        if not s.startswith("|") or SEP.match(s) or HDR.match(s):
            continue
        cells = [c.strip() for c in s.strip().strip("|").split("|")]
        if len(cells) >= 2:
            out.append(cells)
    return out


def main():
    files = []
    # 技能既可能在 skills/<name>，也可能在 skills/legal/<name>
    cands = [os.path.dirname(d) for d in glob.glob(os.path.join(ROOT, "*", "references"))]
    cands += [os.path.dirname(d) for d in glob.glob(os.path.join(ROOT, "*", "*", "references"))]
    for sk in sorted(set(cands)):
        if ".archive" in sk:
            continue
        for f in sorted(glob.glob(os.path.join(sk, "references", "*.md"))):
            b = os.path.basename(f)
            if any(x in b for x in EXCL):
                continue
            files.append((os.path.basename(sk), b, f))
    print("%-8s %-26s %6s %6s %6s  %s" % ("归属", "书", "汇报", "实际", "差异", "文件数/页码覆盖"))
    tot_c = tot_a = 0
    for pref, claim, tag in CLAIM:
        hit = [(s, b, f) for s, b, f in files if b.startswith(pref)]
        if not hit:
            print("%-8s %-26s %6d %6s %6s  !! 未找到" % (tag, pref, claim, "-", "-"))
            continue
        n = sum(len(rows(f)) for _, _, f in hit)
        # 页码覆盖：任一行含 p数字 的比例
        withp = sum(1 for _, _, f in hit for r in rows(f) if any(re.search(r"p\.?\d{1,4}|第\s*\d+\s*页", c) for c in r))
        tot_c += claim
        tot_a += n
        print("%-8s %-26s %6d %6d %+6d  %d 个文件 / %d%%" % (
            tag, pref, claim, n, n - claim, len(hit), round(100 * withp / n) if n else 0))
    print("%-8s %-26s %6d %6d %+6d" % ("合计", "", tot_c, tot_a, tot_a - tot_c))


if __name__ == "__main__":
    main()
