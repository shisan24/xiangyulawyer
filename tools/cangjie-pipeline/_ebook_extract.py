# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""T4 分块提取：新增电子书 PDF → raw/part_XX.txt（每块 25 页，块首 `=== pN ===`）。

约定同 minshi / xingshi 项目：
- 每本书一个目录 `ebooks-2026/raw/<slug>/`
- part_XX.txt 按页顺序写，页首标记 `=== pN ===`（N 为 PDF 页序，1 起）
- pages_map.txt 记录每块覆盖的页范围与字符数
- 已存在则跳过（增量安全）

用法：python _ebook_extract.py <slug>[,<slug>...] 或者不传参则用 BUILTIN 列表
"""
import os, re, sys

import fitz

SRC = r"[本地路径]"
ROOT = r"[本地路径]"
BLOCK = 25

# slug -> PDF 相对路径
BOOKS = {
    "xs-zhengju": r"刑事证据审查与案例指引202605\刑事证据审查与案例指引202605.pdf",
    "gs-gudong-zhuanrang": r"公司股权转让纠纷审判实务问答202607.pdf\公司股权转让纠纷审判实务问答202607.pdf",
    "hy-jiating": r"婚姻家庭案件审理思路与裁判规则202605\婚姻家庭案件审理思路与裁判规则202605.pdf",
    "ht-shencha": r"合同审查思维体系与实务技能（第3版）张海燕 202606\合同审查思维体系与实务技能（第3版）张海燕 202606.pdf",
    "jt-shigu": r"交通事故责任纠纷争点整理与法律适用202605\交通事故责任纠纷争点整理与法律适用202605.pdf",
    "dg-tiaogang": r"调岗调薪及经济性裁员实操指南202601\调岗调薪及经济性裁员实操指南202601.pdf",
    "ts-zhengsheng": r"庭上制胜：陈述技巧与质证策略2026年版\庭上制胜：陈述技巧与质证策略2026年版.pdf",
    "ms-zhengdian": r"民事审判争点归纳：技术分析与综合运用第三版202606.pdf\民事审判争点归纳：技术分析与综合运用第三版202606.pdf",
    "ss-xingshi": r"涉税刑事案件办理指南202607\涉税刑事案件办理指南202607.pdf",
    "bj-renwei5": r"辩护人认为（第五辑）202605\辩护人认为（第五辑）202605.pdf",
    "gs-faxue": r"公司法学 第三版 朱锦清202606\公司法学 第三版 朱锦清202606.pdf",
}


def extract(slug):
    rel = BOOKS[slug]
    path = os.path.join(SRC, rel)
    outdir = os.path.join(ROOT, "raw", slug)
    if os.path.exists(os.path.join(outdir, "pages_map.txt")):
        print("SKIP %s（已提取）" % slug)
        return
    os.makedirs(outdir, exist_ok=True)
    doc = fitz.open(path)
    total = doc.page_count
    maps = []
    part = 0
    buf = []
    page_start = None
    for i in range(total):
        t = doc[i].get_text("text")
        if page_start is None:
            page_start = i + 1
        buf.append("=== p%d ===\n%s" % (i + 1, t))
        if len(buf) >= BLOCK or i == total - 1:
            txt = "\n".join(buf)
            fn = "part_%02d.txt" % part
            open(os.path.join(outdir, fn), "w", encoding="utf-8").write(txt)
            maps.append((fn, page_start, i + 1, len(txt)))
            part += 1
            buf = []
            page_start = None
    with open(os.path.join(outdir, "pages_map.txt"), "w", encoding="utf-8") as f:
        for fn, a, b, n in maps:
            f.write("%s: p%d-p%d (%d chars)\n" % (fn, a, b, n))
    toc = doc.get_toc(simple=True) or []
    with open(os.path.join(outdir, "toc.txt"), "w", encoding="utf-8") as f:
        for lvl, title, page in toc:
            f.write("%s%s（p%d）\n" % ("  " * (lvl - 1), title, page))
    doc.close()
    print("%-22s 页 %4d → %d 块，目录 %d 条" % (slug, total, len(maps), len(toc)))


def main():
    args = sys.argv[1] if len(sys.argv) > 1 else ""
    slugs = [s.strip() for s in args.split(",") if s.strip()] or list(BOOKS)
    for s in slugs:
        if s not in BOOKS:
            print("未知 slug:", s)
            continue
        extract(s)


if __name__ == "__main__":
    main()
