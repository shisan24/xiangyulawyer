# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""从每日提要 markdown 生成 digest-panel/1 JSON。

背景（2026-11-04）：提要任务原来被要求「正文写五节 + 另写一份 JSON」，两件事挤在一轮里，
prompt 涨到 金额 字，模型容易顾此失彼。现改为：提要任务只写 markdown，结构化由本脚本
从正文生成——格式不再靠模型自觉，也不占它的注意力。

用法：
    python -B digest_md_to_json.py                # 取当天最新的提要为文件
    python -B digest_md_to_json.py --date 2026-11-05
    python -B digest_md_to_json.py --file <某份 cron 输出.md> [--date 2026-11-05]
        （--file 未传 --date 时从正文标题解析日期；标题也没有日期则拒绝生成）

退出码：0 已生成或无需生成；1 找不到正文/解析为空（面板会回退解析 md）。
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path

HERMES_HOME = Path(os.environ.get("HERMES_HOME") or r"[本地路径]")
PLUGIN_FILE = HERMES_HOME / "plugins" / "digest-board" / "dashboard" / "plugin_api.py"
OUT_DIR = Path(r"[本地路径]")
SCHEMA = "digest-panel/1"

KIND_OF_CATEGORY = {
    "时限": "时限",
    "待决策": "待决",
    "进行中": "进行中",
    "已完成": "已完成",
    "系统": "系统",
    "其他": "其他",
    "新增": "待决",
}

# 分节词表（新旧模板合并）：用于识别残缺稿。正常提要 5 节、几十条；
# 截断稿通常只剩一个分节或全部条目挤在一个分节里。
KNOWN_SECTIONS = (
    "时限", "承诺", "在等", "进行中", "冲突", "新增", "已结清", "已完成",
    "系统账", "系统", "持续未变", "来源", "建议", "覆盖", "待你定", "待办", "待决",
)
SECTION_HEAD_RE = re.compile(r"^#{2,4}\s*(.+)$")
TITLE_DATE_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
TITLE_DATE_CN = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")


def _items_hash(items: list[dict]) -> str:
    """条目内容摘要：用于判断「同条数但内容已变更」，不再只比条数。"""
    payload = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _title_date(body: str):
    """从提要正文标题解析日期（ISO 或中文年月日）；解析不出返回 None。"""
    for line in str(body or "").splitlines()[:8]:
        s = line.strip()
        if not s.startswith("#"):
            continue
        for pattern in (TITLE_DATE_ISO, TITLE_DATE_CN):
            m = pattern.search(s)
            if m:
                try:
                    return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                except ValueError:
                    return None
    return None


def _structure_problem(body: str, parsed: list[dict]) -> str:
    """写入前校验必备分节与条目分布；返回问题说明，空串＝通过。"""
    headings = []
    for line in str(body or "").splitlines():
        m = SECTION_HEAD_RE.match(line.strip())
        if not m:
            continue
        name = m.group(1).strip().strip("【】[]").strip()
        if name and "待办提要" not in name:
            headings.append(name)
    known = sorted({h for h in headings if any(k in h for k in KNOWN_SECTIONS)})
    if len(known) < 2:
        return f"仅识别到 {len(known)} 个已知分节（{ '、'.join(known) or '无' }）"
    item_sections = {str(it.get("section") or "") for it in parsed if str(it.get("section") or "")}
    if len(item_sections) < 2:
        return f"条目仅分布在 {len(item_sections)} 个分节（疑似截断）"
    return ""


def load_plugin():
    os.environ.setdefault("HERMES_HOME", str(HERMES_HOME))
    spec = importlib.util.spec_from_file_location("_digest_board_api", PLUGIN_FILE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_digest_board_api"] = mod
    spec.loader.exec_module(mod)
    return mod


def build_items(P, body: str, today, parsed=None) -> list[dict]:
    items: list[dict] = []
    for it in (P._parse_items(body) if parsed is None else parsed):
        text = it["text"]
        title, detail = P._split_item(text)
        category = P._category(it["section"], text) or "其他"
        kind = KIND_OF_CATEGORY.get(category, "待决")
        due = ""
        if category == "时限":
            due, _ = P._due_of(text, today)
        items.append({
            "subject": P._subject_of(text) or "",
            "title": title,
            "detail": detail[:400],
            "kind": kind,
            "due_date": due or "",
        })
    return items


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="", help="日期 YYYY-MM-DD，默认取最新一份提要")
    ap.add_argument("--file", default="", help="直接指定 cron 输出文件")
    ap.add_argument("--force", action="store_true", help="已有 JSON 也覆盖")
    args = ap.parse_args(argv)

    P = load_plugin()
    today = datetime.now().astimezone().date()

    if args.file:
        raw = Path(args.file).read_text(encoding="utf-8", errors="replace")
        body = P._extract_digest(raw)
        if not body:
            print("提要正文为空，未生成")
            return 1
        if args.date:
            date_s = args.date
        else:
            title_day = _title_date(body)
            if title_day is None:
                print("--file 无法从正文标题解析日期，请用 --date YYYY-MM-DD 指定；未生成")
                return 1
            date_s = title_day.isoformat()
    else:
        days = P._load_days()
        if not days:
            print("没有找到提要输出，未生成")
            return 1
        day = days[0]
        date_s = args.date or day["date"]
        body = next((d["body"] for d in days if d["date"] == date_s), "")
        if args.date and not body:
            print(f"{date_s} 没有提要正文（当天可能运行失败），未生成")
            return 1

    if not body:
        print("提要正文为空，未生成")
        return 1

    try:
        ref_day = date.fromisoformat(date_s)
    except ValueError:
        print(f"日期格式无效：{date_s}（需 YYYY-MM-DD），未生成")
        return 1

    parsed = P._parse_items(body)
    if not parsed:
        print("解析出 0 条，未生成")
        return 1
    problem = _structure_problem(body, parsed)
    if problem:
        print(f"提要结构不完整（{problem}），未生成")
        return 1
    items = build_items(P, body, ref_day, parsed)
    if not items:
        print("解析出 0 条，未生成")
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{date_s}.json"
    new_hash = _items_hash(items)
    prev = None
    prev_items: list = []
    if out.exists():
        try:
            loaded = json.loads(out.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                prev = loaded
                if isinstance(loaded.get("items"), list):
                    prev_items = loaded["items"]
        except (OSError, ValueError):
            prev = None
    if prev is not None and not args.force:
        if _items_hash(prev_items) == new_hash:
            print(f"{out.name} 已存在且内容一致（{len(items)} 条），跳过")
            return 0
        if len(items) < len(prev_items):
            old_date = str(prev.get("date") or date_s)
            old_gen = str(prev.get("generated_at") or "未知")
            print(f"疑似残缺稿：解析出 {len(items)} 条，少于现有 {out.name} 的 {len(prev_items)} 条；"
                  f"保留旧版（date={old_date}，generated_at={old_gen}），未覆盖。如确为精简稿请加 --force。")
            return 1

    doc = {"schema": SCHEMA, "date": date_s, "items": items,
           "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
           "source": "digest_md_to_json.py（从提要为正文解析，非模型手写）"}
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")

    kinds: dict = {}
    for it in items:
        kinds[it["kind"]] = kinds.get(it["kind"], 0) + 1
    changed = prev is not None and _items_hash(prev_items) != new_hash
    suffix = f"（内容有变更，旧版 {len(prev_items)} 条）" if changed else ""
    print(f"{out} 已生成：{len(items)} 条 {kinds}{suffix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
