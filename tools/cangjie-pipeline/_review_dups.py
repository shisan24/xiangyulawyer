# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""复核第五轮：同技能内 id 撞号 + 同书跨册真重复（按 rule 文本相似度）。"""
import os, re, glob, collections, difflib

ROOT = r"[本地路径]"
EXCL = ("00-索引", "重复清单", "重叠对照")
BOOKS = ["刑事证据审查速查", "公司股权转让裁判规则", "婚姻家庭审判思路速查", "合同审查要点速查",
         "民事争点归纳速查", "庭上制胜速查", "涉税刑案速查", "调岗调薪与裁员速查",
         "交通事故争点速查", "辩护人认为速查", "全案无罪速查", "公司法速查",
         "法律文书写作速查", "民事审判指导速查"]
HDR = re.compile(r"^\|\s*(id|规则|问题|审查要点|类型|条目|序号|争点|案号|案例)")
SEP = re.compile(r"^\|[\s\-:|]+\|$")


def rows(path):
    out = []
    for line in open(path, encoding="utf-8", errors="ignore"):
        s = line.rstrip("\n")
        if not s.startswith("|") or SEP.match(s) or HDR.match(s):
            continue
        c = [x.strip() for x in s.strip().strip("|").split("|")]
        if len(c) >= 2:
            out.append(c)
    return out


def cj(s):
    return "".join(re.findall(r"[\u4e00-\u9fff0-9]", s or ""))


def main():
    skills = {}
    cands = [os.path.dirname(d) for d in glob.glob(os.path.join(ROOT, "*", "references"))]
    cands += [os.path.dirname(d) for d in glob.glob(os.path.join(ROOT, "*", "*", "references"))]
    for sk in sorted(set(cands)):
        if ".archive" in sk:
            continue
        for f in sorted(glob.glob(os.path.join(sk, "references", "*.md"))):
            b = os.path.basename(f)
            if not b.startswith(tuple(BOOKS)) or any(x in b for x in EXCL):
                continue
            skills.setdefault(os.path.basename(sk), []).append((b, f))

    print("== 同技能内 id 撞号 ==")
    total_coll = 0
    for sk, fs in skills.items():
        ids = collections.defaultdict(set)
        for b, f in fs:
            for c in rows(f):
                i = c[0]
                if re.match(r"^(?:[a-z]{2}-)?[0-9]+-[a-z]{2}-?\d+$|^[a-z]{1,2}\d{3}$", i):
                    ids[i].add(b)
        coll = {k: v for k, v in ids.items() if len(v) > 1}
        if coll:
            total_coll += len(coll)
            print("  %s：%d 个 id 撞号，例 %s" % (sk, len(coll), list(coll.items())[:2]))
    if not total_coll:
        print("  无")

    print("\n== 同一本书跨册近重复（rule 相似 ≥0.75，标题不设门槛）==")
    for sk, fs in skills.items():
        bybook = collections.defaultdict(list)
        for b, f in fs:
            book = next(p for p in BOOKS if b.startswith(p))
            for c in rows(f):
                rule = c[3] if len(c) >= 6 else c[1]
                title = c[2] if len(c) >= 6 else c[0][:30]
                bybook[book].append((b, c[0], title, rule))
        for book, items in bybook.items():
            hits = []
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    if items[i][0] == items[j][0] and items[i][1] == items[j][1]:
                        continue
                    r = difflib.SequenceMatcher(None, cj(items[i][3])[:220], cj(items[j][3])[:220]).ratio()
                    if r >= 0.75:
                        hits.append((round(r, 2), items[i], items[j]))
            if hits:
                print("  %s / %s：%d 对" % (sk, book, len(hits)))
                for r, a, b2 in hits[:6]:
                    print("    [%.2f] %s %s《%s》 ≈ %s %s《%s》" % (r, a[0][:16], a[1], a[2][:18], b2[0][:16], b2[1], b2[2][:18]))


if __name__ == "__main__":
    main()
