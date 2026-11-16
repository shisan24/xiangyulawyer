# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""Enforce a 60-day retention on the scope-recall store (2026-11-03).

The store is append-only by design: source_events keep every captured turn and
lexical_postings index them. Nothing older than the cutoff is referenced by a
claim (verified 2026-11-03: 0 of 金额 claims cite an event older than 60 days),
so dropping those events removes raw material, not memories.

Order matters: no FK is declared CASCADE, so dependents go first.

  plan  -> read-only numbers
  run   -> backup, stop gateway + worker, delete, VACUUM, restart
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone

HOME = r"[本地路径]"
DB = os.path.join(HOME, "scope-recall", "memory.sqlite3")
WORK = r"[本地路径]"
REPORT = os.path.join(WORK, "report.json")
SWEPT = ["_swept-worker-configs-20260930", "_swept-worker-configs-20261004",
         "_swept-worker-configs-20261011", "_swept-worker-configs-20261025",
         "_swept-worker-configs-20261101"]
CUTOFF_DAYS = 60
NO_WINDOW = 0x08000000


def mb(n):
    return round(n / 1048576.0, 1)


def cutoff_date() -> str:
    return (date.today() - timedelta(days=CUTOFF_DAYS)).isoformat()


def _q(con, sql, args=()):
    return con.execute(sql, args).fetchone()


def plan() -> dict:
    cut = cutoff_date()
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=15)
    old_events = _q(con, "select count(*) from source_events where substr(recorded_at,1,10) < ?", (cut,))[0]
    old_ids = f"(select event_id from source_events where substr(recorded_at,1,10) < '{cut}')"
    out = {
        "cutoff": cut,
        "db_mb": mb(os.path.getsize(DB)),
        "events_total": _q(con, "select count(*) from source_events")[0],
        "events_to_drop": old_events,
        "dependents": {
            t: _q(con, f"select count(*) from {t} where {c} in {old_ids}")[0]
            for t, c in (("evidence_links", "source_ref"), ("source_authorizations", "event_id"))
        },
        "claims_citing_old": _q(con, f"select count(distinct object_ref) from evidence_links "
                                     f"where object_kind='claim' and source_ref in {old_ids}")[0],
        "postings_to_drop": _q(con, "select count(*) from lexical_postings where source_id in "
                                    "(select source_id from source_events where substr(recorded_at,1,10) < ?)",
                               (cut,))[0],
        "swept_dirs": {d: mb(sum(os.path.getsize(os.path.join(r, f))
                                 for r, _, fs in os.walk(os.path.join(HOME, "scope-recall", d)) for f in fs))
                       for d in SWEPT if os.path.isdir(os.path.join(HOME, "scope-recall", d))},
    }
    con.close()
    return out


def gateway_pid() -> int:
    try:
        with open(os.path.join(HOME, "gateway_state.json"), encoding="utf-8") as f:
            return int(json.load(f).get("pid") or 0)
    except (OSError, ValueError, TypeError):
        return 0


def alive(pid: int) -> bool:
    if not pid:
        return False
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                         capture_output=True, timeout=20, creationflags=NO_WINDOW
                         ).stdout.decode("utf-8", "replace")
    return str(pid) in out and "INFO:" not in out


def stop_scope_workers() -> list:
    """The worker is spawned per batch; kill any live one so VACUUM can take the lock.

    Must never match this script's own command line: it contains 'scope_recall_prune',
    and a previous version killed itself here (2026-11-03, silent exit=1).
    """
    pids = []
    me = os.getpid()
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' -and "
             "$_.CommandLine -match '-m scope' -and $_.CommandLine -notmatch 'prune' } | "
             "Select-Object -ExpandProperty ProcessId) -join ','"],
            capture_output=True, timeout=60, creationflags=NO_WINDOW).stdout.decode("utf-8", "replace").strip()
        for chunk in out.split(","):
            if chunk.strip().isdigit() and int(chunk) != me:
                pids.append(int(chunk))
    except Exception:
        return []
    for pid in pids:
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True,
                       timeout=30, creationflags=NO_WINDOW)
    return pids


def run() -> int:
    os.makedirs(WORK, exist_ok=True)
    rep = {"started": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}
    rep["plan"] = plan()
    rep["before_mb"] = mb(os.path.getsize(DB))

    # 1) consistent backup: stop writers first, then copy (no WAL writers left)
    pid = gateway_pid()
    rep["gateway_pid"] = pid
    if alive(pid):
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True,
                       timeout=60, creationflags=NO_WINDOW)
        for _ in range(60):
            if not alive(pid):
                break
            time.sleep(1)
    rep["gateway_stopped"] = not alive(pid)
    rep["workers_killed"] = stop_scope_workers()
    time.sleep(2)

    bak = os.path.join(WORK, "memory.sqlite3.pre-prune")
    shutil.copy2(DB, bak)
    rep["backup"] = bak
    rep["backup_mb"] = mb(os.path.getsize(bak))

    # 2) delete (dependents first; no FK cascade in this schema)
    cut = cutoff_date()
    con = sqlite3.connect(DB, timeout=120)
    con.execute("PRAGMA busy_timeout=120000")
    con.execute("PRAGMA foreign_keys=OFF")
    steps = {}
    old_ids = f"(select event_id from source_events where substr(recorded_at,1,10) < '{cut}')"
    old_sids = f"(select source_id from source_events where substr(recorded_at,1,10) < '{cut}')"

    cur = con.execute(f"DELETE FROM evidence_links WHERE source_ref IN {old_ids}")
    steps["evidence_links"] = cur.rowcount
    cur = con.execute(f"DELETE FROM source_authorizations WHERE event_id IN {old_ids}")
    steps["source_authorizations"] = cur.rowcount
    cur = con.execute(f"DELETE FROM lexical_postings WHERE source_id IN {old_sids}")
    steps["lexical_postings"] = cur.rowcount
    cur = con.execute("DELETE FROM source_events WHERE substr(recorded_at,1,10) < ?", (cut,))
    steps["source_events"] = cur.rowcount
    cur = con.execute("DELETE FROM lexical_terms WHERE term_id NOT IN (SELECT DISTINCT term_id FROM lexical_postings)")
    steps["lexical_terms"] = cur.rowcount
    con.commit()
    rep["deleted"] = steps

    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    rep["size_before_vacuum_mb"] = mb(os.path.getsize(DB))
    t0 = time.time()
    try:
        con.execute("VACUUM")
        con.execute("ANALYZE")
        rep["vacuum_seconds"] = round(time.time() - t0, 1)
    except sqlite3.OperationalError as exc:
        rep["vacuum_error"] = str(exc)
    rep["integrity"] = _q(con, "pragma quick_check")[0]
    rep["after_mb"] = mb(os.path.getsize(DB))
    rep["events_left"] = _q(con, "select count(*) from source_events")[0]
    rep["claims_left"] = _q(con, "select count(*) from claims")[0]
    con.close()

    # 3) swept worker-config archives (pure garbage)
    freed = 0.0
    for d in SWEPT:
        path = os.path.join(HOME, "scope-recall", d)
        if os.path.isdir(path):
            size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(path) for f in fs)
            shutil.rmtree(path, ignore_errors=True)
            freed += size
    rep["swept_dirs_removed_mb"] = mb(freed)

    # 4) restart
    env = dict(os.environ)
    env["HERMES_HOME"] = HOME
    env["PYTHONPATH"] = os.path.join(HOME, "hermes-agent")
    py = os.path.join(HOME, "hermes-agent", "venv", "Scripts", "python.exe")
    proc = subprocess.run([py, "-m", "hermes_cli.main", "gateway", "ensure", "--json", "--timeout", "120"],
                          cwd=HOME, env=env, capture_output=True, timeout=180, creationflags=NO_WINDOW)
    rep["restart_exit"] = proc.returncode
    rep["restart_tail"] = proc.stdout.decode("utf-8", "replace").strip().splitlines()[-1:]
    rep["gateway_pid_after"] = gateway_pid()
    rep["finished"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    with open(REPORT + ".tmp", "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    os.replace(REPORT + ".tmp", REPORT)
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "plan"
    if mode == "run":
        try:
            raise SystemExit(run())
        except SystemExit:
            raise
        except BaseException as exc:  # noqa: BLE001 - leave evidence, never die silently
            import traceback
            crash = {"crashed": True, "error": f"{type(exc).__name__}: {exc}",
                     "traceback": traceback.format_exc()[-3000:],
                     "at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}
            try:
                os.makedirs(WORK, exist_ok=True)
                with open(REPORT, "w", encoding="utf-8") as f:
                    json.dump(crash, f, ensure_ascii=False, indent=2)
            except OSError:
                pass
            print(crash["traceback"], file=sys.stderr)
            raise SystemExit(1)
    print(json.dumps(plan(), ensure_ascii=False, indent=2))
