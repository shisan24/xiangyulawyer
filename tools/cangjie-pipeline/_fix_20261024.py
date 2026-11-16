# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""修复 P2（合并同规则重复）+ P3（页码归因偏移）。默认 dry-run，加 --apply 落盘。

P2 处理清单（均已逐条比对原文/同规则）：
  刑事证据审查速查（3 列，出处内嵌页与候选 id）
    证人证言取舍：p405 / p201 / p76 三条同规则 → 留 p405，出处补 p201、p76，删 p201 与 p76 两条
    被告人翻供：p222、p80 两条 → 留 p222，出处补 p80，删 p80
    非法言词证据三类：p41、p232 → 留 p41，出处补 p232，删 p232
    鉴定意见排除：p257（九种情形）、p445（八种+拒不出庭）→ 留 p257，补拒不出庭一句与 p445，删 p445
  庭上制胜速查 2-fw035（p206，与 3-fw001 同页同规则、信息量更低）→ 删
  涉税刑案速查 1-pr043（p122）与 2-pr001（p128）同规则 → 合并入 1-pr043（补「购货环节不产生违法所得」、出处 p122、p128），删 2-pr001
  涉税刑案速查 3-cx003（p282）与 4-pr027（p425）同规则 → 合并入 4-pr027（补「与出罪条款本意相悖」、出处补 p282），删 3-cx003
P3：按 rule 对标注页与相邻页算覆盖，取最高覆盖页；OCR 书（全案无罪）阈值更严。
"""
import os, re, sys, glob, shutil, json

ROOT = r"[本地路径]"
RAW = r"[本地路径]"
CJK = re.compile(r"[\u4e00-\u9fff0-9]")
MAP = [("刑事证据审查速查", "xs-zhengju"), ("民事争点归纳速查", "ms-zhengdian"),
       ("庭上制胜速查", "ts-zhengsheng"), ("涉税刑案速查", "ss-xingshi"),
       ("调岗调薪与裁员速查", "dg-tiaogang"), ("交通事故争点速查", "jt-shigu"),
       ("全案无罪速查", "ga-quanwu-zuizui"), ("公司法速查", "gs-faxue")]
APPLY = "--apply" in sys.argv


def pages(slug):
    d = {}
    for f in sorted(glob.glob(os.path.join(RAW, slug, "part_*.txt"))):
        t = open(f, encoding="utf-8", errors="ignore").read()
        for m in re.finditer(r"=== p(\d+) ===(.*?)(?==== p\d+ ===|\Z)", t, re.S):
            d[int(m.group(1))] = re.sub(r"\s+", "", m.group(2))
    return d


def cov(a, b):
    ca = "".join(CJK.findall(a))
    return sum(1 for x in ca if x in b) / len(ca) if ca else 0.0


def find_file(pref, suffix=None):
    for base in glob.glob(os.path.join(ROOT, "*", "references")) + glob.glob(os.path.join(ROOT, "*", "*", "references")):
        for f in glob.glob(os.path.join(base, pref + ("*" if not suffix else "*" + suffix + ".md"))):
            return f
    return None


def drop_rows(path, titles):
    """按第一列标题删除表格行，返回删除数"""
    lines = open(path, encoding="utf-8").read().splitlines()
    keep, n = [], 0
    for ln in lines:
        if ln.startswith("|") and any(ln.startswith("| " + t + " |") or ln.startswith("| " + t + "|") for t in titles):
            n += 1
            continue
        keep.append(ln)
    if APPLY and n:
        open(path, "w", encoding="utf-8").write("\n".join(keep) + "\n")
    return n


def edit_row(path, key, old, new):
    lines = open(path, encoding="utf-8").read().splitlines()
    hit = 0
    for i, ln in enumerate(lines):
        if ln.startswith("| " + key + " ") and old in ln:
            lines[i] = ln.replace(old, new, 1)
            hit += 1
    if APPLY and hit:
        open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    return hit


def main():
    print("模式：", "APPLY" if APPLY else "DRY-RUN")
    # ---------- P2 ----------
    p2 = []
    f = find_file("刑事证据审查速查", "_全案综合")
    p2.append(("删 证人拒不出庭…（并入 p405 条）", drop_rows(f, ["证人拒不出庭且真实性无法确认时证言不得定案"])))
    p2.append(("删 证人翻证的采信规则（并入 p405 条）", drop_rows(f, ["证人翻证的采信规则"])))
    p2.append(("改 证人当庭证言…出处补 p201、p76", edit_row(f, "证人当庭证言与庭前证言的取舍", "p405 · 条 id 376-460/P004",
                                                   "p405（另见 p201、p76）· 条 id 376-460/P004、126-250/P016、001-125/P019")))
    p2.append(("删 翻供与庭前供述的采信规则（并入 p222 条）", drop_rows(f, ["翻供与庭前供述的采信规则"])))
    p2.append(("改 被告人翻供…出处补 p80", edit_row(f, "被告人翻供的采信规则", "p222 · 条 id 126-250/P019",
                                              "p222（另见 p80）· 条 id 126-250/P019、001-125/P025")))
    f = find_file("刑事证据审查速查", "_排除规则")
    p2.append(("删 应当排除的三类非法取证方法与供述", drop_rows(f, ["应当排除的三类非法取证方法与供述"])))
    p2.append(("改 非法言词证据…出处补 p232", edit_row(f, "非法言词证据强制排除的三类情形", "p41 · 条 id 001-125/P009",
                                                 "p41（另见 p232）· 条 id 001-125/P009、126-250/P021")))
    p2.append(("删 鉴定意见的排除情形（并入 p257 条）", drop_rows(f, ["鉴定意见的排除情形"])))
    p2.append(("改 鉴定意见九种情形…补拒不出庭并注 p445",
               edit_row(f, "鉴定意见九种情形不得作为定案根据", "具备其一即不得作为定案根据。",
                        "具备其一即不得作为定案根据；经通知鉴定人拒不出庭的，鉴定意见亦不得作为定案根据。")
               * 1))
    p2.append(("改 鉴定意见九种情形…出处补 p445", edit_row(f, "鉴定意见九种情形不得作为定案根据", "p257 · 条 id 251-375/p001",
                                                     "p257（另见 p445）· 条 id 251-375/p001、376-460/P013")))
    f = find_file("庭上制胜速查", "_03")
    p2.append(("删 庭上制胜 2-fw035", drop_rows(f, ["2-fw035"])))
    f = find_file("涉税刑案速查", "_03")
    p2.append(("改 涉税 1-pr043 补购货环节与 p128",
               edit_row(f, "1-pr043", "一般也不将事后的销售获利作为违法所得。",
                        "以自有资金购货再走私的，购货环节不产生违法所得。一般也不将事后的销售获利作为违法所得。")))
    p2.append(("改 涉税 1-pr043 出处补 p128", edit_row(f, "1-pr043", "p122 |", "p122、p128 |")))
    p2.append(("删 涉税 2-pr001", drop_rows(f, ["2-pr001"])))
    f = find_file("涉税刑案速查", "_07")
    p2.append(("改 涉税 4-pr027 补出罪本意与 p282",
               edit_row(f, "4-pr027", "不宜直接认定为虚开发票罪。",
                        "不宜直接认定为虚开发票罪，否则与出罪条款的本意相悖。")))
    p2.append(("删 涉税 3-cx003", drop_rows(find_file("涉税刑案速查", "_06"), ["3-cx003"])))
    print("\n== P2 合并重复 ==")
    for k, v in p2:
        print("  %s：%s %s" % (k, v, "处" if v else "（未命中）"))

    # ---------- P3 ----------
    print("\n== P3 页码归因 ==")
    cache, plan = {}, []
    for pref, slug in MAP:
        for base in glob.glob(os.path.join(ROOT, "*", "references")) + glob.glob(os.path.join(ROOT, "*", "*", "references")):
            for f in sorted(glob.glob(os.path.join(base, pref + "*.md"))):
                if slug not in cache:
                    cache[slug] = pages(slug)
                P = cache[slug]
                txt = open(f, encoding="utf-8").read()
                for ln in txt.splitlines():
                    if not ln.startswith("|"):
                        continue
                    c = [x.strip() for x in ln.strip().strip("|").split("|")]
                    if len(c) != 6 or not re.match(r"^\d+-[a-z]{2}-?\d+$", c[0]):
                        continue
                    m = re.search(r"p(\d{1,4})", c[5])
                    if not m:
                        continue
                    n = int(m.group(1))
                    cur = cov(c[3], P.get(n, ""))
                    scores = {k: cov(c[3], P.get(k, "")) for k in (n - 1, n, n + 1)}
                    best = max(scores, key=scores.get)
                    if best == n:
                        continue
                    strict = slug == "ga-quanwu-zuizui"
                    ok = scores[best] >= (0.85 if strict else 0.80) and scores[best] - cur >= (0.30 if strict else 0.20) \
                        and cur <= (0.55 if strict else 0.80)
                    if not ok:
                        continue
                    span = scores.get(n + 1, 0) >= 0.55 and scores.get(n, 0) >= 0.55
                    newpage = "p%d–p%d" % (n, n + 1) if span else "p%d" % best
                    plan.append((pref, os.path.basename(f), c[0], c[5], newpage, round(cur, 2), round(scores[best], 2)))
    print("  待改 %d 条" % len(plan))
    for x in plan:
        print("   %s｜%s｜%s｜%s → %s（本页%.2f 目标%.2f）" % x)
    if APPLY:
        done = 0
        for pref, base, eid, oldp, newp, _, _ in plan:
            f = os.path.join(os.path.dirname(glob.glob(os.path.join(ROOT, "*", "references", base))[0] if glob.glob(os.path.join(ROOT, "*", "references", base)) else glob.glob(os.path.join(ROOT, "*", "*", "references", base))[0]), base)
            lines = open(f, encoding="utf-8").read().splitlines()
            for i, ln in enumerate(lines):
                if ln.startswith("| " + eid + " ") and ("| " + oldp + " |") in ln:
                    lines[i] = ln.replace("| " + oldp + " |", "| " + newp + " |", 1)
                    done += 1
                    break
            open(f, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        print("  已改 %d 条" % done)
    json.dump(plan, open(r"[本地路径]", "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
