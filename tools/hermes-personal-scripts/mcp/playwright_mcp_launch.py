# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""Playwright MCP 启动包装：先做启动前检查，再启动真实 playwright-mcp（不下载浏览器）。

用法（作为 MCP command 的 argv 包装）：
  python playwright_mcp_launch.py [--auto-system-chrome] [--preflight-only] --browser chromium --headless --isolated

缺 chrome-for-testing 时：
  - 默认：快速失败（exit 2），stderr 打印缺失路径与两种修复方案（不下载）；
  - 加 --auto-system-chrome：若本机有系统 Chrome，自动追加 --executable-path 并继续启动，
    stderr 明示“已改用系统 Chrome”。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import playwright_preflight as pf  # noqa: E402


def main(argv):
    args = list(argv)
    auto = "--auto-system-chrome" in args
    preflight_only = "--preflight-only" in args
    args = [x for x in args if x not in ("--auto-system-chrome", "--preflight-only")]
    rep = pf.check_browser(args, env=os.environ)
    if not rep["ok"] and auto and rep.get("system_chrome") and not rep.get("executable_path"):
        args += ["--executable-path", rep["system_chrome"]]
        print("[playwright-mcp] chrome-for-testing 缺失（%s），--auto-system-chrome 改用系统 Chrome：%s"
              % (rep.get("expected"), rep["system_chrome"]), file=sys.stderr, flush=True)
        rep = pf.check_browser(args, env=os.environ)
    if not rep["ok"]:
        print("[playwright-mcp] 启动前检查未通过：%s" % rep["detail"], file=sys.stderr)
        for line in rep.get("remediation", []):
            print("  " + line, file=sys.stderr)
        return 2
    if preflight_only:
        print("[playwright-mcp] 启动前检查通过：%s" % rep["detail"], file=sys.stderr)
        return 0
    node, cli = pf.find_node(), pf.find_cli_js()
    if not node or not cli:
        print("[playwright-mcp] 找不到 node 或 @playwright/mcp/cli.js（node=%r cli=%r）" % (node, cli),
              file=sys.stderr)
        return 3
    cmd = [node, str(cli)] + args
    try:
        return subprocess.call(cmd)
    except OSError as exc:
        print("[playwright-mcp] 启动失败：%s" % exc, file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
