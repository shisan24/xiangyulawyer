# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""复核第二轮：容忍两种表格格式（3 列旧格式 / 6 列新格式），统计真实条数与可追溯性。

输出：
- 每文件条数、是否带 id、是否带页码列、页码缺失比例
- 各技能合计
"""
import os, re, glob, json, collections

SK = r"[本地路径]"
PREFIXES = ["涉税刑案速查", "辩护人认为速查", "全案无罪速查", "刑事证据审查速查",
            "民事争点归纳速查", "庭上制胜速查", "调岗调薪与裁员速查", "交通事故争点速查",
            "公司法速查", "公司股权转让裁判规则", "法律文书写作速查", "婚姻家庭审判思路速查",
            "合同审查要点速查", "民事审判指导速查"]
HDR = re.compile(r"^\|\s*(id|规则|问题|审查要点|类型|条目|序号|争点)")
SEP = re.compile(r"^\|[\s\-:|]+\|$")


def rows(path):
    out = []
    for line in open(path, encoding="utf-8", errors="ignore"):
        s = line.rstrip("\n")
        if not s.startswith("|") or SEP.match(s) or HDR.match(s):
            continue
        cells = [c.strip() for c in s.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        out.append(cells)
    return out


def main():
    per, total = collections.OrderedDict(), 0
    for skill in sorted(os.listdir(SK)):
        rd = os.path.join(SK, skill, "references")
        if not os.path.isdir(rd):
            continue
        for f in sorted(glob.glob(os.path.join(rd, "*.md"))):
            base = os.path.basename(f)
            if not any(base.startswith(p) for p in PREFIXES):
                continue
            rs = rows(f)
            if any(k in base for k in ("索引", "重复清单", "重叠对照")):
                continue
            n = len(rs)
            if n == 0:
                continue
            ncol = collections.Counter(len(r) for r in rs)
            has_id = bool(re.match(r"^\d+-[a-z]{2}\d+$", rs[0][0])) or bool(re.match(r"^[a-z]{1,2}\d{3}$", rs[0][0]))
            pgs = 0
            for r in rs:
                if any(re.search(r"p\.?\d{1,4}|第\s*\d+\s*页", c) for c in r):
                    pgs += 1
            per.setdefault(skill, []).append((base, n, dict(ncol), has_id, pgs))
            total += n
    print("%-34s %-46s %5s %s" % ("技能", "文件", "条数", "列数/带id/带页码"))
    for skill, items in per.items():
        sub = 0
        for base, n, ncol, has_id, pgs in items:
            sub += n
            print("%-34s %-46s %5d %s/%s/%d" % (skill[:34], base[:46], n, ncol, "id" if has_id else "无id", pgs))
        print("%-34s %-46s %5d" % ("", "—— 小计", sub))
        print()
    print("全部表体合计 %d 条" % total)
    json.dump({k: v for k, v in per.items()}, open(r"[本地路径]", "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
