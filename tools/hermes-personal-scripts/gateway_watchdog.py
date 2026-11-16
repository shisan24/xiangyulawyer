# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""Gateway watchdog v6 — keep the Hermes gateway alive between logons.

Runs from Task Scheduler every 5 minutes (HermesGatewayWatchdog). Delegates the
decision to `hermes gateway ensure`, which is idempotent: when a healthy gateway
is already serving it returns state=ready and starts nothing (verified
2026-11-02: ensure returned ready, pid unchanged). It also refuses to act while
the host is draining or paused for an update (exit 6), so the watchdog never
fights a planned restart.

Why this exists: Hermes_Gateway only runs at logon. On 2026-11-01 16:02 the
gateway exited uncleanly and nothing restarted it for 19.5 hours — the desktop
showed "连接不上后端" the whole next morning.

Log: <HERMES_HOME>/logs/gateway-watchdog.log (JSON lines, self-trimmed).
"""
from __future__ import annotations

import glob
import json
import os
import subprocess
import sys
import time
from datetime import datetime

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
HOME = os.path.join(os.environ.get("LOCALAPPDATA", ""), "hermes")
LOG = os.path.join(HOME, "logs", "gateway-watchdog.log")
STATE = os.path.join(HOME, "gateway_state.json")


def _python() -> str:
    """The interpreter that actually runs the gateway (see gateway-service/Hermes_Gateway.vbs)."""
    for pattern in ("tools/python-3.1*/python.exe", "tools/python-3*/python.exe"):
        hits = sorted(glob.glob(os.path.join(HOME, pattern)))
        if hits:
            return hits[-1]
    return os.path.join(HOME, "hermes-agent", "venv", "Scripts", "python.exe")


def _pid_alive(pid: int) -> bool:
    if not pid:
        return False
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True, timeout=15, creationflags=NO_WINDOW,
        ).stdout.decode("utf-8", "replace")
    except Exception:
        return False
    return str(pid) in out and "INFO:" not in out


def _current() -> tuple[int, str]:
    try:
        with open(STATE, encoding="utf-8") as f:
            data = json.load(f)
        return int(data.get("pid") or 0), str(data.get("gateway_state") or "")
    except (OSError, ValueError, TypeError):
        return 0, ""


def _log(entry: dict) -> None:
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        with open(LOG, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        if len(lines) > 2000:
            with open(LOG, "w", encoding="utf-8") as f:
                f.writelines(lines[-500:])
    except OSError:
        pass


def main() -> int:
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    pid_before, state_before = _current()
    alive_before = _pid_alive(pid_before)

    env = dict(os.environ)
    env["HERMES_HOME"] = HOME
    env["PYTHONPATH"] = os.path.join(HOME, "hermes-agent") + (
        ";" + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    env["PYTHONIOENCODING"] = "utf-8"

    try:
        proc = subprocess.run(
            [_python(), "-m", "hermes_cli.main", "gateway", "ensure", "--json", "--timeout", "90"],
            cwd=HOME, env=env, capture_output=True, timeout=150, creationflags=NO_WINDOW,
        )
        code = proc.returncode
        raw = proc.stdout.decode("utf-8", "replace").strip()
        payload = {}
        for line in reversed(raw.splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    payload = json.loads(line)
                    break
                except ValueError:
                    continue
    except subprocess.TimeoutExpired:
        code, payload = -1, {"state": "ensure-timeout"}
    except Exception as exc:  # noqa: BLE001 - watchdog must never crash loudly
        code, payload = -2, {"state": f"ensure-error: {type(exc).__name__}"}

    pid_after, state_after = _current()
    entry = {
        "ts": started,
        "pid_before": pid_before,
        "alive_before": alive_before,
        "state_before": state_before,
        "exit": code,
        "ensure_state": payload.get("state"),
        "reason": payload.get("reason_code") or payload.get("detail"),
        "pid_after": pid_after,
        "state_after": state_after,
        "started_new": pid_after != pid_before,
    }
    _log(entry)

    # 0 = gateway ready (either it was already up, or ensure just started it).
    if code == 0:
        return 0
    # 6 = draining / paused for update: a planned stop, not our business.
    if code == 6:
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
