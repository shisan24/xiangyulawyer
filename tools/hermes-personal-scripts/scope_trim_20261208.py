# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""Step 2+3 of the scope-recall store trim (2026-12-08).  Three modes.

  plan     read-only numbers
  delete   run the deletes in one transaction (gateway keeps running; WAL)
  compact  stop gateway -> VACUUM -> ANALYZE -> checkpoint -> restart

Deletes:
  1. candidate_evidence rows of candidates whose lifecycle state is archived or
     resolved (terminal: nothing re-evaluates them; claims keep their own
     evidence_links).
  2. candidate_evaluations in obsolete/failed (terminal states only; rows still
     waiting for evidence are kept so the scheduler does not requeue them).
  3. source_events older than the 60-day cutoff that are cited by no claim, sit
     in no episode and back no candidate, plus their own bookkeeping rows.

Deletes are split from VACUUM because VACUUM needs the write lock the gateway
holds: 'compact' is launched detached with a delay so it can stop the host that
would otherwise kill it mid-run.
"""
from __future__ import annotations

import hashlib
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
WORK = os.path.join(r"[本地路径]", f"scope-recall-trim-{date.today():%Y%m%d}")
REPORT = os.path.join(WORK, "report.json")
TRIM_KEEP = 2          # keep this many dated trim dirs (each holds a pre-trim backup)
CUTOFF_DAYS = 60
NO_WINDOW = 0x08000000

S_SQL = (
    "select s.event_id, s.source_id from source_events s where substr(s.recorded_at,1,10) < ?"
    " and not exists(select 1 from evidence_links l where l.source_ref=s.event_id and l.object_kind='claim')"
    " and not exists(select 1 from episode_events e where e.source_ref=s.event_id)"
    " and not exists(select 1 from candidate_evidence ce where ce.source_ref=s.event_id)"
)


def mb(n: float) -> float:
    return round(n / 1048576.0, 1)


def cutoff() -> str:
    return (date.today() - timedelta(days=CUTOFF_DAYS)).isoformat()


def sha(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def query(con, sql, args=()):
    return con.execute(sql, args).fetchone()


def plan() -> dict:
    cut = cutoff()
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=30)
    out = {
        "db_mb": mb(os.path.getsize(DB)),
        "cutoff": cut,
        "events_total": query(con, "select count(*) from source_events")[0],
        "claims": query(con, "select count(*) from claims")[0],
        "ce_archived_or_resolved": query(
            con,
            "select count(*) from candidate_evidence e join candidate_lifecycle l"
            " on l.candidate_ref=e.candidate_ref and l.candidate_revision=e.candidate_revision"
            " where l.processing_state in ('archived','resolved')",
        )[0],
        "evals_obsolete_or_failed": query(
            con, "select count(*) from candidate_evaluations where state in ('obsolete','failed')")[0],
        "events_to_drop": query(con, f"select count(*) from ({S_SQL}) x", (cut,))[0],
        "postings_to_drop": query(
            con, "select count(*) from lexical_postings where source_id in "
                 f"(select source_id from ({S_SQL}) x)", (cut,))[0],
        "free_pages_mb": round(query(con, "pragma page_size")[0] *
                               query(con, "pragma freelist_count")[0] / 1048576, 1),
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
                         capture_output=True, timeout=20,
                         creationflags=NO_WINDOW).stdout.decode("utf-8", "replace")
    return str(pid) in out and "INFO:" not in out


def read_report() -> dict:
    try:
        with open(REPORT, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_report(rep: dict) -> None:
    os.makedirs(WORK, exist_ok=True)
    with open(REPORT + ".tmp", "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    os.replace(REPORT + ".tmp", REPORT)


def backup() -> dict:
    os.makedirs(WORK, exist_ok=True)
    bak = os.path.join(WORK, "memory.sqlite3.pre-prune")
    if os.path.exists(bak) and os.path.getsize(bak) == os.path.getsize(DB):
        return {"path": bak, "mb": mb(os.path.getsize(bak)), "reused": True}
    shutil.copy2(DB, bak)
    return {"path": bak, "mb": mb(os.path.getsize(bak)), "reused": False, "sha256": sha(bak)}


def rotate_old_trims(keep: int = TRIM_KEEP) -> list[str]:
    """Keep the newest `keep` dated trim dirs (each holds its own pre-trim backup)."""
    root = r"[本地路径]"
    try:
        dirs = sorted(d for d in os.listdir(root)
                      if d.startswith("scope-recall-trim-") and os.path.isdir(os.path.join(root, d)))
    except OSError:
        return []
    mine = os.path.basename(WORK)
    older = [d for d in dirs if d < mine]
    drop = older[:max(0, len(older) - (keep - 1))]
    for d in drop:
        shutil.rmtree(os.path.join(root, d), ignore_errors=True)
    return drop


def do_delete() -> int:
    rep = read_report()
    rep.setdefault("started", datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"))
    rep["plan"] = plan()
    rep["before_mb"] = mb(os.path.getsize(DB))
    rep["backup"] = backup()

    con = sqlite3.connect(DB, timeout=300)
    con.execute("PRAGMA busy_timeout=300000")
    con.execute("PRAGMA foreign_keys=OFF")
    cur = con.cursor()
    steps = {}
    t0 = time.time()

    cut = cutoff()
    cur.execute("CREATE TEMP TABLE drop_events(event_id TEXT PRIMARY KEY, source_id INTEGER)")
    cur.execute(f"INSERT INTO drop_events {S_SQL}", (cut,))
    steps["drop_events"] = cur.rowcount

    def dele(label: str, sql: str):
        cur.execute(sql)
        steps[label] = cur.rowcount

    dele("lexical_postings", "DELETE FROM lexical_postings WHERE source_id IN "
                             "(SELECT source_id FROM drop_events)")
    for table, col in (("source_authorizations", "event_id"), ("expired_vectors", "source_ref"),
                       ("session_brief_injections", "object_ref"), ("object_blocks", "object_ref"),
                       ("deletion_members", "object_ref")):
        dele(table, f"DELETE FROM {table} WHERE {col} IN (SELECT event_id FROM drop_events)")
    dele("source_events", "DELETE FROM source_events WHERE event_id IN "
                          "(SELECT event_id FROM drop_events)")
    dele("lexical_terms", "DELETE FROM lexical_terms WHERE term_id NOT IN "
                          "(SELECT DISTINCT term_id FROM lexical_postings)")
    dele("candidate_evidence", "DELETE FROM candidate_evidence WHERE EXISTS ("
                               "SELECT 1 FROM candidate_lifecycle l WHERE l.candidate_ref=candidate_evidence.candidate_ref"
                               " AND l.candidate_revision=candidate_evidence.candidate_revision"
                               " AND l.processing_state IN ('archived','resolved'))")
    dele("candidate_evaluations", "DELETE FROM candidate_evaluations WHERE state IN ('obsolete','failed')")
    con.commit()
    rep["deleted"] = steps
    rep["delete_seconds"] = round(time.time() - t0, 1)

    try:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.OperationalError as exc:
        rep["checkpoint_error"] = str(exc)
    rep["integrity_after_delete"] = query(con, "pragma quick_check")[0]
    rep["fk_violations"] = query(con, "select count(*) from pragma_foreign_key_check()")[0]
    rep["after_delete_mb"] = mb(os.path.getsize(DB))
    rep["free_pages_after_delete_mb"] = round(query(con, "pragma page_size")[0] *
                                              query(con, "pragma freelist_count")[0] / 1048576, 1)
    rep["events_left"] = query(con, "select count(*) from source_events")[0]
    rep["claims_left"] = query(con, "select count(*) from claims")[0]
    rep["claim_links_left"] = query(con, "select count(*) from evidence_links where object_kind='claim'")[0]
    rep["candidate_evidence_left"] = query(con, "select count(*) from candidate_evidence")[0]
    con.close()
    rep["deleted_at"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    rep["rotated_trim_dirs"] = rotate_old_trims()
    write_report(rep)
    print(json.dumps({k: rep[k] for k in ("deleted", "delete_seconds", "integrity_after_delete",
                                          "fk_violations", "after_delete_mb",
                                          "free_pages_after_delete_mb", "events_left",
                                          "claims_left", "claim_links_left",
                                          "candidate_evidence_left")},
                     ensure_ascii=False, indent=1))
    return 0


def do_compact(delay: int = 0) -> int:
    if delay:
        time.sleep(delay)
    rep = read_report()
    pid = gateway_pid()
    rep["compact"] = {"gateway_pid": pid}
    if alive(pid):
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True,
                       timeout=60, creationflags=NO_WINDOW)
        for _ in range(90):
            if not alive(pid):
                break
            time.sleep(1)
    rep["compact"]["gateway_stopped"] = not alive(pid)
    time.sleep(3)

    con = sqlite3.connect(DB, timeout=300)
    con.execute("PRAGMA busy_timeout=300000")
    size_before = mb(os.path.getsize(DB))
    t0 = time.time()
    try:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.execute("VACUUM")
        con.execute("ANALYZE")
        rep["compact"]["vacuum_seconds"] = round(time.time() - t0, 1)
    except sqlite3.OperationalError as exc:
        rep["compact"]["vacuum_error"] = str(exc)
    rep["compact"]["integrity"] = query(con, "pragma quick_check")[0]
    rep["compact"]["size_before_mb"] = size_before
    rep["compact"]["size_after_mb"] = mb(os.path.getsize(DB))
    con.close()

    env = dict(os.environ)
    env["HERMES_HOME"] = HOME
    env["PYTHONPATH"] = os.path.join(HOME, "hermes-agent")
    py = os.path.join(HOME, "hermes-agent", "venv", "Scripts", "python.exe")
    proc = subprocess.run([py, "-m", "hermes_cli.main", "gateway", "ensure", "--json", "--timeout", "120"],
                          cwd=HOME, env=env, capture_output=True, timeout=300, creationflags=NO_WINDOW)
    rep["compact"]["restart_exit"] = proc.returncode
    rep["compact"]["restart_tail"] = proc.stdout.decode("utf-8", "replace").strip().splitlines()[-1:]
    rep["compact"]["gateway_pid_after"] = gateway_pid()
    rep["compact"]["finished"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    write_report(rep)
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "plan"
    try:
        if mode == "delete":
            raise SystemExit(do_delete())
        if mode == "compact":
            raise SystemExit(do_compact(int(sys.argv[2]) if len(sys.argv) > 2 else 0))
    except SystemExit:
        raise
    except BaseException as exc:  # never die without evidence
        import traceback
        rep = read_report()
        rep["crashed"] = {"error": f"{type(exc).__name__}: {exc}", "mode": mode,
                          "traceback": traceback.format_exc()[-3000:]}
        try:
            write_report(rep)
        except OSError:
            pass
        print(rep["crashed"]["traceback"], file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(plan(), ensure_ascii=False, indent=1))
