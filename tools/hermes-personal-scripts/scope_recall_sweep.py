# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""Sweep terminal work_items: mark provably dead work obsolete, keep retryable failures.

Terminal = last error segment in scope_recall's TERMINAL_FAILURES
(derivation_invalid / input_invalid / model_refused / sensitive_request, case-insensitive),
or the subject revision no longer exists. Everything else (network, timeout,
model_unavailable, lease_exhausted, version_conflict) is left for the worker's
own auto-recovery.

Usage:
    python scope_recall_sweep.py            # dry run, prints the plan
    python scope_recall_sweep.py --apply    # writes obsolete + manifest
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
from pathlib import Path

HOME = Path.home() / "AppData/Local/hermes"
DB = HOME / "scope-recall/memory.sqlite3"
SCRATCH = HOME / "cache/scratch"
TERMINAL = {"derivation_invalid", "input_invalid", "model_refused", "sensitive_request", "source_missing"}


def last_segment(code: str | None) -> str:
    parts = [p for p in (code or "").split("|") if p]
    return parts[-1].lower() if parts else ""


def retry_generations_spent(code: str | None) -> bool:
    """A retryable code whose earlier generations are all used up will not be re-opened again."""
    text = code or ""
    return "retried:" in text or "auto_retry:2|" in text


def subject_alive(con, work_type: str, ref: str, rev: int) -> bool:
    if work_type == "evaluate_candidate":
        ref = ref[11:] if ref.startswith("candidate:") else ref
        return con.execute(
            "select 1 from candidate_lifecycle where candidate_ref=? and candidate_revision=?", (ref, rev)
        ).fetchone() is not None
    if work_type in ("embed", "rebuild_projection") and ref.startswith("claim-"):
        return con.execute(
            "select 1 from claim_versions where claim_id=? and revision=?", (ref, rev)
        ).fetchone() is not None
    return con.execute(
        "select 1 from source_events where event_id=? and source_revision=?", (ref, rev)
    ).fetchone() is not None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--db", default=str(DB))
    args = parser.parse_args()

    con = sqlite3.connect(args.db, timeout=120)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "select work_id,work_type,subject_ref,subject_revision,scope_id,attempt,last_error_code "
        "from work_items where state='failed' order by work_id"
    )]
    plan = []
    for r in rows:
        code = last_segment(r["last_error_code"])
        alive = subject_alive(con, r["work_type"], r["subject_ref"], r["subject_revision"])
        if not alive:
            reason = "subject_revision_gone"
        elif code in TERMINAL:
            reason = f"terminal:{code}"
        elif code == "lease_exhausted" and retry_generations_spent(r["last_error_code"]):
            reason = "terminal:lease_exhausted_retries_spent"
        else:
            plan.append(dict(r, bucket="keep", reason=f"retryable:{code}"))
            continue
        plan.append(dict(r, bucket="obsolete", reason=reason))

    obsoletes = [p for p in plan if p["bucket"] == "obsolete"]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    manifest = SCRATCH / f"scope-sweep-{stamp}.json"
    SCRATCH.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(dict(created_at=stamp, apply=args.apply, plan=plan), ensure_ascii=False, indent=1),
                        encoding="utf-8")

    changed = 0
    if args.apply and obsoletes:
        con.execute("BEGIN IMMEDIATE")
        for p in obsoletes:
            changed += con.execute(
                "update work_items set state='obsolete', "
                "last_error_code=coalesce(last_error_code,'')||'|cleanup:" + stamp + "' "
                "where work_id=? and state='failed'", (p["work_id"],)
            ).rowcount
        con.commit()
    con.close()

    print(json.dumps(dict(total=len(plan), obsolete=len(obsoletes), kept=len(plan) - len(obsoletes),
                          changed=changed, manifest=str(manifest),
                          obsolete_rows=[(p["work_id"], p["work_type"], p["reason"]) for p in obsoletes],
                          keep_rows=[(p["work_id"], p["work_type"], p["reason"]) for p in plan if p["bucket"] == "keep"]),
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
