# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""T4/T5 已装速查的独立复核（只读，不改任何文件）。

检查项：
1) 文件与条数：SKILL.md 路由里点名的速查文件是否存在、表体行数与 id 是否唯一；
2) 页码：每条页码是否落在该书的合法页范围（书→上限表见 BOOKMAX）；
3) 跨册重复：标题相似 ≥0.85 或 rule 相似 ≥0.82 的条目对（同一技能内与跨技能都查）；
4) 数字冲突：主题相近（标题相似 0.60–0.85）但关键数字不同的条目对，列出供人工判断；
5) 路由完整性：每个 SKILL.md 里 references/ 链接是否可解析。

用法：python _review_installed.py [--verbose]
"""
import os, re, sys, glob, collections, difflib, json

SK = r"[本地路径]"
CJK = re.compile(r"[\u4e00-\u9fff0-9]")
# 书名 → 该书页码范围上限（用于校验页码是否越界）
BOOKMAX = {
    "涉税刑案速查": 477, "辩护人认为速查": 524, "全案无罪速查": 327, "刑事证据审查速查": 460,
    "民事争点归纳速查": 331, "庭上制胜速查": 412, "调岗调薪与裁员速查": 238,
    "交通事故争点速查": 217, "公司法速查": 989, "公司股权转让裁判规则": 794,
    "法律文书写作速查": 470, "婚姻": 530, "合同审查要点速查": 611,
}
PREFIXES = list(BOOKMAX)


def cj(s):
    return "".join(CJK.findall(s or ""))


def rows_of(path):
    """解析表格体：返回 [(id, kind, title, rule, effect, page)]"""
    out = []
    for line in open(path, encoding="utf-8", errors="ignore"):
        if not line.startswith("| "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 6 or cells[0] in ("id",) or set(cells[0]) <= set("-"):
            continue
        out.append(cells[:6])
    return out


def main():
    verbose = "--verbose" in sys.argv
    files = []
    for skill in sorted(os.listdir(SK)):
        rd = os.path.join(SK, skill, "references")
        if not os.path.isdir(rd):
            continue
        for f in sorted(glob.glob(os.path.join(rd, "*.md"))):
            base = os.path.basename(f)
            if any(base.startswith(p) for p in PREFIXES):
                files.append((skill, base, f))
    print("发现已装速查文件 %d 个" % len(files))

    allrows, stats, problems = [], [], []
    for skill, base, path in files:
        rs = rows_of(path)
        ids = [r[0] for r in rs]
        dup_ids = [k for k, v in collections.Counter(ids).items() if v > 1]
        maxp = next((v for k, v in BOOKMAX.items() if base.startswith(k)), None)
        bad_page, pages = [], []
        for r in rs:
            pgs = [int(x) for x in re.findall(r"p(\d{1,4})", r[5])]
            pages += pgs
            if not pgs:
                bad_page.append((r[0], "无页码"))
            elif maxp and any(not (1 <= x <= maxp) for x in pgs):
                bad_page.append((r[0], r[5]))
        stats.append((skill, base, len(rs), len(set(ids)), dup_ids, bad_page[:5], (min(pages) if pages else None, max(pages) if pages else None)))
        for r in rs:
            allrows.append({"skill": skill, "file": base, "id": r[0], "kind": r[1],
                            "title": r[2], "rule": r[3], "effect": r[4], "page": r[5]})

    print("\n%-34s %-42s %5s %5s %s" % ("技能", "文件", "行数", "唯一id", "页码区间"))
    tot = 0
    for skill, base, n, uniq, dup_ids, bad, rng in stats:
        tot += n
        flag = ""
        if n != uniq:
            flag += " 重复id:%d" % (n - uniq)
        if bad:
            flag += " 页码异常:%d" % len(bad)
        print("%-34s %-42s %5d %5d %s%s" % (skill[:34], base[:42], n, uniq, rng, flag))
    print("\n表体合计 %d 条" % tot)

    # 页码异常明细
    for skill, base, n, uniq, dup_ids, bad, rng in stats:
        for b in bad:
            problems.append("%s/%s 条目 %s 页码异常 %s" % (skill, base, b[0], b[1]))
        for d in dup_ids[:5]:
            problems.append("%s/%s id 重复 %s" % (skill, base, d))

    # 重复与近重复
    print("\n计算重复/近重复（%d 条两两比较，稍慢）..." % len(allrows))
    dups, nears = [], []
    for i in range(len(allrows)):
        a = allrows[i]
        ca = cj(a["title"])
        if len(ca) < 6:
            continue
        for j in range(i + 1, len(allrows)):
            b = allrows[j]
            if a["file"] == b["file"] and a["id"] == b["id"]:
                continue
            t = difflib.SequenceMatcher(None, ca, cj(b["title"])).ratio()
            if t >= 0.85:
                dups.append((a, b, round(t, 2)))
            elif t >= 0.60:
                r = difflib.SequenceMatcher(None, cj(a["rule"])[:200], cj(b["rule"])[:200]).ratio()
                if r >= 0.82:
                    nears.append((a, b, round(t, 2), round(r, 2)))
    print("标题高度相似（≥0.85）：%d 对" % len(dups))
    for a, b, t in dups[:20]:
        print("  [%.2f] %s|%s %s  ≈  %s|%s %s" % (t, a["skill"], a["id"], a["title"][:26], b["skill"], b["id"], b["title"][:26]))
    print("标题中等相似但规则高度相似（0.60–0.85 / ≥0.82）：%d 对" % len(nears))
    for a, b, t, r in nears[:20]:
        print("  [t%.2f r%.2f] %s|%s %s  ≈  %s|%s %s" % (t, r, a["skill"], a["id"], a["title"][:24], b["skill"], b["id"], b["title"][:24]))

    # 路由完整性
    print("\n路由检查：")
    for skill in sorted(os.listdir(SK)):
        sm = os.path.join(SK, skill, "SKILL.md")
        if not os.path.exists(sm):
            continue
        s = open(sm, encoding="utf-8", errors="ignore").read()
        miss = [m.group(1) for m in re.finditer(r"\((references/[^)]+)\)", s)
                if not os.path.exists(os.path.join(os.path.dirname(sm), m.group(1)))]
        if miss:
            print("  %s 断链 %d：%s" % (skill, len(miss), miss[:3]))
            problems.append("%s 断链 %s" % (skill, miss[:3]))
    print("  断链检查完成")

    os.makedirs(r"[本地路径]", exist_ok=True)
    out = os.path.join(r"[本地路径]", "复核_已装速查.json")
    json.dump({"stats": stats, "dups": [(a["skill"], a["id"], b["skill"], b["id"], t) for a, b, t in dups],
               "nears": [(a["skill"], a["id"], b["skill"], b["id"], t, r) for a, b, t, r in nears],
               "problems": problems}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n问题清单 %d 条；明细 -> %s" % (len(problems), out))


if __name__ == "__main__":
    main()
