# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""cron 前置脚本：重导微信最新解密副本、提取当日消息，打印清单与路径。

供「微信聊天日梳理」定时任务使用；stdout 会注入 agent 上下文。
"""
import datetime, os, subprocess, sys

BIN = r"[本地路径]"
SCRIPTS = os.path.join(os.environ.get("HERMES_HOME", r"[本地路径]"), "venv", "Scripts", "python.exe")

day = datetime.date.today().isoformat()
py = SCRIPTS if os.path.exists(SCRIPTS) else sys.executable

print(f"=== 微信日梳理前置：{day} ===")
r = subprocess.run([py, BIN, "--date", day, "--refresh"], capture_output=True, text=True, encoding="utf-8", errors="replace")
print(r.stdout.strip())
if r.returncode != 0:
    print("PREP FAILED", r.stderr[-1500:])
    sys.exit(0)

stamp = day.replace("-", "")
raw = rf"[本地路径]"
print(f"\n分会话明细目录：{raw}")
if os.path.isdir(raw):
    for f in sorted(os.listdir(raw)):
        p = os.path.join(raw, f)
        print(f"  {f}  {os.path.getsize(p)} bytes")
print(f"\n日报输出路径：[本地路径]")
