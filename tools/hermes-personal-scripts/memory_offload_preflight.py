# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""Read-only wake gate for the existing memory-offload workflow.

No migration, memory edits, database writes or delivery. Nonzero means the
inputs are unavailable/invalid, never a clean empty batch. Scheduler failures
must not be followed by commit/emit (enforced by the task prompt).

v2 (2026-12-20): bind the gate to three things and output them:
  - source_sha256: sha256 of MEMORY.md bytes read by this preflight;
  - target: scope-recall installation_id / data_directory and SQLite
    readability (must belong to the same HERMES_HOME);
  - receipt: offload state digest, last emit/commit record, allowlist and
    migrated/backup evidence.
Emitted labels whose current block no longer matches the digest recorded at
emit time (or whose source changed since a source-bound emit) are not counted
as pending verification. If such stale labels are the only reason a wake
would happen, the gate fails closed with action=input_failed / rc=2 instead of
waking on stale labels.

Home resolution is shared with memory_offload.py:
HERMES_HOME -> LOCALAPPDATA/hermes -> [本地路径]
"""
import hashlib
import json
import os
from pathlib import Path
import re
import sys


def hermes_home():
    raw = (os.environ.get('HERMES_HOME') or '').strip()
    if raw:
        return Path(os.path.expanduser(raw))
    local = (os.environ.get('LOCALAPPDATA') or '').strip()
    if local:
        return Path(local) / 'hermes'
    return Path.home() / 'AppData/Local/hermes'


def read_object(path, *, optional=False):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        if optional:
            return {}
        raise
    if not isinstance(data, dict):
        raise ValueError('Expected a JSON object')
    return data


def sha256_bytes(blob):
    return hashlib.sha256(blob).hexdigest()


def _norm_path(path):
    return os.path.normcase(os.path.abspath(str(path)))


def inspect_target(home):
    """Verify the scope-recall target belongs to this home and is readable."""
    home = Path(home)
    base = home / 'scope-recall'
    inst_path = base / 'installation.json'
    db_path = base / 'memory.sqlite3'
    info = {'installation_id': None, 'data_directory': str(base),
            'database': str(db_path), 'agent_id': None, 'schema_version': None,
            'database_bytes': None, 'readable': False}
    try:
        inst = read_object(inst_path)
    except (FileNotFoundError, OSError) as exc:
        raise ValueError(f'目标安装文件不可读：{inst_path}（{type(exc).__name__}）')
    iid = inst.get('installation_id')
    data_dir = inst.get('data_directory')
    if not isinstance(iid, str) or not iid.strip():
        raise ValueError('目标安装缺少 installation_id')
    if not isinstance(data_dir, str) or not data_dir.strip():
        raise ValueError('目标安装缺少 data_directory')
    if _norm_path(data_dir) != _norm_path(base):
        raise ValueError(f'目标 data_directory 与当前 HERMES_HOME 不一致：{data_dir}')
    try:
        st = db_path.stat()
        with open(db_path, 'rb') as fh:
            header = fh.read(16)
    except OSError as exc:
        raise ValueError(f'目标库不可读：{db_path}（{type(exc).__name__}）')
    if header != b'SQLite format 3\x00':
        raise ValueError('目标库文件头不是 SQLite')
    info.update({'installation_id': iid.strip(), 'data_directory': data_dir,
                 'agent_id': inst.get('agent_id'),
                 'schema_version': inst.get('schema_version'),
                 'database_bytes': st.st_size, 'readable': True})
    return info


def _latest(values):
    vals = sorted(v for v in values if isinstance(v, str) and v)
    return vals[-1] if vals else None


def inspect_receipt(home, cfg, state, state_present, state_sha256):
    emitted = state.get('emitted', {}) if isinstance(state, dict) else {}
    deleted = state.get('deleted', []) if isinstance(state, dict) else []
    migrated = cfg.get('migrated') if isinstance(cfg.get('migrated'), list) else []
    backup = cfg.get('backup_of_memory') if isinstance(cfg.get('backup_of_memory'), str) else None
    backup_exists = bool(backup) and (Path(home) / 'memories' / backup).is_file()
    allow = state.get('allowlist') if isinstance(state.get('allowlist'), dict) else None
    last_emit = state.get('last_emit') if isinstance(state.get('last_emit'), dict) else None
    last_commit = state.get('last_commit') if isinstance(state.get('last_commit'), dict) else None
    return {
        'state_present': state_present,
        'state_sha256': state_sha256,
        'emitted_count': len(emitted) if hasattr(emitted, '__len__') else 0,
        'deleted_count': len(deleted) if hasattr(deleted, '__len__') else 0,
        'latest_emitted_at': _latest(emitted.values()) if isinstance(emitted, dict) else None,
        'last_emit': last_emit,
        'last_commit': last_commit,
        'allowlist': allow,
        'backup_of_memory': backup,
        'backup_of_memory_exists': backup_exists,
        'migrated_count': len(migrated),
        'latest_migrated_at': _latest(m.get('migrated_at') for m in migrated
                                       if isinstance(m, dict)),
    }


def evaluate(home, candidates_file=None, state_file=None):
    home = Path(home)
    candidates_file = Path(candidates_file or home / 'skills/ops/memory-slimming/scripts/offload_candidates.json')
    state_file = Path(state_file or home / 'cron/lawyer-status/memory-offload-state.json')
    cfg = read_object(candidates_file)
    candidates = cfg.get('candidates')
    if not isinstance(candidates, list) or any(not isinstance(x, str) or not x.strip() for x in candidates):
        raise ValueError('Invalid candidates list')
    target = inspect_target(home)
    state_present = state_file.exists()
    state_bytes = b''
    if state_present:
        state_bytes = state_file.read_bytes()
        state = json.loads(state_bytes.decode('utf-8-sig'))
        if not isinstance(state, dict):
            raise ValueError('Invalid offload state')
    else:
        state = {}
    emitted = state.get('emitted', {})
    deleted = state.get('deleted', [])
    if not isinstance(emitted, dict) or not isinstance(deleted, list):
        raise ValueError('Invalid offload state')
    emitted_sha = state.get('emitted_sha256') if isinstance(state.get('emitted_sha256'), dict) else {}
    state_source = state.get('source_sha256') if isinstance(state.get('source_sha256'), str) else None

    mem_path = home / 'memories/MEMORY.md'
    raw_bytes = mem_path.read_bytes()
    source_sha256 = sha256_bytes(raw_bytes)
    text_raw = raw_bytes.decode('utf-8')
    crlf = '\r\n' in text_raw
    lone_lf = text_raw.count('\n') - text_raw.count('\r\n')
    if crlf and lone_lf > 0:
        raise ValueError('MEMORY.md 混合行尾：先统一行尾类型')
    sep = '\r\n§\r\n' if crlf else '\n§\n'
    blocks = text_raw.split(sep)
    labels = [next((x.strip() for x in b.splitlines() if x.strip()), '') for b in blocks]
    digests = [sha256_bytes(b.encode('utf-8')) for b in blocks]

    deleted_set = set(x for x in deleted if isinstance(x, str))
    live = [x for x in labels if any(x.startswith(p) for p in candidates) and x not in deleted_set]
    pending, stale_emitted, unbound = [], [], []
    for lab, dig in zip(labels, digests):
        if lab not in emitted or lab in deleted_set:
            continue
        recorded = emitted_sha.get(lab)
        if isinstance(recorded, str) and recorded:
            if recorded == dig:
                pending.append(lab)
            else:
                stale_emitted.append({'label': lab[:80], 'reason': 'block_changed_after_emit',
                                      'recorded_sha256': recorded, 'current_sha256': dig})
        elif state_source is not None:
            if state_source == source_sha256:
                pending.append(lab)
            else:
                stale_emitted.append({'label': lab[:80], 'reason': 'source_changed_since_emit'})
        else:
            pending.append(lab)
            unbound.append(lab)

    wake = bool(live or pending)
    if wake:
        action = 'pending_verification' if pending else 'authorized_batch'
    elif stale_emitted:
        action = 'input_failed'
    else:
        action = 'stale_allowlist' if candidates else 'empty_batch'
    if action == 'input_failed':
        reason = (f'来源摘要与吐字回执不一致：{len(stale_emitted)} 条 emitted 条目在当前 MEMORY.md 中'
                  '已改写（或状态无摘要绑定），不能按旧标签唤醒/迁移；请人工核查后重跑 --emit，'
                  '本轮禁止commit/emit')
    elif wake:
        reason = '仅处理现有授权名单；有待核验记录继续，不扩名单、不迁移'
    else:
        reason = '本批无在册待迁及待核验条目，正常等待新授权；不改记忆'

    state_sha256 = sha256_bytes(state_bytes) if state_present else None
    receipt = inspect_receipt(home, cfg, state, state_present, state_sha256)
    result = {
        'wakeAgent': wake,
        'action': action,
        'authorized_live_count': len(live),
        'pending_verification_count': len(pending),
        'candidate_count': len(candidates),
        'source_sha256': source_sha256,
        'target': target,
        'receipt': receipt,
        'binding': {
            'state_present': state_present,
            'state_source_sha256': state_source,
            'source_matches_state': (state_source == source_sha256) if state_source else None,
            'emitted_digest_bound': bool(emitted_sha),
            'pending_labels': [l[:80] for l in pending],
            'stale_emitted_count': len(stale_emitted),
            'stale_emitted': stale_emitted[:20],
            'unbound_legacy_count': len(unbound),
        },
        'reason': reason,
    }
    if action == 'input_failed':
        result['fail'] = True
    return result


def main():
    home = hermes_home()
    try:
        r = evaluate(home)
    except (OSError, ValueError, UnicodeError) as exc:
        print(json.dumps({'wakeAgent': False, 'action': 'input_failed', 'fail': True,
                          'reason': f'前置读取失败：{type(exc).__name__}：{str(exc)[:200]}；禁止commit/emit，不能判无事'},
                         ensure_ascii=False))
        return 2
    print(json.dumps(r, ensure_ascii=False))
    return 2 if r.get('fail') else 0


if __name__ == '__main__':
    sys.exit(main())
