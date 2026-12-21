# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""公众号只读接续检查：复用现有稿件、渲染件及质控校验，不授权推送。"""
import datetime
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
from pathlib import Path

QC_SCRIPT=Path(r'[本地路径]')
AUTHOR_JOB_ID='215b35692183'


def _parse_dt(value):
    try:
        return datetime.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def authoring_status(day, home=None):
    """只读查当日 09:00 出稿段（job 215b35692183）是否仍在 claimed/running。

    仅作接续段判断“出稿段仍在运行、不要误判今日无稿”的依据；executions.db 不可读时
    返回 available=false、running=false，不阻断原接续逻辑。
    """
    info={'job_id':AUTHOR_JOB_ID,'running':False,'source':'executions.db','available':False,
          'execution_id':None,'status':None,'claimed_at':None,'started_at':None,
          'finished_at':None,'error':None}
    try:
        root=Path(home) if home else Path(os.environ.get('HERMES_HOME') or (Path.home()/'AppData/Local/hermes'))
        db=root/'cron'/'executions.db'
        if not db.is_file():
            info['error']='executions.db 不存在：%s'%db
            return info
        con=sqlite3.connect('file:%s?mode=ro'%db.as_posix(),uri=True,timeout=1.0)
        try:
            rows=con.execute(
                'select id,status,claimed_at,started_at,finished_at,error,scheduled_instant '
                'from executions where job_id=? order by claimed_at desc limit 40',(AUTHOR_JOB_ID,)).fetchall()
        finally:
            con.close()
        info['available']=True
        tz8=datetime.timezone(datetime.timedelta(hours=8))
        same=[]
        for rid,status,claimed,started,finished,error,sched in rows:
            cdt,sdt=_parse_dt(claimed),_parse_dt(sched)
            if ((cdt is not None and cdt.astimezone(tz8).date().isoformat()==day)
                    or (sdt is not None and sdt.astimezone(tz8).date().isoformat()==day)):
                same.append((rid,status,claimed,started,finished,error))
        if same:
            rid,status,claimed,started,finished,error=same[0]
            info.update(execution_id=rid,status=status,claimed_at=claimed,started_at=started,
                        finished_at=finished,error=error)
            if status in ('claimed','running'):
                ref=_parse_dt(started) or _parse_dt(claimed)
                now=datetime.datetime.now(tz8)
                age=(now-ref.astimezone(tz8)).total_seconds() if ref else -1
                # 全局上限 7200s；超过 7200+600s 的 claimed/running 视为残留状态，不当作仍在运行。
                if 0<=age<=7800:
                    info['running']=True
    except (OSError,sqlite3.Error,ValueError) as exc:
        info['error']='%s: %s'%(type(exc).__name__,exc)
    return info


def fingerprint(path):
    p=Path(path)
    try:
        digest=hashlib.sha256()
        with p.open('rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''):digest.update(block)
        return {'path':str(p.resolve()),'exists':True,'sha256':digest.hexdigest()}
    except FileNotFoundError:
        return {'path':str(p.resolve()),'exists':False}


def inspect_resume(day, ops, *, column='daily', draft=None, draft_dir=None,
                   title=None, digest=None, qa_a=None, qa_b=None):
    datetime.date.fromisoformat(day)
    if column not in ('daily','skill'):raise ValueError('未知专栏')
    ops=Path(ops).resolve()
    ledger=ops/('台账' if column=='daily' else '台账-法律skill分享')
    rendered=ledger/day
    candidates=[]
    if draft:
        candidates=[Path(draft).resolve()]
    elif draft_dir:
        root=Path(draft_dir).resolve()
        try:
            with os.scandir(root) as entries:
                all_md=sorted(Path(x.path) for x in entries if x.name.lower().endswith('.md') and x.is_file())
            # 日目录里同时有 文章.md 与渲染生成的 正文.md；有 文章.md 时只认它，避免把生成件当第二稿。
            preferred=[p for p in all_md if p.name=='文章.md']
            candidates=preferred if preferred else all_md
        except FileNotFoundError:
            candidates=[]
    else:
        candidates=[rendered/'文章.md']
    infos=[fingerprint(p) for p in candidates]
    existing=[Path(x['path']) for x in infos if x['exists']]
    files={'html':rendered/'推送内容.html','cover':rendered/'封面.png','preview':rendered/'预览.png'}
    artifacts={k:fingerprint(p) for k,p in files.items()}
    result={'schema':'article-resume-advice/v1','date':day,'column':column,
            'draft_candidates':infos,'artifacts':artifacts,'draft_ready':len(existing)==1,
            'qc_pair_valid':False,'qc_errors':[],'source_recheck_required':True,
            'delivery_verified':False,'push_authorized':False,
            'delivery_check_required':True,'local_delivery_leads':[],
            'meaning':'只读接续线索，不是新状态机、法律审核或发送授权'}
    if len(existing)>1:
        result.update(next_action='resolve_draft_selection',qc_errors=['同日期多份稿件，先查已确认选择，不按mtime挑一份'])
        return result
    if not existing:
        result['next_action']='locate_saved_draft' if any(x['exists'] for x in artifacts.values()) else 'read_prior_run_and_prepare_draft'
    else:
        current=existing[0]
        result['draft']=fingerprint(current)
        if bool(qa_a)!=bool(qa_b):raise ValueError('qa-a/qa-b须同时指定')
        pairs=[]
        if qa_a:pairs=[(Path(qa_a).resolve(),Path(qa_b).resolve())]
        else:
            for parent in dict.fromkeys([current.parent,rendered]):
                a,b=parent/'qc/A.json',parent/'qc/B.json'
                # 单份也要报告，不隐藏另一条候选中的不完整质控。
                if fingerprint(a)['exists'] or fingerprint(b)['exists']:pairs.append((a,b))
        if len(pairs)>1:
            result.update(next_action='resolve_qc_selection',qc_errors=['存在多套回执，须按已确认稿件指定qa-a/qa-b'])
            result['qc_candidates']=[[str(a),str(b)] for a,b in pairs]
            return result
        if not pairs:
            result.update(next_action='resume_review',qc_errors=['缺A/B回执，不把已有稿件当已审定'])
        else:
            a,b=pairs[0]
            a_info,b_info=fingerprint(a),fingerprint(b)
            result['qa_a'],result['qa_b']=a_info,b_info
            if not a_info['exists'] or not b_info['exists']:
                result.update(next_action='resume_review',qc_errors=['A/B回执不齐'])
            elif not all(artifacts[k]['exists'] for k in ('html','cover')):
                result.update(next_action='resume_rendering',qc_errors=['呈现件不齐，不认可旧B回执'])
            else:
                try:
                    ra=json.loads(a.read_text(encoding='utf-8'))
                    if not isinstance(ra,dict):raise ValueError('A回执不是对象')
                    chosen_title=title if title is not None else ra.get('title')
                    chosen_digest=digest if digest is not None else ra.get('digest')
                    if not isinstance(chosen_title,str) or not isinstance(chosen_digest,str):raise ValueError('缺标题摘要')
                    spec=importlib.util.spec_from_file_location('article_resume_qc',QC_SCRIPT)
                    if spec is None or spec.loader is None:raise ValueError('QC校验器不可用')
                    qc=importlib.util.module_from_spec(spec);spec.loader.exec_module(qc)
                    before={k:fingerprint(p) for k,p in {'draft':current,'qa_a':a,'qa_b':b,**files}.items()}
                    errors=qc.validate_pair(str(current),chosen_title,chosen_digest,str(a),str(b),
                                            html=str(files['html']),cover=str(files['cover']),require_presentation=True)
                    after={k:fingerprint(p) for k,p in {'draft':current,'qa_a':a,'qa_b':b,**files}.items()}
                    if before!=after:errors.append('接续核验期间稿件/回执/呈现件变化')
                    result.update(qc_pair_valid=not errors,qc_errors=errors,
                                  title=chosen_title,digest=chosen_digest,
                                  metadata_source='explicit' if title is not None and digest is not None else 'saved_receipt_not_new_confirmation',
                                  next_action='recheck_sources_and_remote_draft' if not errors else 'resume_review')
                except (OSError,ValueError,TypeError,KeyError) as exc:
                    result.update(next_action='resume_review',qc_errors=['回执无法验证：'+str(exc)])
    if result.get('next_action') in ('resume_review', 'resume_rendering'):
        steps = []
        draft_path = result['draft']['path']
        missing_presentation = not all(artifacts[k]['exists'] for k in ('html', 'cover'))
        qc_spec = importlib.util.spec_from_file_location('article_resume_steps', QC_SCRIPT)
        qc = importlib.util.module_from_spec(qc_spec)
        qc_spec.loader.exec_module(qc)
        a_info, b_info = result.get('qa_a', {}), result.get('qa_b', {})
        saved = {}
        for kind, info in ((qc.KIND_A, a_info), (qc.KIND_B, b_info)):
            if info.get('exists'):
                try:
                    saved[kind] = qc.load(info['path'])
                except (OSError, ValueError):
                    pass
        metadata = saved.get(qc.KIND_A) or saved.get(qc.KIND_B) or {}
        metadata = metadata if isinstance(metadata, dict) else {}
        chosen_title = title if title is not None else metadata.get('title')
        chosen_digest = digest if digest is not None else metadata.get('digest')

        def valid(kind):
            receipt = saved.get(kind)
            return (isinstance(receipt, dict) and isinstance(chosen_title, str)
                    and isinstance(chosen_digest, str)
                    and not qc.validate_one(receipt, draft_path, chosen_title, chosen_digest, kind,
                                            html=str(files['html']), cover=str(files['cover']),
                                            require_presentation=True)[0])

        a_valid = valid(qc.KIND_A)
        if not a_valid:
            steps.append('review_a')
        if missing_presentation:
            steps.append('render')
        if missing_presentation or not valid(qc.KIND_B) or not steps:
            steps.append('review_b')
        result['remaining_steps'] = steps
    # 只将日期完全匹配的记录作为查远端的线索，不因本地台账就认为成功或重复推送。
    log=ledger/'已发.md'
    try:
        lines=log.read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:lines=[]
    result['local_delivery_leads']=[line for line in lines if re.search(r'(?<!\d)'+re.escape(day)+r'(?!\d)',line)]
    ok_lines=[]
    for line in lines:
        s=line.strip()
        if not s.startswith('- '):continue
        cells=[c.strip() for c in s[2:].split('|')]
        if len(cells)>=4 and cells[0]==day and cells[3].lower().startswith('ok'):
            ok_lines.append(s)
    # 本地台账已 ok 是“不重复推送”的机械依据；仍不据此声称远端草稿已核或已公开发表。
    result['already_delivered']=bool(ok_lines)
    result['already_delivered_lines']=ok_lines
    result['authoring_job_status']=authoring_status(day)
    result['authoring_in_progress']=result['authoring_job_status']['running']
    result['delivery_check_required']=True
    return result
