# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""Evidence-bound shared cron work state. Runtime data is on D, not in memory.

This module verifies provenance and version identity, not legal merits. An
omitted item stays unresolved. A local receipt is not customer acceptance or
external delivery. All read/parse errors remain errors.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import uuid

TZ=timezone(timedelta(hours=8))
DATA_DIR=Path(os.environ.get('LAWYER_QUALITY_DIR','[本地路径]'))
ITEMS_FILE=DATA_DIR/'work-items.json'
STATUSES={'pending','in_progress','waiting','conflict','completed','cancelled'}
CLOSING_EVIDENCE={'delivery_message','user_confirmation','receipt'}
ARCHIVE_FILE=DATA_DIR/'work-items-archive.json'
ARCHIVE_DAYS=60        # 已完成超过这么多天移出主文件（近期保留，当"已办记忆"用）
CANCEL_DAYS=30         # 取消的更快清掉，它不需要当记忆
ACTIVE_FILE=DATA_DIR/'work-items-active.json'


def write_active_view(data, *, keep_days=30):
    """生成提要读取用的精简视图：只留未结 + 近 30 天已结，去掉 history/evidence。

    2026-11-04：work-items.json 已 434 KB（96 条、history 196 条），提要 cron 每轮整份读入，
    光输入就压掉大量上下文，正文质量随之下降。这里另写一份 work-items-active.json 给 cron 读，
    完整状态仍留在 work-items.json 供核查与追溯。
    """
    cutoff=(datetime.now(TZ)-timedelta(days=keep_days)).isoformat()
    out={}
    for k,it in data['items'].items():
        st=str(it.get('status'))
        if st in ('completed','cancelled'):
            ts=str(it.get('completed_at') or it.get('updated_at') or '')
            if ts and ts<cutoff:continue
        row={x:it.get(x) for x in ('id','title','status','next_step','updated_at','completed_at',
                                   'case_id','item_key','evidence_version') if it.get(x) is not None}
        out[k]=row
    doc={'schema':'cron-work-items-active/v1','revision':data.get('revision'),
         'items':out,'updated_at':stamp(),
         'note':'提要读取用的精简视图：只含未结与近 30 天已结，不含 history/evidence；case_id=案、item_key=事项、evidence_version=证据版；完整状态见 work-items.json'}
    atomic_json(ACTIVE_FILE,doc)
    return len(out)


def archive_closed(data, *, days=ARCHIVE_DAYS, cancel_days=CANCEL_DAYS):
    """把已结超过 N 天的条目移出主文件，主文件只留近期与未结。

    2026-11-04：用户要求"做完的不要再显示"。已结条目不能立刻删——它是提要判断
    "这件事办过了、别再提"的依据；到期后移入 work-items-archive.json，日后追溯仍可查。
    """
    cut=(datetime.now(TZ)-timedelta(days=days)).isoformat()
    cut_c=(datetime.now(TZ)-timedelta(days=cancel_days)).isoformat()
    moved={}
    for k in list(data['items']):
        it=data['items'][k]
        st=str(it.get('status'))
        if st not in ('completed','cancelled'):continue
        ts=str(it.get('completed_at') or it.get('updated_at') or '')
        if not ts:continue
        if ts<(cut_c if st=='cancelled' else cut):moved[k]=data['items'].pop(k)
    if moved:
        arc=read_object(ARCHIVE_FILE,missing={'schema':'cron-work-items-archive/v1','revision':0,'items':{}})
        arc['items'].update(moved)
        arc['revision']=int(arc.get('revision',0))+1
        arc['updated_at']=stamp()
        atomic_json(ARCHIVE_FILE,arc)
    return len(moved)


def stamp():return datetime.now(TZ).isoformat(timespec='seconds')

def read_object(path, *, missing=None):
    try:data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        if missing is not None:return missing
        raise
    if not isinstance(data,dict):raise ValueError(f'JSON object required: {path}')
    return data


def _material_gate_path():
    """从本机活动宿主定位检查器，不接受凭据自报脚本路径。"""
    return Path(__file__).resolve().parent.parent/'lawyer-os/scripts/material_read_gate_check.py'


def validate_material_evidence(evidence_path, *, scope_dir, table_path):
    """共享阅读凭据验证入口；登记/续办/发送调用方须显式指定预期范围。

    此函数只检查来源、范围和字节版本，不宣称材料已被理解或法律判断正确。
    每次读取现役检查器，避免长期进程沿用升级前的内存副本。
    """
    import importlib.util
    gate_path = _material_gate_path()
    spec = importlib.util.spec_from_file_location('hermes_material_gate_evidence', gate_path)
    if spec is None or spec.loader is None:
        raise ValueError('材料检查器无法加载')
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        return module.validate_material_evidence(evidence_path, scope_dir=scope_dir, table_path=table_path)
    except (OSError, ValueError, AttributeError) as exc:
        raise ValueError('材料凭据验证失败：' + str(exc)) from exc


@contextmanager
def file_lock(path, timeout=15):
    """OS-owned lock; a process exit releases it. No stale-file deletion."""
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    f=open(path,'a+b')
    if f.seek(0,2)==0:f.write(b'0');f.flush()
    deadline=time.monotonic()+timeout
    try:
        while True:
            f.seek(0)
            try:
                if os.name=='nt':
                    import msvcrt
                    msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except (OSError,BlockingIOError):
                if time.monotonic()>=deadline:raise TimeoutError(f'State writer busy: {path}')
                time.sleep(0.05)
        try:yield
        finally:
            f.seek(0)
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
            else:
                import fcntl
                fcntl.flock(f.fileno(),fcntl.LOCK_UN)
    finally:f.close()


def atomic_json(path, data, retries=4):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(f'{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp')
    try:
        with tmp.open('x',encoding='utf-8',newline='\n') as f:
            json.dump(data,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
        for n in range(retries+1):
            try:os.replace(tmp,path);break
            except PermissionError:
                if n==retries:raise
                time.sleep(0.05*(n+1))
    finally:
        if tmp.exists():tmp.unlink()


def verify_evidence(evidence, home=None):
    if not isinstance(evidence,dict) or not evidence.get('quote'):raise ValueError('Evidence quote required')
    if evidence.get('path'):
        p=Path(evidence['path'])
        if p.name.lower() in {'.env','auth.json','config.yaml'}:raise ValueError('Credential/config file is not work evidence')
        content=p.read_text(encoding='utf-8-sig')
    elif evidence.get('session_id') and evidence.get('message_id'):
        home=Path(home or os.environ['HERMES_HOME'])
        with sqlite3.connect((home/'state.db').resolve().as_uri()+'?mode=ro',uri=True,timeout=5) as db:
            row=db.execute('SELECT content FROM messages WHERE id=? AND session_id=?',(evidence['message_id'],evidence['session_id'])).fetchone()
        if row is None:raise ValueError('Evidence message not found in exact session')
        content=str(row[0] or '')
    else:raise ValueError('Evidence needs exact path or session/message IDs')
    if str(evidence['quote']) not in content:raise ValueError('Evidence quote not found in source')
    return {**evidence,'checked_at':stamp(),'source_sha256':hashlib.sha256(content.encode('utf-8')).hexdigest()}


def load_items(path=ITEMS_FILE):
    data=read_object(path,missing={'schema':'cron-work-items/v1','revision':0,'items':{}})
    if data.get('schema')!='cron-work-items/v1' or not isinstance(data.get('items'),dict):raise ValueError('Invalid work state schema')
    return data


def _evidence_version(evidence):
    """证据版：按已校验证据的内容（来源位置＋引文＋源摘要）算稳定短哈希。

    同一组证据重报得同一版本；换了引文/来源/源文件字节（source_sha256 变化）版本即变。
    调用方不必自填，由 merge 计算并写回，便于追溯某次结清所依据的是哪一版证据。
    """
    basis = [{k: e.get(k) for k in ('type', 'path', 'session_id', 'message_id', 'quote', 'source_sha256')}
             for e in evidence]
    payload = json.dumps(basis, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]


def _structure(item, existing):
    """案（case_id）/ 事项（item_key）结构字段。

    新事项须能从 ``<案>:<事项>`` 形式的 id 拆出，或显式给 ``case_id``（案/客户名，
    同期限台账写法）；存量无冒号旧 ID（如 ``mail-347-…``）已在 state 中的原样续报不阻断，
    仅记 ``item_key=id``，补 ``case_id`` 后升级。新 ID 缺案名直接拒绝，避免再造自由字符串。
    """
    ident = str(item['id']).strip()
    prefix, sep, suffix = ident.partition(':')
    case_id = str(item.get('case_id') or '').strip()
    item_key = str(item.get('item_key') or '').strip()
    if sep and not case_id:
        case_id = prefix.strip()
    if not item_key:
        item_key = suffix.strip() if sep else ident
    if not case_id:
        case_id = str(existing.get('case_id') or '').strip()
    if not case_id and not existing:
        raise ValueError('Work item needs case_id（案）: use id "<案>:<事项>" or an explicit case_id')
    return case_id, item_key


def merge_items(path, updates):
    if not isinstance(updates,list):raise ValueError('Updates must be a list; omitted items are retained')
    verified=[]
    for item in updates:
        if not isinstance(item,dict) or not item.get('id') or not item.get('title') or item.get('status') not in STATUSES:raise ValueError('Invalid work item')
        evidence=item.get('evidence')
        if not isinstance(evidence,list) or not evidence:raise ValueError('Every work item needs source evidence')
        evidence=[verify_evidence(e) for e in evidence]
        if item['status'] in {'completed','cancelled'} and not any(e.get('type') in CLOSING_EVIDENCE for e in evidence):
            raise ValueError('Completion/cancellation needs delivery, user confirmation or receipt evidence')
        verified.append({**item,'evidence':evidence})
    path=Path(path)
    with file_lock(path.with_suffix('.lock')):
        data=load_items(path)
        for item in verified:
            previous=data['items'].get(item['id'],{})
            case_id,item_key=_structure(item,previous)
            evidence_version=_evidence_version(item['evidence'])
            history=list(previous.get('history',[]))
            if previous:history.append({k:v for k,v in previous.items() if k!='history'})
            data['items'][item['id']]={**previous,**item,'case_id':case_id,'item_key':item_key,
                                       'evidence_version':evidence_version,
                                       'history':history,'updated_at':stamp()}
        data['revision']=int(data.get('revision',0))+1;data['updated_at']=stamp()
        archive_closed(data)      # 已结超期移入 work-items-archive.json
        write_active_view(data)   # 同步更新提要读取用的精简视图
        atomic_json(path,data)
    return data


# 各 profile 的产物角色与摘要键。contract 与历史行为完全一致；
# 新增 profile 只在这里登记，不改校验逻辑（2026-10-30 参数化）。
# roles 对应 gate.json 的 artifacts[].role，hashes 对应 artifact_hashes 的键。
PROFILE_ARTIFACTS = {
    "contract_review": {"roles": ("path",), "hashes": ("document",)},
    "contract":   {"roles": ("path", "expected", "ledger"),   "hashes": ("document", "clean", "ledger")},
    "litigation": {"roles": ("path", "expected"),             "hashes": ("document", "clean")},
    "opinion":    {"roles": ("path",),                        "hashes": ("document",)},
    "research":   {"roles": ("path",),                        "hashes": ("document",)},
    "common":     {"roles": ("path",),                        "hashes": ("document",)},
}


# 各 profile 应有的必需检查集，与 case_gate.py 的 PROFILES 必须一致（两边同改）。
# 有此表才能发现「门禁报告被改过」或「虚构一个检查充数」——不能只信报告自报的 required_checks。
PROFILE_REQUIRED = {
    "common":     ["file_integrity", "placeholder_scan"],
    "contract":   ["file_integrity", "placeholder_scan", "font_regression", "accepted_text",
                   "reject_restore", "whole_paragraph_deletion", "specialist_audit"],
    "litigation": ["file_integrity", "placeholder_scan", "numbering_sequence",
                   "party_amount_consistency"],
    "opinion":    ["file_integrity", "placeholder_scan", "citation_slot", "conclusion_basis"],
    "research":   ["file_integrity", "placeholder_scan", "citation_slot", "source_list"],
}

# 镜像旧表仅用于历史读回；新登记不借兼容分支跳过材料检查。
LEGACY_PROFILE_REQUIRED = {k: list(v) for k, v in PROFILE_REQUIRED.items()}
for _profile in PROFILE_REQUIRED:
    PROFILE_REQUIRED[_profile] = PROFILE_REQUIRED[_profile] + ['material_read']
PROFILE_REQUIRED['contract_review'] = ['file_integrity', 'placeholder_scan', 'material_read',
                                       'source_binding', 'clause_trace', 'stance_consistency']


def validate_gate_material(gate, folder):
    """消费门禁绑定的材料证据；来源文件只做输入绑定，不加入外发产物。"""
    folder = Path(folder).resolve()
    binding = gate.get('material_binding')
    if not isinstance(binding, dict):
        raise ValueError('缺阅读凭据绑定，须按当前入口重跑门禁')
    def anchor(value):
        if not value:
            raise ValueError('材料绑定缺必要路径')
        p = Path(value)
        return (p if p.is_absolute() else folder/p).resolve()
    ep = anchor(binding.get('evidence_path'))
    if not ep.is_relative_to(folder):
        raise ValueError('阅读凭据须放在本案目录，来源材料可位于独立材料根')
    verified = validate_material_evidence(ep, scope_dir=anchor(binding.get('scope_root')),
                                         table_path=anchor(binding.get('table_path')))
    for key in ('evidence_sha256', 'table_sha256', 'material_snapshot_sha256'):
        if binding.get(key) != verified.get(key):
            raise ValueError('材料凭据在门禁后变化：' + key)
    source = gate.get('source')
    if gate.get('profile') in ('contract', 'contract_review') and not source:
        raise ValueError('合同任务缺原件来源绑定')
    if source:
        sp = anchor(source)
        root = Path(verified['scope_root'])
        if not sp.is_relative_to(root):
            raise ValueError('原件来源不在阅读凭据材料根内')
        wanted = verified['material_hashes'].get(sp.relative_to(root).as_posix())
        actual = hashlib.sha256(sp.read_bytes()).hexdigest()
        if not wanted or actual != wanted or (gate.get('artifact_hashes') or {}).get('source') != actual:
            raise ValueError('原件来源与门禁/阅读凭据的版本不一致')
        if gate.get('profile') == 'contract_review' and sp == anchor(gate.get('path')):
            raise ValueError('纯审查的意见文件不能与来源原件是同一路径')
    return verified


def validate_receipt_for_action(folder, receipt):
    """再次对外动作必须重验，历史完成记录不等于当前可再次发送。"""
    if receipt.get('state') not in ('qa_passed', 'delivered'):
        raise ValueError('回执未进入可发送状态')
    bound = receipt.get('version_evidence') or {}
    if not bound.get('gate_path'):
        raise ValueError('回执缺门禁位置')
    current = validate_gate(bound['gate_path'], folder, register=True)
    if current['gate_sha256'] != bound.get('gate_sha256'):
        raise ValueError('门禁在登记后被替换，须重新登记与复核')
    old = {a['role']: a['sha256'] for a in bound.get('artifacts', [])}
    if old != {a['role']: a['sha256'] for a in current['artifacts']}:
        raise ValueError('回执产物版本与当前门禁不符')
    return current


def profile_spec(profile):
    """取 profile 的产物规格；未登记即拒绝（不能凭未知 profile 正式登记）。"""
    spec = PROFILE_ARTIFACTS.get(profile)
    if spec is None:
        raise ValueError("未登记的 profile: %r（可登记：%s）" % (profile, ",".join(sorted(PROFILE_ARTIFACTS))))
    return spec


def validate_gate(gate_path, folder, register=False, *, require_material=True):
    """Bind the recorded engineering check to the current artifact bytes.

    三件套（主稿/净版/台账）都要与门禁记录的摘要逐一比对；只在主稿上比、
    净版与台账重算后直接绑定，会让旧门禁给新产物背书（2026-10-24 复核 C04）。

    register=True 用于「新增完成登记」：要求 release_ready is True、三件套摘要齐全、
    逐项匹配；缺任一摘要即拒绝——不能靠登记时重算补成证明（复核 2 的 Q2）。
    register=False 用于「历史读取」：旧门禁缺 release_ready 字段时不拒绝，
    但返回 full_binding_verified=False，调用方不得据此升级为当前完成。
    """
    folder=Path(folder).resolve();gate_path=Path(gate_path)
    # 回执里可能存的是相对附件目录的路径（mark_handled 以目录为 cwd 传入时）。
    # 相对路径必须锚在附件目录上解析，否则换个 cwd 读回执就判成「回执读取异常」（2026-10-30 实测）。
    if not gate_path.is_absolute():gate_path=folder/gate_path
    gate_path=gate_path.resolve()
    if not gate_path.is_relative_to(folder):raise ValueError('Gate outside attachment folder')
    raw=gate_path.read_bytes()
    try:
        gate=json.loads(raw.decode("utf-8"))
    except Exception:
        raise ValueError("Gate unreadable")
    if gate.get('ok') is not True or not gate.get('sha256') or not gate.get('path'):raise ValueError('Gate not passed or not bound to an artifact')
    release=gate.get('release_ready')
    profile=gate.get('profile') or 'contract'
    spec=PROFILE_ARTIFACTS.get(profile) or PROFILE_ARTIFACTS['contract']
    role_of=dict(zip(spec['roles'],spec['hashes']))
    recorded=gate.get('artifact_hashes') or {}
    if not isinstance(recorded,dict):raise ValueError('artifact_hashes 必须是对象')
    if register:
        if require_material and gate.get('schema') != 'lawyer-gate/v2':
            raise ValueError('新登记和再次对外动作必须使用 lawyer-gate/v2，旧格式仅供历史读回')
        if release is not True:
            raise ValueError('正式登记要求 release_ready is True（实得 %r）' % (release,))
        if profile not in PROFILE_ARTIFACTS:
            raise ValueError('正式登记要求已登记的 profile（实得 %r；可登记：%s）' % (profile,','.join(sorted(PROFILE_ARTIFACTS))))
        required=gate.get('required_checks') or []
        expected=(PROFILE_REQUIRED if gate.get('schema') == 'lawyer-gate/v2' else LEGACY_PROFILE_REQUIRED).get(profile)
        if expected is None:
            raise ValueError('该 profile 必须使用当前正式门禁 schema：' + str(profile))
        if expected is not None and list(required)!=list(expected):
            raise ValueError('门禁自报的检查集与固定表不符（profile=%s）：自报 %s，应为 %s'
                             % (profile,','.join(map(str,required)) or '(空)',','.join(expected)))
        if not required:
            raise ValueError('门禁未声明 required_checks，不能作为正式放行证据')
        states={c.get('id'):c.get('status') for c in gate.get('checks',[]) if isinstance(c,dict)}
        # 已被复核豁免的 warn 视为满足（Codex 第二轮：生成端豁免了，登记端却不认，等于豁免无效）
        _waived=set((gate.get('warn_waivers') or {}).keys())
        not_passed=[r for r in required
                    if states.get(r)!='pass' and not (states.get(r)=='warn' and r in _waived)]
        if not_passed:
            raise ValueError('必需检查未通过或缺失：%s' % ','.join(map(str,not_passed)))
        missing=[r for r in spec['hashes'] if not recorded.get(r)]
        if missing:
            raise ValueError('正式登记要求产物摘要齐全（profile=%s），缺：%s' % (profile,','.join(missing)))
    elif release is False:
        raise ValueError('Gate 未达正式放行条件（release_ready=false）：存在未认证检查或缺必需项')
    if gate.get('specialist_missing'):
        raise ValueError('专项门禁缺必需检查：%s' % ','.join(map(str, gate['specialist_missing'])))
    if any(c.get('status')=='fail' for c in gate.get('checks',[]) if isinstance(c,dict)):raise ValueError('Gate contains failed checks')
    qa_path = gate.get('qa_path')
    if profile == 'contract_review' and (not qa_path or not gate.get('qa_sha256')):
        raise ValueError('纯审查门禁缺实质复核记录绑定')
    if qa_path:
        qp = Path(qa_path)
        qp = (qp if qp.is_absolute() else folder/qp).resolve()
        if not qp.is_relative_to(folder) or not qp.is_file() or hashlib.sha256(qp.read_bytes()).hexdigest() != gate.get('qa_sha256'):
            raise ValueError('实质复核记录在门禁后变化或不在本案目录')
    material = None
    if gate.get('schema') == 'lawyer-gate/v2' or gate.get('material_binding') or (register and require_material):
        material = validate_gate_material(gate, folder)
    artifacts=[]
    for key in spec['roles']:
        if not gate.get(key):
            if register and key!='path':raise ValueError('正式登记要求门禁绑定 %s' % key)
            continue
        # 相对路径按案卷根锚定，不按当前工作目录（2026-10-30 中期验收发现：CWD 不同则误报缺失）
        raw_p=Path(gate[key])
        p=(raw_p if raw_p.is_absolute() else folder/raw_p).resolve()
        if not p.is_relative_to(folder) or not p.is_file():raise ValueError('Artifact missing or outside attachment folder: %s' % gate[key])
        digest=hashlib.sha256(p.read_bytes()).hexdigest()
        if key=='path' and digest!=gate['sha256']:raise ValueError('Artifact changed since gate; preserve user version')
        want=recorded.get(role_of[key])
        if want and digest!=want:
            raise ValueError('%s 在门禁之后被改动，须重新跑门禁（不沿用旧通过记录）' % key)
        if register and not want:
            raise ValueError('%s 无门禁摘要，不能作为正式放行证据' % key)
        artifacts.append({'role':key,'path':str(p),'sha256':digest,'hash_matches_gate':bool(want) and digest==want})
    full=release is True and all(recorded.get(r) for r in spec['hashes']) \
         and all(a['hash_matches_gate'] for a in artifacts)
    return {'gate_path':str(gate_path),'gate_sha256':hashlib.sha256(raw).hexdigest(),
            'profile':profile,'required_roles':list(spec['roles']),
            'source_sha256':recorded.get('source'),
            'qa_path':str(qp) if qa_path else None, 'qa_sha256':gate.get('qa_sha256'),
            'artifacts':artifacts,'release_ready':release,
            'gate_has_release_field':'release_ready' in gate,
            'material_binding':material, 'material_binding_verified':material is not None,
            'current_release_ready':bool(full and material),
            'full_binding_verified':bool(full)}


def inspect_receipt(folder):
    """读回执，区分「当前完成」「历史记录」「明确不办理」。

    current_version_matched 只发给带 `full_gate_binding is True` 的新回执：
    旧回执即使三件套摘要都对得上，也只是 historical_unbound_gate——文件相同
    不等于曾经通过完整门禁（2026-10-24 复核 2 的 Q2）。
    declined 单独核验对象与决定依据，不要求修订三件套（复核 2 的 #14 误挡）。
    """
    folder=Path(folder)
    p=folder/'_处理回执.json'
    if not p.is_file():return {'folder':str(folder),'status':'not_completed','version_state':'no_receipt'}
    rec=read_object(p)
    result={'folder':str(folder),'receipt_path':str(p),'status':rec.get('status'),
            'handled_at':rec.get('handled_at'),'note':rec.get('note',''),
            'resume':rec.get('resume',''),'stage':rec.get('stage'),
            'version_state':'historical_unbound','external_delivery_verified':False}
    if rec.get('status')=='declined':
        basis=rec.get('decision_basis')
        if isinstance(basis,dict) and str(basis.get('object') or '').strip() and str(basis.get('reason') or '').strip():
            result['version_state']='declined_verified';result['decision_basis']=basis
        else:
            result['version_state']='declined_unverified'
        return result
    bound=rec.get('version_evidence')
    if bound:
        if not isinstance(bound,dict) or not isinstance(bound.get('artifacts'),list) or not bound['artifacts']:
            raise ValueError('Invalid version evidence')
        for item in bound['artifacts']:
            artifact=Path(item['path'])
            if not artifact.is_absolute():artifact=folder/artifact
            artifact=artifact.resolve()
            if not artifact.is_relative_to(folder.resolve()):
                raise ValueError('Receipt artifact outside attachment folder')
            if not artifact.is_file() or hashlib.sha256(artifact.read_bytes()).hexdigest()!=item.get('sha256'):
                result['version_state']='changed_after_receipt';return result
        result['version_evidence']=bound
        if rec.get('full_gate_binding') is True and bound.get('full_binding_verified') is True:
            # 标记只作历史信息：当前状态由回读门禁重新计算（2026-10-25 复核 3 的 Q2）。
            gp=bound.get('gate_path'); gs=bound.get('gate_sha256')
            roles={a.get('role') for a in (bound.get('artifacts') or [])}
            # 角色集合按 profile 取；旧回执没有 required_roles 时按 contract 三件套（兼容）
            want_roles=set(bound.get('required_roles') or ('path','expected','ledger'))
            if not gp or not gs or roles!=want_roles:
                result['version_state']='binding_incomplete'
            elif not (Path(gp) if Path(gp).is_absolute() else folder/Path(gp)).is_file():
                result['version_state']='gate_missing'
            else:
                try:
                    # 历史成果继续按原文检规则读回，避免邮件巡检全量重开旧件。
                    # 新门禁即使走此分支仍强制重验材料；新登记/再次发送不走兼容放行。
                    v=validate_gate(Path(gp),folder,register=True,require_material=False)
                except Exception:
                    result['version_state']='gate_invalid'
                else:
                    if v.get('gate_sha256')!=gs:
                        result['version_state']='gate_replaced'
                    elif {a['role']:a['sha256'] for a in v['artifacts']}!={a['role']:a['sha256'] for a in bound['artifacts']}:
                        result['version_state']='artifact_mismatch'
                    else:
                        result['version_state']='current_version_matched'
                        result['material_state']='verified' if v.get('material_binding_verified') else 'historical_unbound'
                        result['current_release_ready']=v.get('current_release_ready',False)
        else:
            result['version_state']='historical_unbound_gate'
    return result


def main(argv=None):
    ap=argparse.ArgumentParser(description='逐件状态：不从遗漏推定完成，不改案件台账')
    ap.add_argument('action',choices=['show','merge'])
    ap.add_argument('--input',type=Path)
    ap.add_argument('--state',type=Path,default=ITEMS_FILE)
    args=ap.parse_args(argv)
    try:
        data=load_items(args.state) if args.action=='show' else merge_items(args.state,json.loads(args.input.read_text(encoding='utf-8-sig')))
        print(json.dumps(data,ensure_ascii=False,indent=2));return 0
    except (OSError,ValueError,TypeError,sqlite3.Error) as exc:
        print(f'逐件状态未完成：{type(exc).__name__}: {exc}；没有据此清空或结清事项',file=sys.stderr);return 2

if __name__=='__main__':sys.exit(main())
