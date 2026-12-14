# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""Run the whole trim while the host is stopped: disable the autostart task,
stop gateway + scope workers, delete, VACUUM, restart, re-enable.

Launched detached by the agent with a delay so the agent's own turn can finish
before its host process is killed.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, r"[本地路径]")
import scope_trim_20261208 as trim  # noqa: E402

TASK = "ScopeRecall-038baa218a0c0bec5fa9"
LOG = r"[本地路径]"
NO_WINDOW = 0x08000000


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def task_cmd(args: list[str]) -> tuple[int, str]:
    p = subprocess.run(["schtasks", *args], capture_output=True, timeout=60,
                       creationflags=NO_WINDOW)
    return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace").strip()


def kill_scope_workers() -> list[int]:
    me = os.getpid()
    pids: list[int] = []
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' -and "
             "$_.CommandLine -match '-m scope_recall' -and $_.CommandLine -notmatch 'scope_trim' } | "
             "Select-Object -ExpandProperty ProcessId) -join ','"],
            capture_output=True, timeout=90, creationflags=NO_WINDOW
        ).stdout.decode("utf-8", "replace").strip()
        for chunk in out.split(","):
            if chunk.strip().isdigit() and int(chunk) != me:
                pids.append(int(chunk))
    except Exception:
        return []
    for pid in pids:
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True,
                       timeout=30, creationflags=NO_WINDOW)
    return pids


def main() -> int:
    delay = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    log(f"start, delay={delay}s")
    code, out = task_cmd(["/Change", "/TN", TASK, "/DISABLE"])
    log(f"task disable rc={code} {out[:120]}")
    if delay:
        time.sleep(delay)

    pid = trim.gateway_pid()
    log(f"gateway pid={pid} alive={trim.alive(pid)}")
    if trim.alive(pid):
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True,
                       timeout=60, creationflags=NO_WINDOW)
        for _ in range(90):
            if not trim.alive(pid):
                break
            time.sleep(1)
    log(f"gateway stopped={not trim.alive(pid)}")

    killed = kill_scope_workers()
    log(f"workers killed={killed}")
    time.sleep(5)

    try:
        rc = trim.do_delete()
        log(f"delete rc={rc}")
        rc = trim.do_compact(0)
        log(f"compact rc={rc}")
    finally:
        code, out = task_cmd(["/Change", "/TN", TASK, "/ENABLE"])
        log(f"task enable rc={code} {out[:120]}")

    rep = trim.read_report()
    log("report: " + json.dumps({
        "after_delete_mb": rep.get("after_delete_mb"),
        "free_pages_after_delete_mb": rep.get("free_pages_after_delete_mb"),
        "compact": rep.get("compact"),
    }, ensure_ascii=False)[:600])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
