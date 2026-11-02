# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""Monthly refresh of the two skill-registry usage columns from state.db (read-only).

Run by the no-agent cron job "技能使用列月度重算". It does not touch state.db,
does not change skill files, and only rewrites the two registry tables' last two
columns plus the "本次重算范围" header line. Every write is backed up.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import re
import shutil
import sqlite3
import sys
from pathlib import Path

HOME = Path(os.environ.get("HERMES_HOME") or (Path.home() / "AppData/Local/hermes"))
DB = HOME / "state.db"
TARGETS = [
    HOME / "skills/skill-manager/references/skill-registry.md",
    HOME / "skills/capabilities/references/current-catalog.md",
]
ROW_RE = re.compile(r"^\|\s*`([^`]+)`\s*\|(.*)\|\s*$")
RANGE_RE = re.compile(r"^使用列的本次重算范围：.*$", re.M)

ALIASES = {
    "enforcement-case-assistant": "执行案件助手",
    "legal-contract-review-methodology": "contract-review-methodology",
    "legal-contract-review": "contract-review-delivery",
    "c-disk-cleanup-pro": "windows-disk-space-cleanup",
    "windows-health": "windows-disk-space-cleanup",
    "legal": "Legal",
    "creative-ideation": "ideation",
    "knowledge-base": "knowledge_base",
    "kdocs-skill": "kdocs",
    "mineru-api": "mineru-cli",
    "audiocraft": "audiocraft-audio-generation",
    "segment-anything": "segment-anything-model",
    "self-improving-agent": "self-improvement",
    "plan": "plan-mode",
    "tiangong-wps-word-automation-cn": "wps-word-automation",
}


def parse_rows(text: str):
    rows = []
    for line in text.splitlines():
        m = ROW_RE.match(line)
        if m:
            rows.append((m.group(1), line))
    return rows


def norm(name: str, names: set[str]) -> str | None:
    if name in names:
        return name
    if name in ALIASES and ALIASES[name] in names:
        return ALIASES[name]
    if ":" in name:
        tail = name.split(":")[-1]
        if tail in names:
            return tail
    if "/" in name:
        tail = name.rstrip("/").split("/")[-1]
        if tail in names:
            return tail
    low = name.strip().lower()
    for candidate in names:
        if candidate.lower() == low:
            return candidate
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exclude-session", action="append", default=[],
                    help="session id to exclude (repeatable)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not DB.exists():
        print(f"[CRON_FAILURE] state.db not found: {DB}")
        return 2

    texts = {}
    names = set()
    archived = set()
    for p in TARGETS:
        if not p.exists():
            print(f"[CRON_FAILURE] registry not found: {p}")
            return 2
        raw_bytes = p.read_bytes()
        had_crlf = bytes([13, 10]) in raw_bytes
        text = p.read_text(encoding="utf-8")
        rows = parse_rows(text)
        if not rows:
            print(f"[CRON_FAILURE] no table rows in {p}")
            return 2
        texts[p] = text
        for name, line in rows:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            status = cells[2] if len(cells) > 2 else ""
            if "已归档" in status:
                archived.add(name)
            else:
                names.add(name)

    con = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    cur = con.cursor()
    excl = [s for s in args.exclude_session if s]
    where = "tool_calls LIKE '%skill_view%'"
    params: list = []
    if excl:
        where += " AND coalesce(session_id,'') NOT IN (%s)" % ",".join("?" for _ in excl)
        params = excl
    calls: dict[str, tuple[str, float]] = {}
    lo = hi = None
    for mid, tcs, ts in cur.execute(
            f"select id, tool_calls, timestamp from messages where {where}", params):
        try:
            blocks = json.loads(tcs)
        except Exception:
            continue
        if isinstance(blocks, dict):
            blocks = [blocks]
        for idx, b in enumerate(blocks or []):
            fn = (b or {}).get("function") or {}
            if fn.get("name") != "skill_view":
                continue
            try:
                a = json.loads(fn.get("arguments") or "{}")
            except Exception:
                continue
            raw = str(a.get("name") or a.get("skill") or "")
            key = str(b.get("call_id") or b.get("id") or f"{mid}:{idx}")
            calls[key] = (raw, float(ts))
            if lo is None or ts < lo:
                lo = ts
            if hi is None or ts > hi:
                hi = ts
    con.close()

    cnt = collections.Counter()
    last: dict[str, str] = {}
    unmapped = collections.Counter()
    for raw, ts in calls.values():
        k = norm(raw, names)
        if not k:
            unmapped[raw] += 1
            continue
        cnt[k] += 1
        d = dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
        if k not in last or d > last[k]:
            last[k] = d

    rng = "无调用"
    if lo is not None and hi is not None:
        rng = (dt.datetime.fromtimestamp(lo).strftime("%Y-%m-%d") + " 至 "
               + dt.datetime.fromtimestamp(hi).strftime("%Y-%m-%d"))
    header = ("使用列的本次重算范围：" + rng
              + "，`state.db` 的 `skill_view`，按唯一 `call_id` 去重"
              + ("，排除本会话" if excl else "") + "；更早调用未计入。")

    changed = 0
    for p, text in texts.items():
        lines = text.splitlines()
        out = []
        replaced = 0
        for line in lines:
            m = ROW_RE.match(line)
            if not m:
                out.append(header if RANGE_RE.match(line) else line)
                continue
            name = m.group(1)
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) != 5:
                out.append(line)
                continue
            if name in archived:
                cells[3], cells[4] = "—", "—"
            else:
                cells[3] = str(cnt.get(name, 0))
                cells[4] = last.get(name, "—")
            newline = "| " + " | ".join(cells) + " |"
            if newline != line:
                replaced += 1
            out.append(newline)
        new_norm = "\n".join(out) + "\n"
        needs_eol_fix = had_crlf and bytes([13, 10]) not in raw_bytes
        if (new_norm == text and not needs_eol_fix) or args.dry_run:
            print(f"{p.name}: no change" if (new_norm == text and not needs_eol_fix) else f"{p.name}: would change")
            continue
        bak = p.with_name(p.name + ".bak-usage-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(p, bak)
        tmp = p.with_name(p.name + ".tmp-usage")
        eol = "\r\n" if had_crlf else "\n"
        tmp.write_text(eol.join(out) + eol, encoding="utf-8", newline="")
        os.replace(tmp, p)
        changed += 1
        print(f"{p.name}: rows changed {replaced}, backup {bak.name}")

    print(f"calls={len(calls)} mapped={sum(cnt.values())} skills={len(cnt)} "
          f"zero={sum(1 for n in names if cnt.get(n, 0) == 0)} range={rng} "
          f"files_updated={changed} unmapped={sum(unmapped.values())}")
    if unmapped:
        for raw, n in unmapped.most_common(10):
            print(f"  unmapped: {raw!r} x{n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
