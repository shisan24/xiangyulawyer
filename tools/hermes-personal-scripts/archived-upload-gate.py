#!/usr/bin/env python
# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""归档案件上传 cron 的唤醒闸门（免费，每次 tick 运行）。

扫描 [本地路径]。
- 没有待上传的已归档案件 -> 最后一行输出 {"wakeAgent": false}，调度器跳过 agent，不花 LLM。
- 有 -> 输出清单（注入 agent prompt 作为上下文）。

待上传 = 位于 _已结案归档/<年份>/ 下的案件目录（上传完成并移入隔离区后即消失）。
"""
import json
import os
import sys

ROOT = r"[本地路径]"
MAX_DEPTH = 4  # 法律工作 / 律所 / _已结案归档 / 年份 / 案件


def scan_pending():
    pending = []
    if not os.path.isdir(ROOT):
        return pending
    for lib in sorted(os.listdir(ROOT)):
        lib_dir = os.path.join(ROOT, lib)
        arch = os.path.join(lib_dir, "_已结案归档")
        if not os.path.isdir(arch):
            continue
        for year in sorted(os.listdir(arch)):
            ydir = os.path.join(arch, year)
            if not os.path.isdir(ydir) or year.startswith("_"):
                continue
            for case in sorted(os.listdir(ydir)):
                cdir = os.path.join(ydir, case)
                if not os.path.isdir(cdir) or case.startswith("_"):
                    continue
                n = 0
                total = 0
                for r, _ds, fs in os.walk(cdir):
                    for f in fs:
                        try:
                            total += os.path.getsize(os.path.join(r, f))
                            n += 1
                        except OSError:
                            pass
                pending.append((lib, year, case, cdir, n, total))
    return pending


def main():
    pending = scan_pending()
    if not pending:
        print(json.dumps({"wakeAgent": False}, ensure_ascii=False))
        return 0
    print("待上传夸克的已归档案件（从 _已结案归档 扫描）：")
    for lib, year, case, cdir, n, total in pending:
        print(f"- {lib} | {year} | {case} | {n} 件 | {total} 字节 | {cdir}")
    print("（上传完成并把案件目录移入隔离区后，本清单自动清空）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
