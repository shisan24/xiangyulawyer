# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""从每日提要 markdown 生成 digest-panel/1 JSON。

背景（2026-11-04）：提要任务原来被要求「正文写五节 + 另写一份 JSON」，两件事挤在一轮里，
prompt 涨到 金额 字，模型容易顾此失彼。现改为：提要任务只写 markdown，结构化由本脚本
从正文生成——格式不再靠模型自觉，也不占它的注意力。

用法：
    python -B digest_md_to_json.py                # 取当天最新的提要为文件
    python -B digest_md_to_json.py --date 2026-11-05
    python -B digest_md_to_json.py --file <某份 cron 输出.md> --date 2026-11-05

退出码：0 已生成或无需生成；1 找不到正文/解析为空（面板会回退解析 md）。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from datetime import datetime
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


def load_plugin():
    os.environ.setdefault("HERMES_HOME", str(HERMES_HOME))
    spec = importlib.util.spec_from_file_location("_digest_board_api", PLUGIN_FILE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_digest_board_api"] = mod
    spec.loader.exec_module(mod)
    return mod


def build_items(P, body: str, today) -> list[dict]:
    items: list[dict] = []
    for it in P._parse_items(body):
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
        date_s = args.date or today.isoformat()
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

    items = build_items(P, body, today)
    if not items:
        print("解析出 0 条，未生成")
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{date_s}.json"
    if out.exists() and not args.force:
        try:
            prev = json.loads(out.read_text(encoding="utf-8"))
            if len(prev.get("items") or []) == len(items):
                print(f"{out.name} 已存在且条数一致（{len(items)}），跳过")
                return 0
        except (OSError, ValueError):
            pass

    doc = {"schema": SCHEMA, "date": date_s, "items": items,
           "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
           "source": "digest_md_to_json.py（从提要为正文解析，非模型手写）"}
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")

    kinds: dict = {}
    for it in items:
        kinds[it["kind"]] = kinds.get(it["kind"], 0) + 1
    print(f"{out} 已生成：{len(items)} 条 {kinds}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
