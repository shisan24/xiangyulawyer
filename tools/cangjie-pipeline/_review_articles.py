# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""复核第四轮：法条条号一致性与数字冲突扫描（只读）。"""
import os, re, glob, json, collections, difflib

ROOT = r"[本地路径]"
EXCL = ("00-索引", "重复清单", "重叠对照")
PREF = ["刑事证据审查速查", "公司股权转让裁判规则", "婚姻家庭审判思路速查", "合同审查要点速查",
        "民事争点归纳速查", "庭上制胜速查", "涉税刑案速查", "调岗调薪与裁员速查",
        "交通事故争点速查", "辩护人认为速查", "全案无罪速查", "公司法速查",
        "法律文书写作速查", "民事审判指导速查"]
LAWS = r"(公司法|民法典|民事诉讼法|劳动合同法|劳动争议调解仲裁法|劳动法|刑法|刑事诉讼法|税收征收管理法|票据法|保险法|道路交通安全法|土地管理法|城市房地产管理法|企业破产法|个人信息保护法|行政处罚法|行政诉讼法|招标投标法|建筑法)"
ART = re.compile(LAWS + r"\s*第\s*([一二三四五六七八九十百零〇\d]{1,6})\s*条")
HDR = re.compile(r"^\|\s*(id|规则|问题|审查要点|类型|条目|序号|争点|案号|案例)")
SEP = re.compile(r"^\|[\s\-:|]+\|$")
NUM = re.compile(r"(\d+(?:\.\d+)?)\s*(个月|月|年|日|天|周|%|％|倍|人|万元|元)")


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


def load():
    items = []
    cands = [os.path.dirname(d) for d in glob.glob(os.path.join(ROOT, "*", "references"))]
    cands += [os.path.dirname(d) for d in glob.glob(os.path.join(ROOT, "*", "*", "references"))]
    for sk in sorted(set(cands)):
        if ".archive" in sk:
            continue
        for f in sorted(glob.glob(os.path.join(sk, "references", "*.md"))):
            b = os.path.basename(f)
            if not b.startswith(tuple(PREF)) or any(x in b for x in EXCL):
                continue
            book = next((p for p in PREF if b.startswith(p)), b)
            for i, c in enumerate(rows(f)):
                txt = " ".join(c)
                items.append({"book": book, "file": b, "row": i, "id": c[0][:14],
                              "title": c[2] if len(c) >= 6 else c[0][:40],
                              "text": txt})
    return items


def main():
    items = load()
    print("载入条目 %d 条（%d 个文件）" % (len(items), len({i["file"] for i in items})))
    # 1) 同一条号跨书命题不同
    arts = collections.defaultdict(list)
    for it in items:
        for m in ART.finditer(it["text"]):
            arts[(m.group(1), m.group(2))].append(it)
    shared = {k: v for k, v in arts.items() if len({x["book"] for x in v}) >= 2}
    print("\n同一条号出现在 ≥2 本书：%d 条号" % len(shared))
    low = []
    for k, v in shared.items():
        books = {x["book"] for x in v}
        # 取每本书的第一条标题，两两比相似度
        reps = [next(x for x in v if x["book"] == b) for b in books]
        sims = [difflib.SequenceMatcher(None, a["title"], b["title"]).ratio()
                for i, a in enumerate(reps) for b in reps[i + 1:]]
        if sims and min(sims) < 0.35:
            low.append((k, sorted(books), round(min(sims), 2),
                        [(x["book"], x["title"][:22]) for x in reps]))
    print("其中跨书命题差异较大（标题相似 <0.35）：%d 组" % len(low))
    for k, books, s, reps in low[:14]:
        print("  %s第%s条 [%.2f] %s" % (k[0], k[1], s, " ／ ".join("%s:%s" % (b[:12], t) for b, t in reps)))
    # 2) 数字冲突
    print("\n数字冲突扫描（标题相似 0.55–0.88 且数字集不同）：")
    bybook = collections.defaultdict(list)
    for it in items:
        bybook[it["book"]].append(it)
    flat = [it for it in items]
    hits = 0
    for i in range(len(flat)):
        a = flat[i]
        for j in range(i + 1, len(flat)):
            b = flat[j]
            if a["book"] == b["book"] and a["row"] == b["row"]:
                continue
            ta, tb = a["title"], b["title"]
            if len(ta) < 8 or len(tb) < 8:
                continue
            s = difflib.SequenceMatcher(None, ta, tb).ratio()
            if not (0.55 <= s <= 0.88):
                continue
            na = set(NUM.findall(a["text"]))
            nb = set(NUM.findall(b["text"]))
            if na and nb and na != nb and (na - nb) and (nb - na):
                hits += 1
                if hits <= 12:
                    print("  [%.2f] %s｜%s %s %s  ≠  %s｜%s %s %s" % (
                        s, a["book"][:10], a["id"], ta[:20], sorted(na)[:3],
                        b["book"][:10], b["id"], tb[:20], sorted(nb)[:3]))
    print("  数字冲突候选合计 %d 对（仅提示，需人工判是否同一命题）" % hits)

    json.dump({"shared_articles": len(shared), "low_sim": [list(map(str, x[0])) + [x[1], x[2]] for x in low],
               "num_conflicts": hits},
              open(r"[本地路径]", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
