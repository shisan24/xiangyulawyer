# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""Playwright MCP 启动前检查（只读，不下载浏览器）。

用途：
  python playwright_preflight.py                 # 按 HH/config.yaml 检查浏览器可执行文件与 schema 缓存
  python playwright_preflight.py --json          # 机器可读输出
  python playwright_preflight.py --skip-schema-cache
  python playwright_preflight.py --schema-cache <path> --json --args --browser chromium --headless --isolated
  （--args 须放在最后，其后全部参数原样当作 playwright-mcp 参数检查）

退出码：0 通过；2 浏览器可执行文件不可用；3 配置错误；
        4 仅 schema 缓存过期/仍是旧工具名（警告级：浏览器可用，但模型按缓存会调不到 browser_*）。
本脚本绝不下载浏览器；缺 chrome-for-testing 时只打印两种修复方案（下载安装需另行批准，或改用系统 Chrome）。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# 2026-12-20 实测 @playwright/mcp 0.0.82（Playwright 1.64.0-alpha-1789764292000）tools/list 的 25 个工具。
EXPECTED_TOOL_NAMES = [
    "browser_close", "browser_resize", "browser_console_messages", "browser_handle_dialog",
    "browser_emulate_media", "browser_evaluate", "browser_file_upload", "browser_drop",
    "browser_find", "browser_fill_form", "browser_press_key", "browser_type",
    "browser_navigate", "browser_navigate_back", "browser_network_requests",
    "browser_network_request", "browser_run_code_unsafe", "browser_take_screenshot",
    "browser_snapshot", "browser_click", "browser_drag", "browser_hover",
    "browser_select_option", "browser_tabs", "browser_wait_for",
]


def hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or (Path.home() / "AppData/Local/hermes"))


def default_config_path() -> Path:
    return hermes_home() / "config.yaml"


def default_cache_path() -> Path:
    return hermes_home() / "cache" / "mcp_schema_cache.json"


def find_mcp_package():
    cands = []
    envp = os.environ.get("PLAYWRIGHT_MCP_PACKAGE")
    if envp:
        cands.append(Path(envp))
    cands += [
        Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules" / "@playwright" / "mcp",
        hermes_home() / "node" / "node_modules" / "@playwright" / "mcp",
    ]
    for cand in cands:
        if (cand / "cli.js").is_file() or (cand / "package.json").is_file():
            return cand
    return None


def find_node():
    return shutil.which("node") or shutil.which("node.exe")


def find_cli_js():
    pkg = find_mcp_package()
    if pkg and (pkg / "cli.js").is_file():
        return pkg / "cli.js"
    return None


def expected_chromium_path(browsers_path=None):
    """解析 Playwright 期望的 chromium 可执行文件；返回 (path or None, source)。"""
    pkg, node = find_mcp_package(), find_node()
    if pkg and node:
        try:
            proc = subprocess.run(
                [node, "-e", "process.stdout.write(require('playwright').chromium.executablePath())"],
                cwd=str(pkg), capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=25)
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip(), "playwright-node"
        except (OSError, subprocess.SubprocessError):
            pass
    bp = Path(browsers_path or os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
              or (Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"))
    exes = sorted(bp.glob("chromium-*/chrome-win64/chrome.exe"))
    if exes:
        return str(exes[-1]), "glob"
    return None, "unavailable"


def system_chrome_candidates():
    raw = [
        os.environ.get("PLAYWRIGHT_SYSTEM_CHROME", ""),
        r"[本地路径] Files\Google\Chrome\Application\chrome.exe",
        r"[本地路径] Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe"),
    ]
    return [str(Path(c)) for c in raw if c]


def find_system_chrome():
    for cand in system_chrome_candidates():
        if Path(cand).is_file():
            return cand
    return None


def arg_value(args, flag):
    for i, item in enumerate(args):
        if item == flag and i + 1 < len(args):
            return args[i + 1]
        if item.startswith(flag + "="):
            return item.split("=", 1)[1]
    return None


def load_playwright_config(config_path):
    import yaml  # 本机 python / venv 均已装 PyYAML
    data = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
    servers = data.get("mcp_servers") or {}
    cfg = servers.get("playwright")
    if not isinstance(cfg, dict):
        raise ValueError("config 中未找到 mcp_servers.playwright")
    return cfg


def check_browser(args, env=None, browsers_path=None):
    args = [str(x) for x in args]
    env = env or {}
    browser = arg_value(args, "--browser")
    exe = arg_value(args, "--executable-path")
    bp = (browsers_path or env.get("PLAYWRIGHT_BROWSERS_PATH")
          or os.environ.get("PLAYWRIGHT_BROWSERS_PATH"))
    rep = {"check": "browser", "browser": browser, "executable_path": exe,
           "browsers_path": bp, "ok": True, "code": 0, "detail": "",
           "remediation": [], "system_chrome": find_system_chrome()}
    if exe:
        if Path(exe).is_file():
            rep.update(ok=True, detail="使用显式 --executable-path：%s" % exe)
            return rep
        rep.update(ok=False, code=2, detail="--executable-path 指向的文件不存在：%s" % exe,
                   remediation=["检查 config.yaml mcp_servers.playwright.args 中的 --executable-path 路径"])
        return rep
    if browser not in (None, "chromium"):
        rep.update(ok=True, detail="浏览器 %r 非 chromium，跳过 chrome-for-testing 检查" % browser)
        return rep
    expected, source = expected_chromium_path(bp)
    rep["expected"] = expected
    rep["expected_source"] = source
    if expected and Path(expected).is_file():
        rep.update(ok=True, detail="chrome-for-testing 可执行文件存在：%s" % expected)
        return rep
    cand = rep["system_chrome"]
    rem = [
        "本检查不会下载浏览器。二选一（均需另行批准；本批未改 config）：",
        "A) 安装 chrome-for-testing（需要联网下载）： npx playwright install chromium",
        'B) 改用系统 Chrome：在 config.yaml mcp_servers.playwright.args 追加 "--executable-path" "%s"' % (
            cand or r"[本地路径] Files\Google\Chrome\Application\chrome.exe"),
        "   或改用包装脚本 scripts/mcp/playwright_mcp_launch.py 并加 --auto-system-chrome（缺 chrome-for-testing 时自动改用系统 Chrome，stderr 会明确提示）。",
    ]
    if not cand:
        rem.append("也未找到系统 Chrome；请先确认 Chrome 安装路径。")
    rep.update(ok=False, code=2,
               detail="缺少 chrome-for-testing 可执行文件：%s" % (
                   expected or "（无法解析期望路径；PLAYWRIGHT_BROWSERS_PATH=%s）" % bp),
               remediation=rem)
    return rep


def inspect_schema_cache(cache_path=None):
    path = Path(cache_path or default_cache_path())
    rep = {"check": "schema_cache", "path": str(path), "exists": path.is_file(),
           "ok": True, "code": 0, "detail": "", "names": [],
           "expected_count": len(EXPECTED_TOOL_NAMES)}
    if not rep["exists"]:
        rep.update(detail="缓存文件不存在（无需处理，首次发现会重建）")
        return rep
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        rep.update(ok=False, code=4, detail="缓存不可读：%s" % exc)
        return rep
    entry = data.get("playwright") if isinstance(data, dict) else None
    if not isinstance(entry, dict):
        rep.update(detail="缓存中无 playwright 条目（无需处理）")
        return rep
    names = [str(t.get("name", "")) for t in (entry.get("tools") or []) if isinstance(t, dict)]
    rep.update(names=names, written_at=entry.get("written_at"),
               fingerprint=entry.get("fingerprint"), ttl_ms=entry.get("ttl_ms"))
    missing = [n for n in EXPECTED_TOOL_NAMES if n not in names]
    extra = [n for n in names if n not in EXPECTED_TOOL_NAMES]
    legacy = [n for n in names if not n.startswith("browser_")]
    if not missing and not extra and len(names) == len(EXPECTED_TOOL_NAMES):
        rep["detail"] = "playwright 缓存 %d 个工具与实测 browser_* 一致" % len(names)
        return rep
    rep.update(
        ok=False, code=4,
        detail="playwright 缓存工具名过期：缓存 %d 个（旧式名 %d 个：%s），实测应为 %d 个 browser_*；"
               "与 Playwright MCP 0.0.82 不一致" % (
                   len(names), len(legacy),
                   ", ".join(legacy[:6]) + ("…" if len(legacy) > 6 else ""),
                   len(EXPECTED_TOOL_NAMES)))
    rep["missing"] = missing
    rep["extra"] = extra
    rep["remediation"] = [
        "仅修复方案，未改生产缓存：备份 %s 后，用 batch3/x03-playwright/"
        "mcp_schema_cache.playwright-fixed.json 中的 playwright 条目替换（或删除 playwright 键触发重新发现），"
        "重启 gateway 后核对工具为 mcp__playwright__browser_*。" % path,
        "若按方案改 config.yaml（加 --executable-path），config_fingerprint 会变化，旧缓存自动失效并重新发现。",
    ]
    return rep


def main():
    ap = argparse.ArgumentParser(description="Playwright MCP 启动前检查（只读，不下载浏览器）")
    ap.add_argument("--config", default=str(default_config_path()))
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    ap.add_argument("--skip-schema-cache", action="store_true")
    ap.add_argument("--schema-cache", default=None)
    ap.add_argument("--args", nargs=argparse.REMAINDER,
                    help="直接检查这组 playwright-mcp 参数（不读 config）")
    a = ap.parse_args()
    report = {"config": a.config, "browser": None, "schema_cache": None, "ok": True}
    try:
        if a.args:
            args, env, source = list(a.args), {}, "命令行 --args"
        else:
            cfg = load_playwright_config(a.config)
            args, env, source = cfg.get("args") or [], cfg.get("env") or {}, a.config
        report["config_source"] = source
        report["args"] = [str(x) for x in args]
    except Exception as exc:  # noqa: BLE001 - 启动前检查要把配置错误转成清晰退出码
        msg = "[playwright preflight] 配置读取失败：%s" % exc
        if a.json:
            print(json.dumps({"ok": False, "code": 3, "error": msg}, ensure_ascii=False))
        else:
            print(msg)
        return 3
    report["browser"] = check_browser(args, env)
    if not a.skip_schema_cache:
        report["schema_cache"] = inspect_schema_cache(a.schema_cache)
    rc = 0
    if not report["browser"]["ok"]:
        rc = 2
    elif report["schema_cache"] and not report["schema_cache"]["ok"]:
        rc = 4
    report["ok"] = rc == 0
    report["code"] = rc
    if a.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return rc
    print("[playwright preflight] 配置来源：%s；参数：%s" % (source, " ".join(report["args"])))
    b = report["browser"]
    print("[浏览器] %s — %s" % ("通过" if b["ok"] else "不通过", b["detail"]))
    for line in b.get("remediation", []):
        print("  " + line)
    sc = report.get("schema_cache")
    if sc:
        print("[Schema 缓存] %s — %s" % ("通过" if sc["ok"] else "警告", sc["detail"]))
        for line in sc.get("remediation", []):
            print("  " + line)
    return rc


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
