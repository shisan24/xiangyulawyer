#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""对外发信的受控入口（动作消费状态的第一处真实接线，2026-10-30）。

发信的合法路径应当是这一条：先校验案卷状态与复核证据，再发；发完记 delivered 与真实凭据。
绕开它直接调 himalaya，等于把状态机当摆设——这一步检查是唯一会拦人的地方。

用法：
    python send_checked.py <案卷根> --to 邮箱 [--to 邮箱] \\
        --subject "…" --body-file body.txt [--attach a.pdf ...] [--dry-run]

退出码：
    0  已发送并登记（或 dry-run 校验通过）
    1  被拦下（状态不够／复核证据不全／重复投递）
    2  输入或环境问题（目录、配置、himalaya 不可用）
    3  发送失败（未登记，可修正后重试）
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
try:
    from lawyer_quality_state import file_lock, validate_receipt_for_action
except ImportError:
    from receipt_lock import ReceiptLock as file_lock  # 兜底：不应发生
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

READY_STATES = ("qa_passed", "delivered")
# 只有交付件可外发；ledger 等是校验用内部件，不进外发清单
EXTERNAL_ROLES = {"path", "expected"}


def fail(code, msg):
    print("[BLOCKED] " + msg if code == 1 else "[ERROR] " + msg)
    return code


def art_digest(bound):
    """产物集合指纹：只看「核的是哪几版」，不看正文——用于判定未结投递。"""
    h = hashlib.sha256()
    for a in sorted(bound.get("artifacts") or [], key=lambda x: str(x.get("role"))):
        h.update(("%s:%s" % (a.get("role"), a.get("sha256"))).encode("utf-8"))
    return h.hexdigest()[:16]


def delivery_id(folder, rec, to, subject, body="", att_digests=()):
    """投递指纹：案卷 + 获复核产物 + 收件人 + 主题 + 正文 + 附件。
    正文与附件必须进来，否则「同案卷同产物」下换正文、换附件仍会被当成同一封。"""
    h = hashlib.sha256()
    h.update(str(Path(folder).resolve()).encode("utf-8"))
    bound = rec.get("version_evidence") or {}
    for a in sorted(bound.get("artifacts") or [], key=lambda x: str(x.get("role"))):
        h.update(("%s:%s" % (a.get("role"), a.get("sha256"))).encode("utf-8"))
    h.update((",".join(sorted(x.strip().lower() for x in to)) + "|" + subject.strip()).encode("utf-8"))
    h.update(hashlib.sha256((body or "").encode("utf-8")).hexdigest().encode("utf-8"))
    for d in att_digests:
        h.update(d.encode("utf-8"))
    return h.hexdigest()[:16]


def main(argv=None):
    ap = argparse.ArgumentParser(description="校验后发送并登记 delivered")
    ap.add_argument("folder", help="案卷根（含 _处理回执.json 与 qa 文件）")
    ap.add_argument("--to", action="append", required=True, help="收件人，可重复")
    ap.add_argument("--subject", required=True)
    ap.add_argument("--body-file")
    ap.add_argument("--body", default="")
    ap.add_argument("--attach", action="append", default=[])
    ap.add_argument("--account", default=None, help="himalaya 账号名，缺省用默认")
    ap.add_argument("--dry-run", action="store_true", help="只校验不发送")
    a = ap.parse_args(argv)

    folder = Path(a.folder)
    if not folder.is_dir():
        return fail(2, "目录不存在：%s" % folder)

    rp = folder / "_处理回执.json"
    if not rp.is_file():
        return fail(1, "没有 _处理回执.json：没走门禁与复核，不能对外发信")
    try:
        rec = json.loads(rp.read_text(encoding="utf-8-sig"))
    except Exception as e:
        return fail(2, "回执不可读：%s" % e)

    state = rec.get("state") or ""
    if state not in READY_STATES:
        hint = {"checks_passed": "先补 qa 并用 mark_handled --qa 升到 qa_passed",
                "blocked": "先解阻塞：%s" % (rec.get("blocked_reason") or "见 resume"),
                "declined": "该件已记为不办理"}.get(state, "回执未进状态机")
        return fail(1, "state=%s，%s" % (state or "(空)", hint))

    # 复核证据：对外发送前必须有（与 mark_handled 的 delivered 前置同一套判据）
    try:
        import importlib.util
        from importlib.machinery import SourceFileLoader
        mp = HERE / "mark_handled.py"
        ld = SourceFileLoader("mh_mod", str(mp))
        sp = importlib.util.spec_from_loader("mh_mod", ld)
        mh = importlib.util.module_from_spec(sp)
        ld.exec_module(mh)
        # 回执里存的是相对路径，按案卷根锚定，不按 CWD（2026-10-30 全链路测试第三处同类问题）
        _qa = rec.get("qa") or rec.get("qa_path")
        if _qa:
            _qp = Path(_qa).expanduser()
            _qa = str(_qp if _qp.is_absolute() else folder / _qp)
        else:
            # 历史回执不存 qa 路径：按 qa-YYYYMMDD.md 兜底取最新一份
            _cands = sorted(folder.glob("qa-*.md"), key=lambda x: x.stat().st_mtime, reverse=True)
            _qa = str(_cands[0]) if _cands else None
        ok, miss = mh.qa_evidence_check(_qa)
    except Exception as e:
        return fail(2, "复核证据检查无法执行：%s" % e)
    if not ok:
        return fail(1, "复核证据不全：%s" % "；".join(miss))

    def _action_check(current):
        fresh = validate_receipt_for_action(folder, current)
        qp = current.get('qa_path') or current.get('qa')
        if not qp:
            raise ValueError('再次发送缺复核路径')
        qp = Path(qp)
        if not qp.is_absolute():
            qp = folder/qp
        good, why = mh.qa_binds_artifacts(qp, fresh)
        if not good:
            raise ValueError('复核不覆盖当前材料/成果版本：' + why)
        good, why = mh.qa_evidence_check(qp)
        if not good:
            raise ValueError('独立复核证据不全：' + '；'.join(why))
        recorded = current.get('qa_evidence') or {}
        if recorded.get('sha256') != hashlib.sha256(qp.read_bytes()).hexdigest():
            raise ValueError('复核记录在登记后变化，须重新登记')
        return fresh

    try:
        current_bound = _action_check(rec)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return fail(1, '发送前门禁重验失败：' + str(exc))

    # 发送前重算产物摘要：回执里的摘要只证「复核时是哪一版」，证不了「现在还是那一版」。
    # 不重算就会出现「改了稿照样发」——门禁端会拦，发送端不能成为缺口（2026-10-30 全链路测试暴露）。
    bound = rec.get("version_evidence") or {}
    changed = []
    for art in (bound.get("artifacts") or []):
        ap_ = Path(art.get("path") or "")
        if not ap_.is_absolute():
            ap_ = folder / ap_
        if not ap_.is_file():
            changed.append("%s(缺失)" % art.get("role"))
        elif hashlib.sha256(ap_.read_bytes()).hexdigest() != art.get("sha256"):
            changed.append(str(art.get("role")))
    if changed:
        return fail(1, "产物在复核之后被改动（%s）：旧复核结论已失效，须重跑门禁并重新复核"
                    % "、".join(changed))
    # 空清单等于没有可核对象：缺 version_evidence 或 artifacts 为空时，上面的循环会直接放过
    # 参与门禁 ≠ 可以外发：台账等内部件登记进回执是为了校验，不是给了它外发许可
    # （Codex 第二轮探针 34：--attach ledger.json 被放行）
    authorized = {}
    internal = {}
    for art in (bound.get("artifacts") or []):
        _role = str(art.get("role"))
        _h = str(art.get("sha256"))
        if _role in EXTERNAL_ROLES:
            authorized[_h] = _role
        else:
            internal[_h] = _role
    if not authorized:
        return fail(1, "回执没有获复核的产物清单（version_evidence.artifacts 为空）：无对象可发，不能凭一个状态发信")


    body = a.body
    if a.body_file:
        bf = Path(a.body_file).expanduser()
        if not bf.is_absolute():
            bf = folder / bf
        if not bf.is_file():
            return fail(2, "正文文件不存在：%s" % bf)
        body = bf.read_text(encoding="utf-8")

    msg = EmailMessage()
    msg["From"] = "me"
    msg["To"] = ", ".join(a.to)
    msg["Subject"] = a.subject
    msg.set_content(body or " ")
    att_meta = []
    for at in a.attach:
        ap2 = Path(at).expanduser()
        if not ap2.is_absolute():
            ap2 = folder / ap2
        if not ap2.is_file():
            return fail(2, "附件不存在：%s" % ap2)
        raw = ap2.read_bytes()          # 只读一次：摘要与发送用同一份字节，不给替换留窗口
        dg = hashlib.sha256(raw).hexdigest()
        if dg not in authorized:
            if dg in internal:
                return fail(1, "附件 %s 是内部件（角色 %s），不具外发资格：它参与门禁校验，"
                            "但不能作为交付物发给对方" % (ap2.name, internal[dg]))
            return fail(1, "附件 %s 不在获复核清单内（其摘要 %s… 与回执记录的任何产物都不符）："
                        "核过的与要发的不是同一件，拒发" % (ap2.name, dg[:12]))
        msg.add_attachment(raw, maintype="application", subtype="octet-stream",
                           filename=ap2.name)
        att_meta.append({"name": ap2.name, "sha256": dg, "role": authorized[dg]})

    did = delivery_id(folder, rec, a.to, a.subject, body, [x["sha256"] for x in att_meta])
    body_sha = hashlib.sha256((body or "").encode("utf-8")).hexdigest()

    def _write(rec_obj):
        tmp = rp.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(rec_obj, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, rp)

    # 查重 → 登记尝试 → 发送 → 登记结果，整段独占，避免并发各发一封与崩溃漏记
    try:
        with file_lock(folder / "_处理回执.json.lock"):
            rec = json.loads(rp.read_text(encoding="utf-8-sig"))
            try:
                fresh = _action_check(rec)
                if fresh != current_bound:
                    raise ValueError('回执在发送准备期间变化，请按当前版本重新核对')
            except (OSError, ValueError, TypeError, KeyError) as exc:
                return fail(1, '发送临界区重验失败：' + str(exc))
            _art_dig = art_digest(bound)
            for d in (rec.get("deliveries") or []):
                if d.get("delivery_id") == did:
                    if d.get("status") in (None, "sent"):
                        return fail(1, "重复投递：同内容已于 %s 发过（%s）" % (d.get("at"), did))
                    return fail(1, "上次同内容投递结果不明（%s 已登记尝试但未记成功）："
                                "先到邮箱确认是否已发出，再决定是否重发（%s）" % (d.get("at"), did))
            # 未结尝试不看正文指纹：改一句正文就能拿到新指纹，从而绕过「结果不明先核实」
            # （Codex 第二轮探针 08）。按「同产物 + 同收件人」判定。
            for d in (rec.get("deliveries") or []):
                if d.get("status") == "attempted" and d.get("artifacts_digest") == _art_dig \
                        and set(x.strip().lower() for x in (d.get("to") or [])) == set(x.strip().lower() for x in a.to):
                    return fail(1, "同产物同收件人上次投递结果不明（%s）：先到邮箱确认再发，"
                                "改正文不能绕过（%s）" % (d.get("at"), d.get("delivery_id")))

            if a.dry_run:
                print("[DRY-RUN OK] state=%s，复核证据齐全，delivery_id=%s，%d 个收件人，%d 个附件"
                      % (state, did, len(a.to), len(a.attach)))
                return 0

            him = shutil.which("himalaya") or str(Path.home() / ".local/bin/himalaya")
            if not Path(him).exists():
                return fail(2, "找不到 himalaya")

            now = datetime.now().isoformat(timespec="seconds")
            attempt = {"delivery_id": did, "to": a.to, "subject": a.subject, "at": now,
                       "status": "attempted", "attachments": att_meta, "body_sha256": body_sha,
                       "artifacts_digest": _art_dig}
            rec.setdefault("deliveries", []).append(attempt)
            _write(rec)   # 先落盘再发：崩在发送中途也能看出「可能已发」

            cmd = [him, "message", "send"]
            if a.account:
                cmd += ["--account", a.account]
            proc = subprocess.run(cmd, input=msg.as_bytes(), capture_output=True)
            if proc.returncode != 0:
                attempt["status"] = "failed"
                attempt["error"] = proc.stderr.decode("utf-8", "ignore")[:300]
                # 不动 state：rec 是锁内重读的磁盘最新值，用锁外的旧 state 赋值会覆盖他人写入
                _write(rec)
                return fail(3, "发送失败：%s" % attempt["error"])

            msgid = ""
            for line in proc.stdout.decode("utf-8", "ignore").splitlines():
                if "essage" in line and "id" in line.lower():
                    msgid = line.strip()
            attempt["status"] = "sent"
            attempt["sent_at"] = datetime.now().isoformat(timespec="seconds")
            attempt["evidence"] = msgid or "(himalaya 未回 msgid)"
            _prev_state = rec.get("state")
            rec["state"] = "delivered"
            rec["delivered_by"] = "send_checked"
            rec["delivered_at"] = rec.get("delivered_at") or attempt["sent_at"]
            # 回执契约里的两个字段：真实发送成功后必须同步，否则回读端看到 delivered 却仍判「未对外验证」
            rec["external_delivery_verified"] = True
            rec.setdefault("state_history", []).append(
                {"from": _prev_state, "to": "delivered", "at": attempt["sent_at"],
                 "by": "send_checked", "delivery_id": did})
            _write(rec)
            print("[SENT] delivery_id=%s → %s；回执已记 delivered" % (did, ", ".join(a.to)))
            return 0
    except (RuntimeError, TimeoutError, OSError) as e:
        return fail(1, "案卷被另一进程占用：%s" % e)


if __name__ == "__main__":
    sys.exit(main())
