# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""修复 P2（合并同规则重复）+ P3（页码归因偏移）。默认 dry-run，加 --apply 落盘。"""
import os, re, sys, glob, json

ROOT = r"[本地路径]"
RAW = r"[本地路径]"
CJK = re.compile(r"[\u4e00-\u9fff0-9]")
MAP = [("刑事证据审查速查", "xs-zhengju"), ("民事争点归纳速查", "ms-zhengdian"),
       ("庭上制胜速查", "ts-zhengsheng"), ("涉税刑案速查", "ss-xingshi"),
       ("调岗调薪与裁员速查", "dg-tiaogang"), ("交通事故争点速查", "jt-shigu"),
       ("全案无罪速查", "ga-quanwu-zuizui"), ("公司法速查", "gs-faxue")]
APPLY = "--apply" in sys.argv
refs = glob.glob(os.path.join(ROOT, "*", "references")) + glob.glob(os.path.join(ROOT, "*", "*", "references"))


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


def ff(pref, mid):
    for base in refs:
        for f in glob.glob(os.path.join(base, pref + "*" + mid + "*.md")):
            return f
    raise SystemExit("未找到 %s*%s" % (pref, mid))


def drop_rows(path, keys):
    lines = open(path, encoding="utf-8").read().splitlines()
    keep, n = [], 0
    for ln in lines:
        if ln.startswith("|") and any(ln.startswith("| " + k + " |") or ln.startswith("| " + k + " ") for k in keys):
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


def p2():
    log = []
    f = ff("刑事证据审查速查", "_全案综合")
    log.append(("删「证人拒不出庭…」（同规则，并入 p405 条）", drop_rows(f, ["证人拒不出庭且真实性无法确认时证言不得定案"])))
    log.append(("删「证人翻证的采信规则」（同规则，并入 p405 条）", drop_rows(f, ["证人翻证的采信规则"])))
    log.append(("改「证人当庭证言…」出处补 p201、p76", edit_row(f, "证人当庭证言与庭前证言的取舍",
        "p405 · 条 id 376-460/P004", "p405（另见 p201、p76）· 条 id 376-460/P004、126-250/P016、001-125/P019")))
    log.append(("删「翻供与庭前供述的采信规则」（同规则，并入 p222 条）", drop_rows(f, ["翻供与庭前供述的采信规则"])))
    log.append(("改「被告人翻供的采信规则」出处补 p80", edit_row(f, "被告人翻供的采信规则",
        "p222 · 条 id 126-250/P019", "p222（另见 p80）· 条 id 126-250/P019、001-125/P025")))
    f = ff("刑事证据审查速查", "_排除规则")
    log.append(("删「应当排除的三类非法取证方法与供述」（同规则）", drop_rows(f, ["应当排除的三类非法取证方法与供述"])))
    log.append(("改「非法言词证据…」出处补 p232", edit_row(f, "非法言词证据强制排除的三类情形",
        "p41 · 条 id 001-125/P009", "p41（另见 p232）· 条 id 001-125/P009、126-250/P021")))
    log.append(("删「鉴定意见的排除情形」（同规则，并入 p257 条）", drop_rows(f, ["鉴定意见的排除情形"])))
    log.append(("改「鉴定意见九种情形…」补拒不出庭", edit_row(f, "鉴定意见九种情形不得作为定案根据",
        "具备其一即不得作为定案根据。", "具备其一即不得作为定案根据；经通知鉴定人拒不出庭的，鉴定意见亦不得作为定案根据。")))
    log.append(("改「鉴定意见九种情形…」出处补 p445", edit_row(f, "鉴定意见九种情形不得作为定案根据",
        "p257 · 条 id 251-375/p001", "p257（另见 p445）· 条 id 251-375/p001、376-460/P013")))
    f = ff("庭上制胜速查", "_03")
    log.append(("删 庭上制胜 2-fw035（与 3-fw001 同页同规则）", drop_rows(f, ["2-fw035"])))
    f = ff("涉税刑案速查", "_03")
    log.append(("改 涉税 1-pr043 补购货环节", edit_row(f, "1-pr043",
        "一般也不将事后的销售获利作为违法所得。", "以自有资金购货再走私的，购货环节不产生违法所得；一般也不将事后的销售获利作为违法所得。")))
    log.append(("改 涉税 1-pr043 出处补 p128", edit_row(f, "1-pr043", "| p122 |", "| p122、p128 |")))
    log.append(("删 涉税 2-pr001（同规则，已并入 1-pr043）", drop_rows(f, ["2-pr001"])))
    f7 = ff("涉税刑案速查", "_07")
    log.append(("改 涉税 4-pr027 补出罪本意", edit_row(f7, "4-pr027",
        "不宜直接认定为虚开发票罪。", "不宜直接认定为虚开发票罪，否则与出罪条款的本意相悖。")))
    log.append(("改 涉税 4-pr027 出处补 p282", edit_row(f7, "4-pr027", "| p425 |", "| p425、p282 |")))
    log.append(("删 涉税 3-cx003（同规则，已并入 4-pr027）", drop_rows(ff("涉税刑案速查", "_06"), ["3-cx003"])))
    print("== P2 ==")
    for k, v in log:
        print("  %-46s %s" % (k, ("%d 处" % v) if v else "未命中！"))
    return log


def p3():
    print("\n== P3 页码 ==")
    cache, plan = {}, []
    for pref, slug in MAP:
        for base in refs:
            for f in sorted(glob.glob(os.path.join(base, pref + "*.md"))):
                if slug not in cache:
                    cache[slug] = pages(slug)
                P = cache[slug]
                for ln in open(f, encoding="utf-8").read().splitlines():
                    if not ln.startswith("|"):
                        continue
                    c = [x.strip() for x in ln.strip().strip("|").split("|")]
                    if len(c) != 6 or not re.match(r"^\d+-[a-z]{2}-?\d+$", c[0]):
                        continue
                    m = re.search(r"^p(\d{1,4})$", c[5])
                    if not m:
                        continue
                    n = int(m.group(1))
                    sc = {k: cov(c[3], P.get(k, "")) for k in (n - 1, n, n + 1) if k in P}
                    if n not in sc:
                        continue
                    best = max(sc, key=sc.get)
                    if best == n:
                        continue
                    strict = slug == "ga-quanwu-zuizui"
                    if not (sc[best] >= (0.85 if strict else 0.80) and sc[best] - sc[n] >= (0.30 if strict else 0.20)
                            and sc[n] <= (0.55 if strict else 0.80)):
                        continue
                    hi = [k for k in sc if sc[k] >= 0.55]
                    newp = "p%d–p%d" % (min(hi), max(hi)) if len(hi) >= 2 else "p%d" % best
                    plan.append({"file": f, "id": c[0], "old": c[5], "new": newp,
                                 "cur": round(sc[n], 2), "best": round(sc[best], 2)})
    print("  待改 %d 条" % len(plan))
    for x in plan:
        print("   %-28s %-10s %-6s → %-9s 本页%.2f 目标%.2f" % (os.path.basename(x["file"])[:28], x["id"], x["old"], x["new"], x["cur"], x["best"]))
    if APPLY:
        done = 0
        for x in plan:
            lines = open(x["file"], encoding="utf-8").read().splitlines()
            for i, ln in enumerate(lines):
                if ln.startswith("| " + x["id"] + " ") and ("| " + x["old"] + " |") in ln:
                    lines[i] = ln.replace("| " + x["old"] + " |", "| " + x["new"] + " |", 1)
                    done += 1
                    break
            open(x["file"], "w", encoding="utf-8").write("\n".join(lines) + "\n")
        print("  已改 %d 条" % done)
    json.dump(plan, open(r"[本地路径]", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return plan


if __name__ == "__main__":
    p2()
    p3()
