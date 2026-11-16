#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""版本绑定回执；completed必须提供当前通过的门禁记录。

不发送客户，不把旧回执当新版本验收。partial只写断点，不表示完成。
非零表示未登记，必须保留失败。--preview只读，不改任何回执或状态。

状态机（v2.1，与旧字段并存，不改变调用方语义）：
    partial            -> blocked（blocked_reason=resume）
    declined           -> declined
    completed + gate   -> checks_passed（仅非复杂档；复杂档须有效 --qa）
    ... + --qa         -> qa_passed（绑定同版，明确通过，并具独立执行证据）
    ... + --delivered-evidence -> delivered（须先 qa_passed）
旧字段 status/stage 原样保留，cron 侧无需改动。
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lawyer_quality_state import atomic_json, file_lock, validate_gate
from qa_receipt_policy import build_qa_template, independence_problems, resolve_review_tier

CN_TZ = timezone(timedelta(hours=8))


try:
    from receipt_lock import ReceiptLock
except ImportError:  # 直接运行脚本时，脚本目录即 sys.path 首位
    import sys as _s, os as _o
    _s.path.insert(0, _o.path.dirname(_o.path.abspath(__file__)))
    from receipt_lock import ReceiptLock

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


NEGATIVE_QA = re.compile(r"未通过|不通过|未复核|未闭环|未解决|未完成|不合格")


def qa_negative_line(text):
    """找出表示未通过的结论行。

    清零只认两种完整形态：「未通过：无」这类尾巴直接结束，或「0 项未通过」之后别无内容。
    零计数后面还挂着说明（如「0 项未通过：无效批注锚点」）仍算未通过——只看前面的零计数
    会把真实缺陷放行（2026-10-24 复核 2 指出）。
    """
    for line in text.splitlines():
        for m in NEGATIVE_QA.finditer(line):
            head = line[:m.start()].rstrip()
            tail = line[m.end():]
            zero_count = re.search(r"(?:^|[\s（(：:，,、])(?:0|零)\s*[项个条处]\s*$", head)
            if zero_count:
                if re.fullmatch(r"[\s：:，,、]*(无|0|零|none|None)?[。；;，,]?\s*", tail):
                    continue
                return line.strip()[:80]
            if re.fullmatch(r"[\s：:，,、]*(无|0|零|none|None)[。；;，,]?\s*", tail):
                continue
            return line.strip()[:80]
    return None


def qa_has_conclusion(text):
    """按行判定是否有明确的通过结论。

    全文短语命中会把「全部通过后再交付」（前置条件）和「并非全部通过」（否定）
    当成通过，也会把「结论：通过」「复核通过」漏掉（2026-10-25 复核 3 指出）。

    顺序：先认清零形态（「未通过：无」「0 项未通过」），它们本身含「未通过」，
    不能被下面的否定预筛拦掉；再对通过形态排除否定与条件句。
    """
    cleared = (
        r"未通过[\s：:，,]*[无零0][。；;]?",
        r"(?:0|零)\s*[项个条处]\s*未通过[。；;]?",
    )
    passed = (
        r"(?:复核|核验|检查|审查)?结论[\s：:]*通过[。；;]?",
        r"(?:复核|核验|检查|审查)(?:结论)?[\s：:]*通过[。；;]?",
        r"(?:全部|均已|均)?通过[。；;]?",
    )
    for line in text.splitlines():
        s = line.strip().strip("*-\u00b7# ").strip()
        if not s:
            continue
        if any(re.fullmatch(pat, s) for pat in cleared):
            return True
        if re.search(r"并非|不是|尚未|不通过|待|后再|仍需|未完成|无法", s):
            continue
        if any(re.fullmatch(pat, s) for pat in passed):
            return True
    return False


def qa_binds_artifacts(qa_path, bound):
    """qa 文件必须绑定三件套哈希、含明确通过结论，且不得含未通过的结论。

    只有哈希、没有明确结论的 qa 不得升级为 qa_passed：形式齐全不等于实质复核
    （2026-10-24 复核 2 指出）。
    """
    if not qa_path or not Path(qa_path).exists():
        return False, "qa 文件不存在"
    text = Path(qa_path).read_text(encoding="utf-8", errors="replace")
    if bound.get('profile') == 'contract_review':
        if Path(qa_path).resolve() != Path(bound.get('qa_path') or '').resolve() or sha256_file(qa_path) != bound.get('qa_sha256'):
            return False, '纯审查复核不是本次门禁实际核验的同版记录'
    missing = [a["role"] for a in bound["artifacts"] if a["sha256"][:12] not in text]
    if bound.get('material_binding_verified'):
        mb = bound.get('material_binding') or {}
        if not mb.get('material_snapshot_sha256') or mb['material_snapshot_sha256'][:12] not in text:
            missing.append('materials')
        if bound.get('source_sha256') and bound['source_sha256'][:12] not in text:
            missing.append('source')
    if missing:
        return False, "qa 文件未包含以下哈希：%s" % ",".join(missing)
    bad = qa_negative_line(text)
    if bad:
        return False, "qa 文件含未通过结论，不得升 qa_passed：%s" % bad
    if not qa_has_conclusion(text):
        return False, "qa 文件没有明确的通过结论（只有哈希不足以升级 qa_passed）"
    return True, ""


def qa_evidence_check(qa_path):
    """对外交付前的三项最低证据（2026-10-30 加）。

    qa_binds_artifacts 只证「核的是同一版」；这三项证「谁核的、有没有独立执行、致命项关了没有」。
    新登记 qa_passed 即启用；历史回执不批量重写。
    """
    if not qa_path or not Path(qa_path).exists():
        return False, ["qa 文件不存在"]
    text = Path(qa_path).read_text(encoding="utf-8", errors="replace")
    missing = []
    # 冒号后必须有实质内容：只留「独立执行记录：」这个标签、后面空着，等于没记录（2026-10-30 Codex 审查指出）
    # 只认同一行内的内容：用 [^\n] 而不是 \s，否则「标签+空行」会匹配到下一行正文而误判为已填
    if not re.search(r"复核方[：:][^\n]*?(模型|独立上下文)", text):
        missing.append("复核方身份（模型／独立上下文）")
    if not re.search(r"独立执行记录[：:][ \t]*[^\s][^\n]{3,}", text):
        missing.append("独立执行记录（会话 ID 或调用凭据，不能留空）")
    if re.search(r"🔴[^\n]*仍存在", text):
        missing.append("仍有 🔴 致命项未关闭")
    missing.extend(independence_problems(text))
    return (not missing), missing


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", help="邮件附件目录")
    ap.add_argument("--status", default="completed", choices=["completed", "declined", "partial"])
    ap.add_argument("--note", default="", help="本机交付摘要或未完步骤；登记时必填；不能代表对外发送")
    ap.add_argument("--qa-template", type=Path, help="仅生成待填写的复核骨架，不登记、不覆盖；可先于门禁生成")
    ap.add_argument("--tier", choices=['light', 'standard', 'complex'], help="办理档位；正式合同未分档默认 complex")
    ap.add_argument("--tier-reason", default="", help="显式轻档/普通档的范围理由；不能降低已记复杂档")
    ap.add_argument("--gate", type=Path, help="completed必须指定当前门禁JSON")
    ap.add_argument("--resume", default="", help="partial的下一步与断点")
    ap.add_argument("--qa", type=Path, help="复核记录；提供且哈希对得上才升到 qa_passed")
    ap.add_argument("--delivered-evidence", type=Path, help="对外发送凭据；提供才升到 delivered")
    ap.add_argument("--decision-basis", help="declined 的依据，格式「对象|理由」；明确不办理不能只凭一个状态关闭")
    ap.add_argument("--preview", action="store_true")
    a = ap.parse_args(argv)
    folder = Path(a.folder).expanduser().resolve()
    # 相对路径按案卷根锚定，不按当前工作目录（2026-10-30 全链路测试：CWD 不同则误报「文件不存在」）
    def _anchor(v):
        if not v:
            return v
        pp = Path(v).expanduser()
        return str(pp if pp.is_absolute() else folder / pp)
    a.gate = _anchor(a.gate)
    a.qa = _anchor(a.qa)
    a.delivered_evidence = _anchor(a.delivered_evidence)
    try:
        if not folder.is_dir():raise ValueError(f"目录不存在：{folder}")
        if a.qa_template:
            if a.qa or a.delivered_evidence or a.status != 'completed' or a.resume or a.decision_basis:
                raise ValueError('--qa-template 仅生成骨架，不可与登记/发送参数混用')
            target = Path(_anchor(a.qa_template)).resolve()
            if not target.is_relative_to(folder) or target.suffix.lower() != '.md':
                raise ValueError('复核骨架须为本案目录内的 .md 文件')
            if target.exists():
                raise ValueError('复核骨架目标已存在，不覆盖：' + str(target))
            text = build_qa_template(folder, a.gate)
            if a.preview:
                print(text)
                return 0
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('x', encoding='utf-8', newline='\n') as f:
                f.write(text)
            print('OK 仅生成待复核骨架，未派发、未登记：' + str(target))
            return 0
        if not a.note.strip():raise ValueError('登记必须提供非空 --note')
        if a.status != 'completed' and (a.qa or a.delivered_evidence):
            raise ValueError('partial/declined 不接受复核升级或发送凭据')
        if a.status=="completed" and not a.gate:raise ValueError("completed必须提供--gate；不得仅凭生成文件记完成")
        if a.status=="partial" and not a.resume:raise ValueError("partial必须提供--resume，保留可接续断点")
        if a.status=="declined":
            if not a.decision_basis or "|" not in a.decision_basis:
                raise ValueError("declined 必须提供 --decision-basis '对象|理由'：明确不办理也要留依据，不能只写一个状态")
            _obj, _, _reason = a.decision_basis.partition("|")
            if not _obj.strip() or not _reason.strip():
                # 只查有没有竖线会让「|理由」「对象|」通过写入端，
                # 回读却判 declined_unverified（2026-10-25 复核 3）。
                raise ValueError("--decision-basis 的对象与理由都不能为空")
        bound=validate_gate(a.gate,folder,register=True) if a.status=="completed" else None
        if bound:
            want=set(bound.get('required_roles') or ())
            got={x['role'] for x in bound['artifacts']}
            if got!=want:
                raise ValueError("完成回执绑定的产物与 profile=%s 要求不符（应含 %s，实得 %s）"
                                 % (bound.get('profile'),','.join(sorted(want)),','.join(sorted(got))))

        review_tier = resolve_review_tier(folder, bound, a.tier, a.tier_reason) if bound else None
        if review_tier == 'complex' and not a.qa:
            raise ValueError('复杂件缺独立复核 --qa，拒绝登记 completed；保留原回执，可用 partial 写断点')
        # 状态机
        if a.status == "partial":
            state, blocked_reason = "blocked", a.resume
        elif a.status == "declined":
            state, blocked_reason = "declined", ""
        else:
            state, blocked_reason = "checks_passed", ""
            if a.qa:
                ok, why = qa_binds_artifacts(a.qa, bound)
                if not ok:
                    raise ValueError("qa 记录未绑定同版产物：%s" % why)
                ok_evidence, missing_evidence = qa_evidence_check(a.qa)
                if not ok_evidence:
                    raise ValueError('独立复核证据不全：' + '；'.join(missing_evidence))
                state = "qa_passed"
            if a.delivered_evidence:
                if state != "qa_passed":
                    raise ValueError("delivered 之前必须先到 qa_passed（提供 --qa）")
                ok2, miss2 = qa_evidence_check(a.qa)
                if not ok2:
                    raise ValueError("对外交付前复核证据不全：%s" % "；".join(miss2))
                if not Path(a.delivered_evidence).exists():
                    raise ValueError("发送凭据不存在：%s" % a.delivered_evidence)
                state = "delivered"

        _prev={}
        _rp=folder/"_处理回执.json"
        if _rp.is_file():
            try:
                _prev=json.loads(_rp.read_text(encoding="utf-8-sig"))
            except Exception:
                _prev={}
        rec={"schema":"mail-handled/v2", "handled_at":datetime.now(CN_TZ).isoformat(timespec="seconds"),
             "status":a.status,"note":a.note,"by":"hermes-cron","resume":a.resume,
             "version_evidence":bound,"stage":"local_delivered" if bound else "in_progress",
             "external_delivery_verified": state == "delivered",
             "state": state, "blocked_reason": blocked_reason}
        if review_tier:
            rec['review_tier'] = review_tier
            rec['review_tier_reason'] = a.tier_reason.strip() or '依门禁/台账/既有回执或正式合同默认档位'
        elif a.tier:
            rec['review_tier'] = a.tier
        if a.qa:
            # 记下复核记录位置，供发送端与回读端直接取用（2026-10-30：此前回执不存 qa 路径，发送端无从校验）
            rec["qa_path"] = a.qa
        # 投递历史必须跨重建保留：否则重跑一次登记就把 deliveries 清空，防重完全失效（Codex 审查第 3 条）
        if _prev.get("deliveries"):
            rec["deliveries"] = _prev["deliveries"]
        if _prev.get("delivered_at"):
            rec["delivered_at"] = _prev["delivered_at"]
        if _prev.get("delivered_by"):
            rec["delivered_by"] = _prev["delivered_by"]
        if bound:
            # 只有走过 register=True 的完整门禁校验才写这个标记；
            # 回读端据此区分「当前完成」与「历史记录」（复核 2 的 Q2）。
            rec["full_gate_binding"] = True
        if a.status == "declined":
            obj, _, reason = a.decision_basis.partition("|")
            rec["decision_basis"] = {"object": obj.strip(), "reason": reason.strip()}
        if a.qa:
            rec["qa_evidence"] = {"path": str(Path(a.qa).resolve()), "sha256": sha256_file(a.qa)}
        if a.delivered_evidence:
            rec["delivery_evidence"] = {"path": str(Path(a.delivered_evidence).resolve()),
                                        "sha256": sha256_file(a.delivered_evidence)}
        if a.preview:print(json.dumps(rec,ensure_ascii=False,indent=2));return 0
        p=folder/"_处理回执.json"
        # 与 send_checked 共用同一把锁（同一路径、同为 OS 级）：两把不同的锁等于没有互斥
        # Codex 第二轮探针 24/27 的根因就是此处用 .handled.lock、发送端用 _处理回执.json.lock
        with file_lock(folder/"_处理回执.json.lock"):
            if bound:
                fresh = validate_gate(a.gate, folder, register=True)
                if fresh != bound:
                    raise ValueError('登记临界区发现门禁/材料/产物变化，保留旧回执')
                if resolve_review_tier(folder, fresh, a.tier, a.tier_reason) != review_tier:
                    raise ValueError('登记临界区办理档位变化，保留旧回执')
                if a.qa:
                    ok, why = qa_binds_artifacts(a.qa, fresh)
                    if not ok:
                        raise ValueError('登记临界区复核失效：' + why)
                    if sha256_file(a.qa) != rec['qa_evidence']['sha256']:
                        raise ValueError('复核记录在等待登记锁时变化，保留旧回执')
                    ok, missing = qa_evidence_check(a.qa)
                    if not ok:
                        raise ValueError('登记临界区独立复核证据不全：' + '；'.join(missing))
                if a.delivered_evidence:
                    ok, missing = qa_evidence_check(a.qa)
                    if not ok:
                        raise ValueError('登记临界区独立复核证据不全：' + '；'.join(missing))
                    if sha256_file(a.delivered_evidence) != rec['delivery_evidence']['sha256']:
                        raise ValueError('发送凭据在等待登记锁时变化，拒绝升级 delivered')
            if p.exists():
                old=p.read_bytes()
                history=folder/"_回执历史";history.mkdir(exist_ok=True)
                from time import time_ns
                (history/f"处理回执-{time_ns()}.json").write_bytes(old)
                prev = {}
                try:
                    prev = json.loads(old.decode("utf-8-sig"))
                    hist = list(prev.get("state_history") or [])
                    if prev.get('review_tier') == 'complex':
                        rec['review_tier'] = 'complex'
                        rec['review_tier_reason'] = prev.get('review_tier_reason') or '保留既有复杂档，不以中断或不办理降级'
                except Exception:
                    hist = []
                hist.append({"state": prev.get("state") or prev.get("status") or "unknown",
                             "at": prev.get("handled_at", ""), "note": prev.get("note", "")[:120]})
                rec["state_history"] = hist[-20:]
                # 用锁内最新记录保留外发历史，不能采用锁外陈旧副本。
                for key in ('deliveries', 'delivered_at', 'delivered_by'):
                    if prev.get(key):
                        rec[key] = prev[key]
            atomic_json(p,rec)
        print(f"OK 本机处理回执已写，未对外发送：{p}（state={rec['state']}）");return 0
    except (OSError,ValueError,TypeError) as exc:
        print(f"处理回执未登记：{exc}",file=sys.stderr);return 2

if __name__=="__main__":sys.exit(main())
