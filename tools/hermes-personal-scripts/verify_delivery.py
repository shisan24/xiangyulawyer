#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""对外发送／提交前的状态校验（动作消费状态，2026-10-30）。

发送动作执行前先跑这一句；未就绪就不要发。默认检查「可以发」的最低条件。

用法：
    python verify_delivery.py <案卷或附件目录> [--stage before-send|after-send]

退出码：
    0  允许（before-send：state 为 qa_passed 或 delivered；after-send：state 为 delivered）
    1  未就绪（列出卡在哪一环）
    2  输入缺失或回执不可读

限制：这是规约层检查，不是工具层强制——真正的拦截要求发送工具自己调用它。
在本机接上之前，只能保证「跑了这一句就不会发错」，不能保证「没跑就发不出去」。
"""
import argparse
import json
import sys
from pathlib import Path

READY_BEFORE = ("qa_passed", "delivered")
READY_AFTER = ("delivered",)


def main(argv=None):
    ap = argparse.ArgumentParser(description="对外发送前校验交付状态")
    ap.add_argument("folder", help="案卷根或附件目录（含 _处理回执.json）")
    ap.add_argument("--stage", default="before-send", choices=["before-send", "after-send"])
    a = ap.parse_args(argv)

    folder = Path(a.folder)
    if not folder.is_dir():
        print("[NOT_READY] 目录不存在：%s" % folder)
        return 2
    p = folder / "_处理回执.json"
    if not p.is_file():
        print("[NOT_READY] 没有 _处理回执.json：没有走过门禁与复核，不能对外发送")
        return 1
    try:
        rec = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as e:
        print("[NOT_READY] 回执不可读：%s" % e)
        return 2

    state = rec.get("state") or ""
    ready = READY_AFTER if a.stage == "after-send" else READY_BEFORE

    if state in ready:
        print("[READY] state=%s stage=%s" % (state, a.stage))
        if a.stage == "before-send":
            print("提示：本检查只看状态与复核证据，不重算产物版本；对外发送请用 send_checked.py --dry-run（它会重算摘要，改稿后拒发）。")
        return 0

    print("[NOT_READY] state=%s，%s 要求 %s" % (state or "(空)", a.stage, "/".join(ready)))
    if state == "checks_passed":
        print("卡在复核：补 qa-YYYYMMDD.md 并用 --qa 升到 qa_passed")
    elif state == "blocked":
        print("卡在断点：%s" % (rec.get("blocked_reason") or rec.get("resume") or "见回执 resume"))
    elif state == "declined":
        print("该件已记为不办理：%s" % (rec.get("decision_basis") or ""))
    else:
        print("回执未进入状态机（旧格式或未走 register=True）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
