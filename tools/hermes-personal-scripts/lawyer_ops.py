# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""Local lawyer operations. Read case sources; write only dedicated cron status files.

No model/network calls, no legal deadline calculation, no case or memory modification.
The caller controls when to deliver a report; --preview leaves notification state unchanged.
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from lawyer_quality_state import DATA_DIR, ITEMS_FILE, atomic_json, load_items

# 期限判定的唯一真源（与插件工作台面板共用同一份状态集合与分桶规则，避免两处漂移）
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lawyer_deadline_core import (  # noqa: E402
    CONFIG_KEY_BRIEF,
    DEFAULT_BRIEF_DAYS,
    DEFAULT_SOON_DAYS as CORE_SOON_DAYS,
    MILESTONE_STATUS,
    TERMINAL_STATUS,
    needs_receipt,
    date_quality,
    parse_date,
    status_class,
    resolve_window,
)


def workbench_config():
    """工作台配置快照；读不到、或顶层不是对象，一律返回空 dict（不抛错）。"""
    try:
        home = os.environ.get('HERMES_HOME') or str(Path.home() / 'AppData' / 'Local' / 'hermes')
        cfg = json.loads((Path(home) / 'lawyer-workbench.json').read_text(encoding='utf-8'))
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}

TZ = ZoneInfo('Asia/Shanghai')
SILENT = '[SILENT]'

def hermes_home():
    return Path(os.environ.get('HERMES_HOME') or Path.home()/'.hermes').resolve()

def read(path):
    return Path(path).read_text(encoding='utf-8-sig')

def in_business_hours(now=None):
    now = (now or datetime.now(TZ)).astimezone(TZ)
    return 8 <= now.hour < 22

def parse_deadlines(text, today):
    result = {'alerts': [], 'issues': [], 'pending': [], 'completed': 0, 'rows': 0,
              'milestones': [], 'completed_unverified': []}
    header = None
    # 状态集合唯一真源：scripts/lawyer_deadline_core.py（与插件工作台面板共用，避免两处漂移）。
    # 「事件已发生」不等于办结：单列 milestones 保留在视野里 —— 改过、发生过了不等于办完了。
    terminal = TERMINAL_STATUS
    milestone = MILESTONE_STATUS
    for num, line in enumerate(text.splitlines(),1):
        if not line.strip().startswith('|'): continue
        cells = [c.strip() for c in re.split(r'(?<!\\)\|',line.strip().strip('|'))]
        if all(re.fullmatch(r':?-+:?',c.replace(' ','')) for c in cells): continue
        if any(k in cells for k in ('截止日','截止日期','期限')):
            header=cells
            continue
        if header is None: continue
        if len(cells)!=len(header):
            result['issues'].append(f'第{num}行列数不匹配，请核对原台账。')
            continue
        row=dict(zip(header,cells))
        case=row.get('案件',row.get('案件名称',''))
        task=row.get('事项','')
        deadline=row.get('截止日',row.get('截止日期',row.get('期限','')))
        status=row.get('状态','')
        result['rows']+=1
        if status in terminal:
            result['completed']+=1
            if needs_receipt(row.get('备注','')):
                # 已办结但缺登记凭据（备注为空且未注明「无须回证」）：提示补记，不否定其完成状态
                result['completed_unverified'].append({'case':case,'task':task,'status':status,'line':num})
            continue
        if status in milestone:
            # 事件已发生 ≠ 事项办结：保留在视野里，提示确认后续动作
            result['milestones'].append({'case':case,'task':task,'deadline':deadline,
                                         'status':status,'line':num})
            continue
        quality = date_quality(deadline)
        if quality == 'invalid':
            result['issues'].append(f'第{num}行 [{case}] {task}：日期格式无法解析（{deadline}），未纳入期限判断。')
            continue
        if quality == 'tentative' or status_class(status) == 'unknown':
            result['pending'].append({'case':case,'task':task,'deadline':deadline or '（空）','status':status or '未登记','line':num})
            continue
        days=(parse_date(deadline)-today).days
        if not case or not task:
            result['issues'].append(f'第{num}行案件或事项为空，请核对原台账。')
        # 每日提要的窗口更窄：默认 15 天（可配 `deadline_brief_days`），比工作台面板的 30 天保守。
        # 两者是**有意不同的两个用途设定**，不是漂移；窗口值都经 core.resolve_window 解析
        # （复核第 6 轮点名：CLI 此前用字面量 15，与面板无法对账）。
        if days <= resolve_window(workbench_config(), CONFIG_KEY_BRIEF, DEFAULT_BRIEF_DAYS):
            kind = '日期已过，状态待核实' if days<0 else ('今天到期' if days==0 else f'距登记日期{days}天')
            result['alerts'].append({'case':case,'task':task,'deadline':deadline,'days':days,'status':status or '未登记','kind':kind,'line':num})
    if header is None: result['issues'].append('未识别到台账表头（需含「期限」或「截止日」列），检查未完成。')
    elif result['rows']==0: result['issues'].append('台账无数据行，尚不能据此确认案件期限已登记完整。')
    result['alerts'].sort(key=lambda x:(x['days'],x['case'],x['task']))
    return result

def deadline_report(path,today=None):
    report=parse_deadlines(read(path),today or datetime.now(TZ).date())
    # 早退必须涵盖**所有**需要观察的列表：只加提示却不改这里，新提示会被空串吞掉（复核 N01）。
    if not (report['alerts'] or report['issues'] or report['pending']
            or report['milestones'] or report['completed_unverified']):
        return ''
    lines=['案件期限核对：仅检查台账已登记日期，不推算诉讼期间。']
    for x in report['alerts']:
        lines.append(f"- [{x['case']}] {x['task']}：{x['deadline']}；{x['kind']}；台账状态：{x['status']}（第{x['line']}行）。")
    if report['pending']:
        brief='、'.join(dict.fromkeys(str(p['case']) for p in report['pending']))
        lines.append(f"- 另有{len(report['pending'])}条日期或状态待核，不纳入期限判断：{brief}（逐条见台账）。")
    if report['milestones']:
        lines.append(f"- 另有{len(report['milestones'])}项状态为「已发生事件」（已开庭/已提交/已缴费/已续冻/已解除）"
                     "——事件发生不等于事项办结，请确认是否仍需后续动作：")
        for x in report['milestones']:
            lines.append(f"  · [{x['case']}] {x['task']}：{x['deadline']}；状态：{x['status']}（第{x['line']}行）")
    lines.extend('- '+x for x in report['issues'])
    if report['completed_unverified']:
        lines.append(f"- {len(report['completed_unverified'])}项已办结但缺登记凭据（备注为空；凭据在附件或工作记录里可在备注注明「无须回证」）"
                     "（不改变其完成状态，建议补记）："
                     + '、'.join(dict.fromkeys(str(x['case']) for x in report['completed_unverified'])))
    lines.append(f'来源：{path}。已明确完成的{report["completed"]}项不提醒。')
    return '\n'.join(lines)

def parse_todo(text):
    text=re.sub(r'<!--.*?-->','',text,flags=re.S)
    tasks=[]
    for raw in text.splitlines():
        line=raw.strip()
        if not line or line.startswith(('#','>','|')): continue
        if re.match(r'^[-*+]\s+\[[xX]\]',line): continue
        pending=re.match(r'^[-*+]\s+\[ \]\s*(.+)',line)
        if pending: tasks.append(pending.group(1)); continue
        legacy=re.match(r'^(?:[-*+]\s+|\d+[.、]\s*)(.+)',line)
        if legacy:
            item=legacy.group(1)
            if not re.match(r'^(已完成|已办结|已取消)[：:\s]',item): tasks.append(item)
    return list(dict.fromkeys(tasks))

def deadline_brief(path,today=None):
    """期限摘要（并入每日待办提要）：只列 ≤ 配置窗口（`deadline_brief_days`，默认 15 天）或已逾期、且台账状态未标完成的条目。
    刻意不带剩余天数——否则每日随天数变化而重复投递；日期照台账原文。
    覆盖状态必须如实：台账缺失/不可读、列数或日期解析异常都要出声，不能返回空串冒充"没有期限"。"""
    if not path: return ''
    try:
        if not Path(path).exists():
            return '案件期限：未覆盖——配置指定的期限台账不存在，本次未作期限核对（不等于无期限或已全部登记）。'
        text = read(path)
    except (OSError, UnicodeDecodeError, ValueError) as e:
        return f'案件期限：未覆盖——期限台账不可读（{type(e).__name__}），本次未作期限核对。'
    report=parse_deadlines(text,today or datetime.now(TZ).date())
    # 同 deadline_report：早退条件必须涵盖所有观察列表，否则新提示不可达（复核 N01）。
    if not (report['alerts'] or report['pending'] or report['issues']
            or report['milestones'] or report['completed_unverified']):
        return ''
    lines=['案件期限（来自期限台账，日期照原文，不推算诉讼期间）：']
    for x in report['alerts']:
        lines.append(f"- [{x['case']}] {x['task']}：{x['deadline']}；台账状态：{x['status']}（第{x['line']}行）。")
    if report['pending']:
        brief='、'.join(dict.fromkeys(str(p['case']) for p in report['pending']))
        lines.append(f"- 另有{len(report['pending'])}条日期或状态待核，未纳入期限判断：{brief}（逐条见台账）。")
    if report['milestones']:
        brief='、'.join(dict.fromkeys(f"[{x['case']}] {x['task']}（{x['status']}）" for x in report['milestones']))
        lines.append(f"- 另有{len(report['milestones'])}项状态为已发生事件（不等于办结，请确认后续）：{brief}")
    if report['completed_unverified']:
        lines.append(f"- {len(report['completed_unverified'])}项已办结但缺登记凭据，建议补记（未改变其完成状态；无须回证的可备注注明）。")
    lines.extend('- '+x for x in report['issues'])
    return '\n'.join(lines)

def persistent_work_brief(path=ITEMS_FILE):
    data=load_items(path)
    if not Path(path).exists():return '逐件续办状态尚未建立；不能把旧待办空白认定为当前全部办结。'
    rows=[x for x in data['items'].values() if x.get('status') not in {'completed','cancelled'}]
    if not rows:return '逐件状态库无在册未决事项；不代表未覆盖会话或案卷也无事项。'
    lines=['仍未决事项（本轮未出现不表示完成，日期冲突未解决前持续保留）：']
    for x in rows:
        tags=[f"事项ID={x['id']}"]
        if x.get('case_id'):tags.append(f"案={x['case_id']}")
        if x.get('item_key'):tags.append(f"事项={x['item_key']}")
        if x.get('evidence_version'):tags.append(f"证据版={x['evidence_version']}")
        lines.append(f"- [{x.get('status')}] {x.get('title')}；{x.get('next_step','按来源接续，不自动推算或结清')}（{'；'.join(tags)}）")
    return '\n'.join(lines)


def todo_report(path,deadline_path=None):
    source=read(path)
    tasks=parse_todo(source)
    blocks=[persistent_work_brief(),f'业务源：{path}；文件保存时刻={datetime.fromtimestamp(Path(path).stat().st_mtime,TZ).isoformat()}。扫描新鲜不证明源事项新鲜或已办理。']
    brief=deadline_brief(deadline_path)
    if brief: blocks.append(brief)
    if tasks:
        blocks.append('台账中未标完成的待办：\n'+'\n'.join('- '+t for t in tasks)+f'\n来源：{path}\n以下日期沿用原文；「今天/明早」不代表本次运行日期，当前完成状态仍需核对。')
        return '\n\n'.join(blocks)
    unstructured=[l.strip() for l in re.sub(r'<!--.*?-->','',source,flags=re.S).splitlines() if l.strip() and not l.strip().startswith(('#','-','*','+','>'))]
    if unstructured:
        blocks.append(f'待办格式待核对：存在非列表内容，未将其自动判定为已完成。来源：{path}')
    return '\n\n'.join(blocks)

def changed_report(report,state_path,*,daily=False,today=None,hash_text=None):
    state_path=Path(state_path)
    day=(today or datetime.now(TZ).date()).isoformat()
    basis=report if hash_text is None else hash_text
    digest=hashlib.sha256(basis.encode('utf-8')).hexdigest()
    previous={}
    if state_path.exists(): previous=json.loads(read(state_path))
    should_send=bool(report) and (digest!=previous.get('hash') or daily and day!=previous.get('day'))
    recovered=not report and previous.get('has_report',False)
    state={'hash':digest,'day':day,'has_report':bool(report),'checked_at':datetime.now(TZ).isoformat()}
    state_path.parent.mkdir(parents=True,exist_ok=True)
    temp=state_path.with_name(state_path.name+f'.{os.getpid()}.tmp')
    temp.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
    os.replace(temp,state_path)
    return report if should_send else ('已恢复：上次提示的事项已不再触发当前检查，请以源台账为准。' if recovered else SILENT)

def memory_health(home):
    cfg=json.loads(read(home/'lawyer-workbench.json'))
    issues=[]
    for name,limit in [('MEMORY.md',cfg['memory_limits']['memory']),('USER.md',cfg['memory_limits']['user'])]:
        path=home/'memories'/name
        if not path.exists(): issues.append(f'{name}缺失，需核对实际记忆提供方。'); continue
        n=len(read(path))
        if n>int(limit*.85): issues.append(f'{name}为{n}字符，配置额度{limit}；仅报告，不删减或改写。')
    return '\n'.join(issues)

def _size(n):
    """给小体量留精度：≥1MB 记一位小数 MB，≥1KB 记一位小数 KB，再小记字节。"""
    n = float(n or 0)
    if n >= 1048576:
        return f'{n / 1048576:.1f}MB'
    if n >= 1024:
        return f'{n / 1024:.1f}KB'
    return f'{int(n)}B'


J29_JOB_ID = 'a949eb3d67cd'          # 每月快照备份（20:25 跑，J30 20:40 依赖它先完成）
J29_SNAPSHOT_DIR = '[本地路径]'
WAL_NOTE_BYTES = 64 * 1024 * 1024     # WAL 达 64MB 就在正文点明（只报告，不 checkpoint/VACUUM）


def j29_snapshot_day(day, snapshot_dir=None):
    """J29 当日完成证据：[本地路径] 且是完整可读 zip。

    文件名日期即 J29 运行日；zip 写完才有 MANIFEST.txt，正在写/半截文件读不了中央目录，
    均视为未完成。不读 executions.db（滚动保留约 4 天，月度任务早被滚掉）。
    """
    directory = Path(snapshot_dir or os.environ.get('HERMES_SNAPSHOT_DIR') or J29_SNAPSHOT_DIR)
    for path in sorted(directory.glob(f'hermes-snapshot-{day:%Y%m%d}*.zip')):
        try:
            with zipfile.ZipFile(path) as zf:
                if 'MANIFEST.txt' in zf.namelist():
                    return path
        except (OSError, zipfile.BadZipFile):
            continue
    return None


def session_health(home, *, today=None, snapshot_dir=None):
    day = today or datetime.now(TZ).date()
    directory = Path(snapshot_dir or os.environ.get('HERMES_SNAPSHOT_DIR') or J29_SNAPSHOT_DIR)
    snapshot = j29_snapshot_day(day, directory)
    if snapshot is None:
        # J29 未完成/未核到 → 本次延后：不跑计数、不写检查结论，也不声称已检查。
        return (f'本月会话存储只读检查延后：J29 每月快照备份（{J29_JOB_ID}）在 {day.isoformat()} 的完整快照未见'
                f'（应位于 {directory}/hermes-snapshot-{day:%Y%m%d}*.zip），本次未执行会话计数，不声称检查完成；'
                f'待 J29 完成后重跑本项。')
    path=home/'state.db'
    if not path.exists(): raise FileNotFoundError(path)
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=5) as conn:
        total,old=conn.execute('SELECT COUNT(*), SUM(CASE WHEN last_ts < ? THEN 1 ELSE 0 END) FROM (SELECT MAX(timestamp) AS last_ts FROM messages GROUP BY session_id)',(time.time()-90*86400,)).fetchone()
        journal=(conn.execute('PRAGMA journal_mode').fetchone() or ['未知'])[0]
    wal=path.with_name(path.name+'-wal')
    db_bytes=path.stat().st_size
    wal_bytes=wal.stat().st_size if wal.exists() else 0
    all_bytes=db_bytes+wal_bytes
    share=(wal_bytes/all_bytes*100) if all_bytes else 0.0
    note=''
    if wal_bytes>=WAL_NOTE_BYTES:note=f'；WAL 已达 {_size(wal_bytes)}（≥64MB），仅报告，未 checkpoint、未 VACUUM'
    return (f'会话存储只读检查：{total}个有消息的会话，{old or 0}个超过90天未活跃。未删除会话，未执行VACUUM。'
            f'文件大小 state.db {_size(db_bytes)} + state.db-wal {_size(wal_bytes)}'
            f'（占{share:.1f}%，合计{_size(all_bytes)}）；journal_mode={journal}{note}。'
            f'J29 当日快照已见：{snapshot.name}。')

def _embedded_plugin_source(directory, skills_root):
    """Return traceable host/container evidence for one exact embedded root.

    Only <host>/plugins/<vendor>/skills/<resource>/SKILL.md is accepted. Each
    segment is contiguous, <host> is an existing ancestor skill, and the resource
    is a single directory. Category roots merely named plugins are not hosts.
    This establishes local containment, not plugin registration or enablement.
    A package manifest is extra provenance when present; simple bundled fixtures
    and packages without a manifest remain identifiable by their host/container.
    """
    parts = os.path.relpath(directory, skills_root).replace('\\', '/').split('/')
    if '..' in parts:
        return None
    for index, part in enumerate(parts):
        if (part != 'plugins' or index == 0 or len(parts) != index + 4
                or parts[index + 2] != 'skills'):
            continue
        host = os.path.join(skills_root, *parts[:index], 'SKILL.md')
        if not os.path.isfile(host):
            continue
        plugin = os.path.join(skills_root, *parts[:index + 2])
        manifests = [os.path.join(plugin, marker, 'plugin.json')
                     for marker in ('.claude-plugin', '.codex-plugin')]
        return {'host_skill': host, 'plugin_container': plugin,
                'resource_skill': os.path.join(directory, 'SKILL.md'),
                'manifests': [p for p in manifests if os.path.isfile(p)],
                'evidence': 'existing host ancestor + contiguous plugin resource path'}
    return None


def skills_health(home):
    from skill_inventory import collect_skill_inventory
    inventory=collect_skill_inventory(home)
    if not inventory['scan_complete']:
        raise ValueError('技能扫描未覆盖：'+str(inventory['issues']))
    skills=home/'skills'
    issues=[str(x['path'])+'：'+x['code']+' '+x['detail'] for x in inventory['issues']]
    count=inventory['counts']['scanned']; embedded=[]
    for row in inventory['entries']:
        if row['chars']>20000:
            issues.append(f"长入口：{row['relative_path']}（{row['chars']}字符），保留全文，不据长度自动精简。")
    if not issues and not embedded:return ''
    lines=[f'技能只读体检：{count}份活动入口，{len(issues)}条结构提示。']
    lines.extend('- '+s for s in issues)
    if embedded:
        lines.append(f'已知形态：{len(embedded)}份插件包内嵌副本（不计作独立重名，不代表已加载）：'+ '；'.join(embedded))
    return '\n'.join(lines)

def file_changes(roots,days=7,max_depth=12):
    cutoff=time.time()-days*86400
    items=[]; issues=[]; seen=set(); root_rows=[]
    for raw in roots:
        base=Path(raw)
        start=len(issues)
        if not base.is_dir():
            issues.append(f'目录不可用：{base}')
            root_rows.append({'root':str(raw),'status':'unavailable','files':0,'issues':1,
                              'depth_limited':0,'unreadable':1})
            continue
        added=0
        def onerror(e): issues.append(f'未能扫描：{e.filename}（{type(e).__name__}）')
        for directory,dirs,files in os.walk(base,onerror=onerror,followlinks=False):
            depth=len(Path(directory).relative_to(base).parts)
            readable=[]
            for d in dirs:
                if d.startswith('.'):continue
                child=Path(directory)/d
                try:
                    if not child.is_symlink():readable.append(d)
                except OSError as exc:
                    issues.append(f'未能扫描：{child}（{type(exc).__name__}）')
            dirs[:]=readable
            if depth>=max_depth:
                if dirs: issues.append(f'深度上限，未扫描更深目录：{directory}')
                dirs[:]=[]
            for name in files:
                if name.startswith(('~','.')) or Path(name).suffix.lower() not in {'.doc','.docx','.pdf','.md','.xlsx'}:continue
                p=Path(directory)/name
                try:
                    stamp=p.stat().st_mtime
                except OSError as e: issues.append(f'无法读取元数据：{p}（{type(e).__name__}）'); continue
                if stamp<cutoff or str(p) in seen: continue
                seen.add(str(p));items.append({'path':str(p),'modified_at':datetime.fromtimestamp(stamp,TZ).isoformat()});added+=1
        root_issues=issues[start:]
        root_rows.append({
            'root':str(raw),'status':'ok' if not root_issues else 'partial',
            'files':added,'issues':len(root_issues),
            'depth_limited':sum(1 for x in root_issues if x.startswith('深度上限，未扫描更深目录：')),
            'unreadable':sum(1 for x in root_issues if x.startswith(('未能扫描：','无法读取元数据：'))),
        })
    items.sort(key=lambda x:(x['modified_at'],x['path']),reverse=True)
    return {'scope':'文件修改记录，不代表已完成法律工作','days':days,'files':items,
            'coverage_issues':issues,'roots':root_rows}

def run_legacy(home,script):
    path=(home/'scripts'/script).resolve()
    if path.parent!=(home/'scripts').resolve() or not path.is_file(): raise ValueError('无效的既有脚本路径')
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    p=subprocess.run([sys.executable,str(path)],cwd=path.parent,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=120,creationflags=flags,env={**os.environ,'PYTHONIOENCODING':'utf-8'})
    if p.returncode: raise RuntimeError(f'{script}退出码{p.returncode}；需检查Hermes本地日志。')
    return p.stdout.strip()

def changes_summary(report,inventory):
    lines=[f'案件文件变动索引：过去{report["days"]}天有{len(report["files"])}份文件发生修改。修改记录不代表已完成审查或提交。']
    for item in report['files'][:15]:
        lines.append(f'- {item["modified_at"][:16]}  {item["path"]}')
    if len(report['files'])>15:lines.append(f'其余{len(report["files"])-15}份见完整索引。')
    roots=report.get('roots') or []
    if roots:
        lines.append('按根覆盖：')
        for r in roots:
            root=str(r.get('root') or '')
            files_n=int(r.get('files') or 0)
            issues_n=int(r.get('issues') or 0)
            depth_n=int(r.get('depth_limited') or 0)
            unread_n=int(r.get('unreadable') or 0)
            if str(r.get('status') or '')=='unavailable':
                detail='目录不可用'
            elif issues_n:
                bits=[]
                if depth_n:bits.append(f'深度上限{depth_n}处')
                if unread_n:bits.append(f'权限/读取失败{unread_n}处')
                other=issues_n-depth_n-unread_n
                if other>0:bits.append(f'其他{other}处')
                detail='部分覆盖：'+('，'.join(bits) if bits else f'{issues_n}处未覆盖')
            else:
                detail='已覆盖'
            lines.append(f'- {root}：文件{files_n}份，问题{issues_n}处（{detail}）')
    if report['coverage_issues']:
        lines.append(f'有{len(report["coverage_issues"])}处因权限、路径或深度限制未覆盖，本次不是全目录扫描。')
        lines.extend('- '+x for x in report['coverage_issues'][:3])
    if inventory is not None:
        lines.append(f'完整索引：{inventory}')
    return '\n'.join(lines)

def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['deadlines','todo','memory','sessions','skills','changes','weekly','gate','legacy'])
    parser.add_argument('--legacy-script')
    parser.add_argument('--preview',action='store_true')
    args=parser.parse_args(argv)
    home=hermes_home()
    if not args.preview and not in_business_hours():
        print(json.dumps({'wakeAgent':False,'reason':'Asia/Shanghai非工作时间'}) if args.mode in {'gate','weekly'} else SILENT)
        return 0
    if args.mode=='gate':
        print(json.dumps({'wakeAgent':True,'scope':'只读检查与去标识候选；常规改进须经统一采纳程序（基线核对、原子替换、写后读回）才落地；不改客户材料、不对外发送、不改模型与 provider 配置'},ensure_ascii=False))
        return 0
    cfg=json.loads(read(home/'lawyer-workbench.json'))
    actions={
        'deadlines':lambda:deadline_report(Path(cfg['deadline_file'])),
        'todo':lambda:todo_report(Path(cfg['todo_file']),Path(cfg['deadline_file'])),
        'memory':lambda:memory_health(home),
        'sessions':lambda:session_health(home),
        'skills':lambda:skills_health(home),
        'legacy':lambda:run_legacy(home,args.legacy_script),
    }
    try:
        if args.mode in {'weekly','changes'}:
            report=file_changes(cfg['case_roots'],7 if args.mode=='weekly' else 1)
            state_path=home/'cron/lawyer-status'/f'{args.mode}.json'
            payload=json.dumps(report,ensure_ascii=False,indent=2)
            if args.preview: print(payload);return 0
            if not report['files'] and not report['coverage_issues']:
                print(json.dumps({'wakeAgent':False}) if args.mode=='weekly' else SILENT);return 0
            inventory=DATA_DIR/'file-inventories'/f'{args.mode}-{datetime.now(TZ):%Y%m%d-%H%M%S}-{time.time_ns()}.json'
            atomic_json(inventory,report)
            # 留兼容最新视图，但每期概要必须指向自己的不可变完整索引。
            atomic_json(home/'cron/lawyer-status'/f'{args.mode}-inventory.json',{**report,'complete_inventory':str(inventory)})
            if args.mode=='weekly':
                bounded={**report,'files':report['files'][:80],'coverage_issues':report['coverage_issues'][:12],
                         'total_changed_files':len(report['files']),'coverage_issue_count':len(report['coverage_issues']),
                         'complete_inventory':str(inventory)}
                print(json.dumps({'wakeAgent':True,'data':bounded},ensure_ascii=False));return 0
            emitted=changed_report(changes_summary(report,inventory),state_path,
                                   hash_text=changes_summary(report,None))
            print(emitted);return 0
        report=actions[args.mode]()
        if report==SILENT:report=''
        if args.preview:print(report or SILENT)
        else:print(changed_report(report,home/'cron/lawyer-status'/f'{args.mode}-{args.legacy_script or "check"}.json',daily=args.mode in {'deadlines','todo'}))
        return 0
    except (OSError,ValueError,RuntimeError,sqlite3.Error,subprocess.SubprocessError) as exc:
        # A failed check must never be delivered as a clean bill of health.
        print(f'检查失败：{args.mode}；{type(exc).__name__}；请核对数据源/权限/本地日志。本次未确认无待办或无临期事项。',file=sys.stderr)
        return 1

if __name__=='__main__':sys.exit(main())
