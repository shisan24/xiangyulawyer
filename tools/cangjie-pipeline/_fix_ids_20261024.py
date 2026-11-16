# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""P1：给同一技能内共存的 5 本书的条目 id 加书前缀，消除跨书撞号。默认 dry-run，--apply 落盘。
新格式：<书码>-<块号>-<类型><序号>，如 ts-2-fw035 / ss-1-pr043。
同时把 3-pr-010 这类双连字符归一为 3-pr010。
"""
import os, re, sys, glob, collections, json

ROOT = r"[本地路径]"
CODES = {"庭上制胜速查": "ts", "民事争点归纳速查": "mz", "涉税刑案速查": "ss",
         "辩护人认为速查": "bh", "全案无罪速查": "qw"}
APPLY = "--apply" in sys.argv
refs = glob.glob(os.path.join(ROOT, "*", "references")) + glob.glob(os.path.join(ROOT, "*", "*", "references"))
PAT = re.compile(r"^\|\s*(\d+)-([a-z]{2})-?(\d+)\s*\|")


def main():
    changed, files = 0, 0
    for base in refs:
        for book, code in CODES.items():
            for f in sorted(glob.glob(os.path.join(base, book + "*.md"))):
                lines = open(f, encoding="utf-8").read().splitlines()
                n = 0
                for i, ln in enumerate(lines):
                    m = PAT.match(ln)
                    if not m:
                        continue
                    old = "%s-%s%s" % (m.group(1), m.group(2), m.group(3)) if "-%s-" % m.group(2) in ln[:16] else ln.split("|")[1].strip()
                    newid = "%s-%s-%s%s" % (code, m.group(1), m.group(2), m.group(3))
                    lines[i] = "| " + newid + " |" + ln.split("|", 2)[2]
                    n += 1
                if n:
                    files += 1
                    changed += n
                    if APPLY:
                        open(f, "w", encoding="utf-8").write("\n".join(lines) + "\n")
                    print("  %-46s %3d 条 → %s-…" % (os.path.basename(f)[:46], n, code))
    print("合计 %d 个文件、%d 条 id（%s）" % (files, changed, "已写入" if APPLY else "dry-run"))

    # 撞号复核
    ids = collections.defaultdict(set)
    for base in refs:
        for f in glob.glob(os.path.join(base, "*.md")):
            b = os.path.basename(f)
            if not b.startswith(tuple(CODES)):
                continue
            skill = os.path.basename(os.path.dirname(os.path.dirname(f)))
            for ln in open(f, encoding="utf-8", errors="ignore"):
                m = re.match(r"^\|\s*([a-z]{2}-\d+-[a-z]{2}\d+)\s*\|", ln)
                if m:
                    ids[(skill, m.group(1))].add(b)
    coll = {k: v for k, v in ids.items() if len(v) > 1}
    print("加前缀后同技能内 id 撞号：%d 个" % len(coll))
    for k, v in list(coll.items())[:5]:
        print("  ", k, v)


if __name__ == "__main__":
    main()
