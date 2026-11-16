# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""复核第六轮：页码归因核查（规则正文在标注页覆盖率 vs 相邻页），只读。"""
import os, re, glob, json

ROOT = r"[本地路径]"
RAW = r"[本地路径]"
CJK = re.compile(r"[\u4e00-\u9fff0-9]")
# 书名前缀 → raw slug
MAP = [("刑事证据审查速查", "xs-zhengju"), ("公司股权转让裁判规则", "gs-gudong-zhuanrang"),
       ("婚姻家庭审判思路速查", "hy-jiating"), ("合同审查要点速查", "ht-shencha"),
       ("民事争点归纳速查", "ms-zhengdian"), ("庭上制胜速查", "ts-zhengsheng"),
       ("涉税刑案速查", "ss-xingshi"), ("调岗调薪与裁员速查", "dg-tiaogang"),
       ("交通事故争点速查", "jt-shigu"), ("辩护人认为速查", "bj-renwei5"),
       ("全案无罪速查", "ga-quanwu-zuizui"), ("公司法速查", "gs-faxue")]


def pages(slug):
    d = {}
    for f in sorted(glob.glob(os.path.join(RAW, slug, "part_*.txt"))):
        t = open(f, encoding="utf-8", errors="ignore").read()
        for m in re.finditer(r"=== p(\d+) ===(.*?)(?==== p\d+ ===|\Z)", t, re.S):
            d[int(m.group(1))] = re.sub(r"\s+", "", m.group(2))
    return d


def cover(a, b):
    ca = "".join(CJK.findall(a))
    if not ca:
        return 0.0
    return sum(1 for x in ca if x in b) / len(ca)


def rows(path):
    out = []
    for line in open(path, encoding="utf-8", errors="ignore"):
        if not line.startswith("|"):
            continue
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) == 6 and re.match(r"^(?:[a-z]{2}-)?\d+-[a-z]{2}-?\d+$|^[a-z]{1,2}\d{3}$", c[0]):
            out.append(c)
    return out


def main():
    cache, flags, total = {}, [], 0
    for pref, slug in MAP:
        for base in glob.glob(os.path.join(ROOT, "*", "references")) + glob.glob(os.path.join(ROOT, "*", "*", "references")):
            for f in sorted(glob.glob(os.path.join(base, pref + "*.md"))):
                rs = rows(f)
                if not rs:
                    continue
                if slug not in cache:
                    cache[slug] = pages(slug)
                P = cache[slug]
                for c in rs:
                    m = re.search(r"p(\d{1,4})", c[5])
                    if not m:
                        continue
                    n = int(m.group(1))
                    if len(re.findall(r"p\d{1,4}", c[5])) > 1:
                        continue   # 已标为跨页/多处，不再按单页判
                    total += 1
                    cur = cover(c[3], P.get(n, ""))
                    best, bp = cur, n
                    for k in (n - 1, n + 1):
                        v = cover(c[3], P.get(k, ""))
                        if v > best:
                            best, bp = v, k
                    if bp != n and best >= 0.80 and best - cur >= 0.20:
                        flags.append((pref, os.path.basename(f)[:34], c[0], "p%d→p%d" % (n, bp), round(cur, 2), round(best, 2)))
    print("核查带页码条目 %d 条；页码疑似错位 %d 条" % (total, len(flags)))
    for x in flags[:40]:
        print("  %s｜%s｜%s｜%s｜本页%.2f 邻页%.2f" % x)
    json.dump(flags, open(r"[本地路径]", "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
