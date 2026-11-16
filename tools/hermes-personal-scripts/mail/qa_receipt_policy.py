# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""Review-receipt policy and draft generation. No review or sending occurs here."""
import hashlib
import json
from pathlib import Path
import re

TIERS = ('light', 'standard', 'complex')
PLACEHOLDER = re.compile(r'待填写|待补|占位|_{2,}|<[^>]+>|\b(?:TODO|TBD)\b', re.I)


def _object(path):
    value = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(value, dict):
        raise ValueError('必须为 JSON 对象：' + str(path))
    return value


def _tier(value):
    if value is not None and value not in TIERS:
        raise ValueError('review_tier 无效：' + str(value))
    return value


def resolve_review_tier(folder, bound, requested=None, reason=''):
    """Explicit light/standard needs a reason; recorded complex is sticky."""
    folder = Path(folder).resolve()
    declarations = []
    gp = Path(bound['gate_path'])
    gate = _object(gp)
    declarations.append(_tier(gate.get('review_tier')))
    for artifact in bound.get('artifacts', []):
        if artifact['role'] == 'ledger':
            ledger = _object(artifact['path'])
            declarations.append(_tier(ledger.get('review_tier')))
            metadata = ledger.get('metadata') or {}
            if not isinstance(metadata, dict):
                raise ValueError('台账 metadata 必须为对象')
            declarations.append(_tier(metadata.get('review_tier')))
    receipt = folder/'_处理回执.json'
    if receipt.exists():
        declarations.append(_tier(_object(receipt).get('review_tier')))
    requested = _tier(requested)
    if requested in ('light', 'standard'):
        if len(reason.strip()) < 8 or PLACEHOLDER.search(reason):
            raise ValueError('轻档或普通档须提供 --tier-reason（不少于8字的真实范围理由）')
    if 'complex' in declarations:
        if requested and requested != 'complex':
            raise ValueError('台账、门禁或既有回执已定复杂档，不得降级绕过独立复核')
        return 'complex'
    if requested:
        return requested
    explicit = [t for t in declarations if t]
    if explicit:
        return max(explicit, key=TIERS.index)
    # Formal contract work without a recorded tier fails closed.
    return 'complex' if bound.get('profile') in ('contract', 'contract_review') else 'standard'


SELF_CHECK = re.compile(r'同会话自检|非独立复核|独立上下文[：:][ \t]*否')


def _after_colon(line):
    for mark in ('：', ':'):
        if mark in line:
            return line.split(mark, 1)[1]
    return ''


def independence_problems(text):
    """Minimum declarations. Checks the two header fields, not body narration.

    Rejects: empty identity, bare "独立上下文：是" with no reviewer, self-check
    declared in either header line, and any explicit 独立上下文：否.
    """
    problems = []
    reviewer = re.search(r'^.*复核方[：:][^\n]*$', text, re.M)
    execution = re.search(r'^.*独立执行记录[：:][^\n]*$', text, re.M)
    header = ' '.join(x.group() for x in (reviewer, execution) if x)
    if not reviewer or PLACEHOLDER.search(reviewer.group()):
        problems.append('复核方仍有占位或缺失')
    if not execution or PLACEHOLDER.search(execution.group()):
        problems.append('独立执行记录仍有占位或缺失')
    if reviewer:
        line = reviewer.group()
        ident = re.sub(r'独立上下文.*$', '', _after_colon(line)).strip(' 　，,；;')
        if len(re.sub(r'\s', '', ident)) < 2:
            problems.append('复核方身份为空：只写“独立上下文：是”不算复核方')
        if not re.search(r'独立上下文[：:][ \t]*是', line):
            problems.append('须在复核方字段明确声明独立上下文：是')
    if execution:
        after = _after_colon(execution.group())
        if len(re.sub(r'\s', '', after)) < 4:
            problems.append('独立执行记录为空')
    if SELF_CHECK.search(header):
        problems.append('头部字段声明同会话自检或独立上下文为否')
    return problems


def build_qa_template(folder, gate_path=None):
    """Make a pending draft. Optional gate supplies hashes, never a verdict."""
    folder = Path(folder).resolve()
    rows = []
    material = '待填写'
    scope = '待填写材料范围、清点表与阅读凭据'
    if gate_path:
        gp = Path(gate_path).resolve()
        if not gp.is_relative_to(folder):
            raise ValueError('门禁必须位于本案目录内')
        gate = _object(gp)
        recorded = gate.get('artifact_hashes') or {}
        if not isinstance(recorded, dict):
            raise ValueError('门禁 artifact_hashes 必须为对象')
        for field, key in (('path','document'), ('source','source'),
                           ('expected','clean'), ('ledger','ledger')):
            if not gate.get(field):
                continue
            p = Path(gate[field])
            p = (p if p.is_absolute() else folder/p).resolve()
            if not p.is_relative_to(folder) or not p.is_file():
                raise ValueError('模板输入文件不在本案内或不存在：' + field)
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            wanted = recorded.get(key)
            if field == 'path':
                wanted = wanted or gate.get('sha256')
            if not wanted or digest != wanted:
                raise ValueError('模板输入与门禁摘要不符：' + field)
            rows.append('| %s | `%s` | %s |' % (field, p.relative_to(folder), digest))
        mb = gate.get('material_binding') or {}
        if not isinstance(mb, dict):
            raise ValueError('material_binding 必须为对象')
        material = mb.get('material_snapshot_sha256') or '待填写'
        scope = str(mb.get('scope_root') or scope)
    if not rows:
        rows = ['| path／source／expected／ledger（适用角色逐项填） | 待填写 | 待填写 |']
    return '\n'.join([
        '# 独立复核记录（未完成骨架，不是通过凭据）', '',
        '复核方：待填写（模型；独立上下文：待填写）',
        '独立执行记录：待填写实际会话ID、子代理ID或可定位调用凭据',
        '材料范围：' + scope,
        '材料集合摘要（materials）：' + material,
        '复核结论：待复核。', '',
        '## 被核版本',
        '| 角色 | 文件 | SHA-256 |', '|---|---|---|', *rows, '',
        '## 独立应查项（先凭原件和目标列出，再读候选稿）',
        '待填写：事实、证据、法律、反向检验、逻辑、文书与交付各项适用范围。', '',
        '## 实际提问与执行凭据', '待填写原始提问、实际覆盖范围和记录位置。', '',
        '## 发现、处置与复检',
        '| 编号 | 位置与依据 | 问题 | 处置及理由 | 复检状态 |',
        '|---|---|---|---|---|', '| 待填写 | | | | |', '',
        '## 未覆盖事项与保留意见', '待填写；有遗留按原结论保留，不得改写为通过。', '',
        '## 结论填报规则',
        '由独立复核方实际完成后替换上方待复核结论。只有实际通过才写独立结论行。',
        '有实质阻断、未完成复检或仅自检时不可升级 qa_passed。',
        '生成骨架不代表派发了复核，也不代表门禁已通过。',
        '最后保存并完成复核后，重跑绑定本记录的门禁，再用 --qa 登记；不得改旧结论冒充新版复核。', '',
    ])
