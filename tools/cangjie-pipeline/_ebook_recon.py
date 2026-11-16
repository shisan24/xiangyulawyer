# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""T4 侦察：12 本新增电子书的文字层与目录清点（逐页统计，不抽样）。

输出：[本地路径]
用法：hermes venv python _ebook_recon.py
"""
import os, json, glob

import fitz

SRC = r"[本地路径]"
OUT = r"[本地路径]"


def pdf_of(d):
    fs = glob.glob(os.path.join(d, "*.pdf"))
    return fs[0] if fs else None


def recon(path):
    doc = fitz.open(path)
    n = doc.page_count
    text_pages = 0
    chars = 0
    empty_pages = []
    for i in range(n):
        t = doc[i].get_text("text")
        c = len(t.strip())
        chars += c
        if c >= 50:
            text_pages += 1
        elif len(empty_pages) < 40:
            empty_pages.append(i + 1)
    toc = doc.get_toc(simple=True) or []
    doc.close()
    return {"pages": n, "text_pages": text_pages, "text_ratio": round(text_pages / n, 3) if n else 0,
            "chars": chars, "toc_entries": len(toc),
            "toc_sample": [f"{lvl}:{title}（p{page}）" for lvl, title, page in toc[:25]],
            "empty_pages_head": empty_pages[:20]}


def main():
    rows = []
    for d in sorted(os.listdir(SRC)):
        full = os.path.join(SRC, d)
        p = pdf_of(full) if os.path.isdir(full) else (full if d.lower().endswith(".pdf") else None)
        if not p:
            rows.append({"name": d, "error": "未找到 PDF"})
            continue
        r = recon(p)
        r["name"] = d
        r["pdf"] = p
        r["size_mb"] = round(os.path.getsize(p) / 2 ** 20, 1)
        rows.append(r)
        print("%-46s 页%5d 文字层%5d(%s) 目录%4d 条 %.1fMB"
              % (d[:44], r["pages"], r["text_pages"], r["text_ratio"], r["toc_entries"], r["size_mb"]))
    json.dump(rows, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n明细 ->", OUT)


if __name__ == "__main__":
    main()
