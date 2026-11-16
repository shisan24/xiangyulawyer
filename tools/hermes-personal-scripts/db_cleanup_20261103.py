# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""One-shot state.db cleanup for 2026-11-03 (dry-run by default).

What it does, in order:
  1. record pre-state; refuse to run if the backup target lacks room
  2. copy state.db (+wal) to [本地路径]
  3. stop the gateway (taskkill on the pid in gateway_state.json) and wait
  4. delete the fat `gateway.admission.result.v1.*` blobs in state_meta
  5. null out stored model reasoning on messages older than 7 days
     (conversation content, tool calls and titles are untouched)
  6. VACUUM + ANALYZE, report the new size
  7. start the gateway again via `gateway ensure` and verify it answers

Usage:  python db_cleanup_20261103.py plan     # read-only, prints what would happen
        python db_cleanup_20261103.py run      # does it
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone

HOME = r"[本地路径]"
DB = os.path.join(HOME, "state.db")
WORK = r"[本地路径]"
REPORT = os.path.join(WORK, "report.json")
NO_WINDOW = 0x08000000
KEEP_REASONING_DAYS = 7
ADMISSION_PREFIX = "gateway.admission.result.v1."
ADMISSION_MIN_BYTES = 1048576
KEEP_ADMISSION = 100


def mb(n: float) -> float:
    return round(n / 1048576.0, 1)


def db_size() -> dict:
    out = {}
    for suffix in ("", "-wal"):
        p = DB + suffix
        out[suffix or "main"] = os.path.getsize(p) if os.path.exists(p) else 0
    return out


def gateway_pid() -> int:
    try:
        with open(os.path.join(HOME, "gateway_state.json"), encoding="utf-8") as f:
            return int(json.load(f).get("pid") or 0)
    except (OSError, ValueError, TypeError):
        return 0


def pid_alive(pid: int) -> bool:
    if not pid:
        return False
    r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                       capture_output=True, timeout=20, creationflags=NO_WINDOW)
    out = r.stdout.decode("utf-8", "replace")
    return str(pid) in out and "INFO:" not in out


def count_junk(con) -> tuple[int, int]:
    """Admission results pile up one full agent result (~4 MB) per request.
    Keep the newest KEEP_ADMISSION rows (retry/idempotency window is hours, not days)."""
    row = con.execute(
        f"SELECT count(*), coalesce(sum(length(value)),0) FROM state_meta "
        f"WHERE key LIKE ? AND rowid NOT IN "
        f"(SELECT rowid FROM state_meta WHERE key LIKE ? ORDER BY rowid DESC LIMIT ?)",
        (ADMISSION_PREFIX + "%", ADMISSION_PREFIX + "%", KEEP_ADMISSION)
    ).fetchone()
    return int(row[0] or 0), int(row[1] or 0)


def reasoning_rows(con) -> tuple[int, int]:
    cutoff = time.time() - KEEP_REASONING_DAYS * 86400
    row = con.execute(
        "SELECT count(*), coalesce(sum(length(coalesce(reasoning,'')) + length(coalesce(reasoning_content,'')) "
        "+ length(coalesce(reasoning_details,''))),0) FROM messages "
        "WHERE timestamp < ? AND (reasoning IS NOT NULL OR reasoning_content IS NOT NULL OR reasoning_details IS NOT NULL)",
        (cutoff,)).fetchone()
    return int(row[0] or 0), int(row[1] or 0)


def holders() -> list:
    try:
        sys.path.insert(0, os.path.join(HOME, "hermes-agent"))
        import hermes_state_holders as h
        return [(p, h.describe_holder_pid(p)) for p, _ in h.foreign_state_db_holders(DB)]
    except Exception as exc:  # noqa: BLE001
        return [(-1, f"probe-error: {type(exc).__name__}: {exc}")]


def plan() -> dict:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=10)
    junk_n, junk_b = count_junk(con)
    rsn_n, rsn_b = reasoning_rows(con)
    free = shutil.disk_usage(os.path.dirname(DB))
    con.close()
    return {
        "db": {k: mb(v) for k, v in db_size().items()},
        "admission_rows": junk_n, "admission_mb": mb(junk_b),
        "reasoning_rows": rsn_n, "reasoning_mb": mb(rsn_b),
        "free_c_mb": mb(free.free),
        "keep_reasoning_days": KEEP_REASONING_DAYS,
        "gateway_pid": gateway_pid(),
    }


def run() -> int:
    os.makedirs(WORK, exist_ok=True)
    report = {"started": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}
    report["before"] = {k: mb(v) for k, v in db_size().items()}
    report["plan"] = plan()

    need = os.path.getsize(DB) + 512 * 1024 * 1024
    free = shutil.disk_usage(r"[本地路径]").free
    report["backup_space_mb"] = mb(free)
    if free < need:
        report["aborted"] = "not enough space on D: for a 3 GB backup"
        _write(report)
        return 2

    # 1) backup
    bak = os.path.join(WORK, "state.db.pre-cleanup")
    for suffix in ("", "-wal"):
        src = DB + suffix
        if os.path.exists(src):
            shutil.copy2(src, bak + suffix)
    report["backup"] = {"path": bak, "mb": mb(os.path.getsize(bak))}

    # 2) stop gateway
    pid = gateway_pid()
    report["gateway_pid"] = pid
    if pid and pid_alive(pid):
        subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                       capture_output=True, timeout=60, creationflags=NO_WINDOW)
        for _ in range(60):
            if not pid_alive(pid):
                break
            time.sleep(1)
    report["gateway_stopped"] = not pid_alive(pid)
    time.sleep(2)
    report["holders_after_stop"] = holders()

    # 3) edits
    con = sqlite3.connect(DB, timeout=60)
    con.execute("PRAGMA busy_timeout=60000")
    junk_n, junk_b = count_junk(con)
    cur = con.execute(
        "DELETE FROM state_meta WHERE key LIKE ? AND rowid NOT IN "
        "(SELECT rowid FROM state_meta WHERE key LIKE ? ORDER BY rowid DESC LIMIT ?)",
        (ADMISSION_PREFIX + "%", ADMISSION_PREFIX + "%", KEEP_ADMISSION))
    report["deleted_admission"] = {"rows": cur.rowcount, "mb": mb(junk_b)}

    cutoff = time.time() - KEEP_REASONING_DAYS * 86400
    rsn_n, rsn_b = reasoning_rows(con)
    cur = con.execute(
        "UPDATE messages SET reasoning=NULL, reasoning_content=NULL, reasoning_details=NULL "
        "WHERE timestamp < ? AND (reasoning IS NOT NULL OR reasoning_content IS NOT NULL OR reasoning_details IS NOT NULL)",
        (cutoff,))
    report["nulled_reasoning"] = {"rows": cur.rowcount, "mb": mb(rsn_b)}
    con.commit()

    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    report["size_before_vacuum"] = {k: mb(v) for k, v in db_size().items()}

    # FTS segments merge before the rewrite: dropped rows leave tombstones behind.
    fts_done = {}
    for fts in ("messages_fts", "messages_fts_trigram"):
        t0 = time.time()
        try:
            con.execute(f"INSERT INTO {fts}({fts}) VALUES('optimize')")
            con.commit()
            fts_done[fts] = {"ok": True, "seconds": round(time.time() - t0, 1)}
        except sqlite3.Error as exc:
            fts_done[fts] = {"ok": False, "error": str(exc)}
    report["fts_optimize"] = fts_done

    t0 = time.time()
    con.execute("VACUUM")
    report["vacuum_seconds"] = round(time.time() - t0, 1)
    con.execute("ANALYZE")
    con.commit()
    con.close()
    report["after"] = {k: mb(v) for k, v in db_size().items()}

    # 4) restart
    env = dict(os.environ)
    env["HERMES_HOME"] = HOME
    env["PYTHONPATH"] = os.path.join(HOME, "hermes-agent")
    py = sorted(
        os.path.join(HOME, "tools", d, "python.exe")
        for d in os.listdir(os.path.join(HOME, "tools")) if d.startswith("python-3.1")
    )[-1] if os.path.isdir(os.path.join(HOME, "tools")) else sys.executable
    proc = subprocess.run([py, "-m", "hermes_cli.main", "gateway", "ensure", "--json", "--timeout", "120"],
                          cwd=HOME, env=env, capture_output=True, timeout=180, creationflags=NO_WINDOW)
    report["restart"] = {"exit": proc.returncode,
                         "stdout_tail": proc.stdout.decode("utf-8", "replace").strip().splitlines()[-1:]}
    report["gateway_pid_after"] = gateway_pid()
    report["finished"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    _write(report)
    return 0


def _write(report: dict) -> None:
    os.makedirs(WORK, exist_ok=True)
    with open(REPORT + ".tmp", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    os.replace(REPORT + ".tmp", REPORT)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "plan"
    if mode == "run":
        raise SystemExit(run())
    print(json.dumps(plan(), ensure_ascii=False, indent=2))
    print("holders:", holders())
