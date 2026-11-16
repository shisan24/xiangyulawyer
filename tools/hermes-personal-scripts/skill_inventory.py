# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""只读主库清单：复用实际加载器，不加载插件、其他 profile 或项目技能。"""
from pathlib import Path
import collections
import inspect
import os
import sys


def _loader():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'hermes-agent'))
    from agent import skill_utils
    return skill_utils


def _loader_accepts(su, keyword):
    """Whether the loader's iterator still takes **keyword**; upstream drops it without notice."""
    try:
        params = inspect.signature(su.iter_skill_index_files).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == keyword or p.kind is inspect.Parameter.VAR_KEYWORD for p in params)


def _index_paths(su, root, filename, onerror):
    """Loader's own index files, plus a coverage probe when it no longer reports walk errors.

    Current upstream ``iter_skill_index_files(dir, filename)`` takes no ``onerror``, so an
    unreadable directory would vanish and ``scan_complete`` would read as a clean scan.
    The probe re-walks with the loader's own pruning only to surface those directories;
    the returned list still comes from the loader.
    """
    if _loader_accepts(su, 'onerror'):
        return list(su.iter_skill_index_files(root, filename, onerror=onerror))
    paths = list(su.iter_skill_index_files(root, filename))
    excluded = getattr(su, 'EXCLUDED_SKILL_DIRS', frozenset())
    support = getattr(su, 'SKILL_SUPPORT_DIRS', frozenset())
    for _dirpath, dirnames, filenames in os.walk(str(root), onerror=onerror, followlinks=True):
        has_skill_md = filename in filenames
        dirnames[:] = [d for d in dirnames
                       if d not in excluded and not (has_skill_md and d in support)]
    return paths


def collect_skill_inventory(home, *, _skill_utils=None):
    su = _skill_utils or _loader()
    home = Path(home).resolve()
    root = home/'skills'
    issues, scanned, details = [], [], {}
    if not root.is_dir():
        raise ValueError('技能主目录不存在：'+str(root))
    cfg_path = home/'config.yaml'
    cfg = su.yaml_load(cfg_path.read_text(encoding='utf-8-sig'))
    if cfg is None:
        cfg = {}  # 空配置沿用加载器默认；错误类型的空值不能冒充对象。
    if not isinstance(cfg, dict) or not isinstance(cfg.get('skills', {}), dict):
        raise ValueError('技能配置不是对象')
    disabled = cfg.get('skills', {}).get('disabled', [])
    if not isinstance(disabled, list) or any(not isinstance(x, str) for x in disabled):
        raise ValueError('skills.disabled 必须为名称数组')
    disabled = set(disabled)
    def scan_error(exc):
        issues.append({'code':'scan_unreadable','path':str(exc.filename or root),'detail':str(exc)})
    paths = _index_paths(su, root, 'SKILL.md', scan_error)
    for p in paths:
        try:
            text = p.read_text(encoding='utf-8-sig')
            fm, _ = su.parse_frontmatter(text)
            name = fm.get('name', p.parent.name)
            if not isinstance(name, str) or not name.strip():
                raise ValueError('技能名称不是非空文本')
            if not text.startswith('---') or not fm.get('name') or not isinstance(fm.get('description'), str) or not fm['description'].strip():
                issues.append({'code':'frontmatter_incomplete','path':str(p),'detail':'缺 name/description 或有效 frontmatter'})
            scanned.append({'name':name,'tier':su.TIER_LOCAL,'root':root,'path':p})
            details[str(p)]={'chars':len(text),'platform_matches':su.skill_matches_platform(fm)}
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            issues.append({'code':'skill_unreadable','path':str(p),'detail':str(exc)})
    entries=[]
    for row in su.resolve_skill_catalog(scanned):
        meta=details[str(row['path'])]
        entries.append({'name':row['name'],'path':str(row['path']),
                        'relative_path':row['relative_path'],'load_name':row['load_name'],
                        'status':row['status'],'disabled':su.is_disabled_entry(row,disabled),**meta})
        if row['status']=='ambiguous':
            issues.append({'code':'ambiguous_name','path':str(row['path']),'detail':row['name']})
    return {'scope':'active profile root only; no plugins/external/project/profile expansion',
            'root':str(root),'entries':entries,'issues':issues,
            'scan_complete':not any(x['code'] in ('scan_unreadable','skill_unreadable') for x in issues),
            'configured_disabled':sorted(disabled),
            'counts':{'scanned':len(paths),'read':len(scanned),'distinct_names':len({x['name'] for x in entries}),
                      'resolution':dict(collections.Counter(x['status'] for x in entries)),
                      'static_enabled_windows':sum(x['status']=='unique' and not x['disabled'] and x['platform_matches'] for x in entries)}}
