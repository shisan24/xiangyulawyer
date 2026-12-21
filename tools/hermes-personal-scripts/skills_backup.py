# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
"""
每日技能备份脚本
- 检查技能真源（%LOCALAPPDATA%/hermes/skills）是否有变化
- 有变化则创建 tar.gz 备份（含机器标记）
- 保留最近 7 个【有效】备份；默认只列轮换候选、不删除任何旧备份，
  只有显式 --prune 才在“新备份已通过 tar 完整性校验”后删除最旧有效份；
  损坏/无效备份不计入有效份、不参与轮换、绝不被当作可删有效份，
  可用 --quarantine-invalid 移入 _invalid/（默认只报告，不动文件）
- 不跟随 junction / 符号链接目录；链接记录在 *.manifest.json 中

2026-12-20 修复（J19）：
- 旧逻辑按文件名排序直接 os.remove 第 8 份之后的旧备份，曾删除可用旧份而保留损坏件；
  现在先写 .tmp、全量读取校验（tar 可读、文件数一致、必要 SKILL.md 存在）后原子改名，
  并写 *.manifest.json（含 sha256 与 junction 清单）。默认不删任何已有备份。
"""
import os, tarfile, datetime, glob, hashlib, socket, json, re, sys, argparse

# 2026-07-31: 本机目录 已废弃删除，技能真源迁移到 AppData\Local\hermes\skills
HERMES_HOME = os.environ.get('HERMES_HOME') or os.path.join(os.path.expanduser("~"), "AppData", "Local", "hermes")
SKILLS_DIR = os.path.join(HERMES_HOME, "skills")
SYNC_DIR = os.environ.get('SKILLS_BACKUP_DIR') or os.path.join('[本地路径]', '技能日备份')
BACKUP_PREFIX = "skills-backup-"
MAX_BACKUPS = 7
INVALID_DIR_NAME = "_invalid"
HOSTNAME = socket.gethostname()

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400


def _unlink(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _is_link_or_junction(path):
    """符号链接 / Windows junction（reparse point）检测；Python 3.11 无 os.path.isjunction。"""
    try:
        if os.path.islink(path):
            return True
        if hasattr(os.path, "isjunction") and os.path.isjunction(path):
            return True
        st = os.lstat(path)
        return bool(getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return False


def _link_target(path):
    try:
        return os.readlink(path)
    except OSError:
        return ""


def walk_skills(root):
    """遍历技能目录：不跟随 junction / 符号链接目录，产出 (root, files, links)。

    links 为 [(相对路径, 目标)]，会写入 manifest 供审计；contents 不被打包。
    """
    for cur, dirs, files in os.walk(root, followlinks=False):
        kept = []
        links = []
        for d in sorted(dirs):
            if d.startswith('.') or d == '__pycache__':
                continue
            fp = os.path.join(cur, d)
            if _is_link_or_junction(fp):
                links.append((os.path.relpath(fp, root).replace(os.sep, "/"), _link_target(fp)))
                continue
            kept.append(d)
        dirs[:] = kept
        yield cur, files, links


def update_machine_marker():
    """更新机器标记 — 委托给 machine_detect.py（统一入口）。
    cron 环境下 sys.executable 可能是 pythonw.exe（无窗口版），
    子进程调用会超时卡死，故显式替换为 python.exe 并捕获超时。"""
    import subprocess
    detect_script = os.path.join(HERMES_HOME, "machine_detect.py")
    if os.path.exists(detect_script):
        import subprocess as _sp
        py_exe = sys.executable.replace("pythonw", "python")
        try:
            _sp.run([py_exe, detect_script], timeout=15,
                    stdout=_sp.DEVNULL, stderr=_sp.DEVNULL,
                    creationflags=0x08000000 if os.name == "nt" else 0)
        except (_sp.TimeoutExpired, Exception) as e:
            print(f"  [WARN] machine_detect.py skipped: {type(e).__name__}")
    else:
        # fallback: minimal marker
        marker = {
            "hostname": HOSTNAME,
            "last_active": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "last_backup": None,
        }
        os.makedirs(SYNC_DIR, exist_ok=True)
        with open(os.path.join(SYNC_DIR, ".machine_marker.json"), "w", encoding="utf-8") as f:
            json.dump(marker, f, ensure_ascii=False, indent=2)


def get_skills_hash():
    hasher = hashlib.md5()
    for root, files, links in walk_skills(SKILLS_DIR):
        for rel, target in links:
            hasher.update(("J:" + rel + "->" + target).encode())
        for f in sorted(files):
            fp = os.path.join(root, f)
            if _is_link_or_junction(fp):
                continue
            try:
                rel = os.path.relpath(fp, SKILLS_DIR)
                st = os.stat(fp)
                hasher.update(rel.encode())
                hasher.update(str(st.st_size).encode())
                hasher.update(str(st.st_mtime_ns).encode())
            except (FileNotFoundError, OSError):
                continue  # file disappeared between walk and stat
    return hasher.hexdigest()


def get_latest_backup_hash():
    hash_file = os.path.join(SYNC_DIR, ".backup_hash")
    if os.path.exists(hash_file):
        with open(hash_file, "r") as f:
            return f.read().strip()
    return ""


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_backup(path):
    """完整校验一份 tar.gz：必须能顺序读完所有成员、有文件、有 SKILL.md。

    返回 (ok, reason, stats)。有同名校验清单且 sha256/大小吻合时可直接信任清单。
    """
    if not os.path.isfile(path):
        return False, "文件不存在", {}
    mpath = path + ".manifest.json"
    if os.path.exists(mpath):
        try:
            with open(mpath, "r", encoding="utf-8") as f:
                m = json.load(f)
            if (m.get("verified") is True
                    and m.get("size_bytes") == os.path.getsize(path)
                    and m.get("sha256") == file_sha256(path)
                    and m.get("files", 0) > 0
                    and m.get("skill_md", 0) > 0):
                return True, "", {"files": m.get("files", 0), "skill_md": m.get("skill_md", 0)}
        except Exception:
            pass  # 清单坏了就退回全量读取校验
    try:
        files = 0
        skill_md = 0
        with tarfile.open(path, "r|gz") as tar:
            for member in tar:
                if not member.isfile():
                    continue
                f = tar.extractfile(member)
                if f is None:
                    return False, f"成员无法读取: {member.name}", {}
                while f.read(1024 * 1024):
                    pass
                files += 1
                norm_name = member.name.replace("\\", "/")
                if norm_name == "SKILL.md" or norm_name.endswith("/SKILL.md"):
                    skill_md += 1
        if files == 0:
            return False, "归档内没有文件", {}
        if skill_md == 0:
            return False, "归档内缺少 SKILL.md", {}
        return True, "", {"files": files, "skill_md": skill_md}
    except Exception as e:
        return False, f"{type(e).__name__}: {e}", {}


def list_backups():
    return sorted(glob.glob(os.path.join(SYNC_DIR, f"{BACKUP_PREFIX}*.tar.gz")))


def create_backup():
    os.makedirs(SYNC_DIR, exist_ok=True)
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    short_host = HOSTNAME.replace(" ", "-")[:20]
    name = f"{BACKUP_PREFIX}{timestamp}-{short_host}.tar.gz"
    path = os.path.join(SYNC_DIR, name)
    tmp = path + ".tmp"
    file_count = 0
    total_bytes = 0
    junctions = []
    try:
        with tarfile.open(tmp, "w:gz") as tar:
            for root, files, links in walk_skills(SKILLS_DIR):
                junctions.extend(links)
                for f in sorted(files):
                    full = os.path.join(root, f)
                    if _is_link_or_junction(full):
                        continue
                    rel = os.path.relpath(full, SKILLS_DIR).replace(os.sep, "/")
                    tar.add(full, arcname=rel)
                    try:
                        total_bytes += os.path.getsize(full)
                    except OSError:
                        pass
                    file_count += 1
    except Exception as e:
        _unlink(tmp)
        print(f"  [ERROR] 写临时备份失败: {type(e).__name__}: {e}")
        return None

    ok, reason, stats = verify_backup(tmp)
    if ok and stats.get("files") != file_count:
        ok, reason = False, f"归档文件数不符: {stats.get('files')} != {file_count}"
    if not ok:
        _unlink(tmp)
        print(f"  [ERROR] 新备份未通过完整性校验（{reason}），已丢弃；旧备份未动")
        return None

    try:
        os.replace(tmp, path)
    except OSError as e:
        _unlink(tmp)
        print(f"  [ERROR] 临时备份改名失败: {e}")
        return None

    size_bytes = os.path.getsize(path)
    manifest = {
        "backup": name,
        "created": datetime.datetime.now().isoformat(timespec="seconds"),
        "files": file_count,
        "skill_md": stats.get("skill_md", 0),
        "size_bytes": size_bytes,
        "total_bytes": total_bytes,
        "sha256": file_sha256(path),
        "verified": True,
        "junctions": [{"path": r, "target": t} for r, t in junctions],
    }
    mpath = path + ".manifest.json"
    mtmp = mpath + ".tmp"
    try:
        with open(mtmp, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        os.replace(mtmp, mpath)
    except OSError as e:
        _unlink(mtmp)
        print(f"  [WARN] 写入 manifest 失败（备份本体有效）: {e}")

    return {
        "name": name, "path": path, "files": file_count,
        "size_kb": size_bytes // 1024, "junctions": len(junctions),
    }


def track_versions(backup_name):
    """记录每个技能的 SKILL.md 前 5 行（name + version），用于版本追踪"""
    versions = {"_backup": backup_name, "_time": datetime.datetime.now().isoformat()}
    skills_dir = SKILLS_DIR
    for root, files, _links in walk_skills(skills_dir):
        if "SKILL.md" in files:
            md = os.path.join(root, "SKILL.md")
            try:
                with open(md, "r", encoding="utf-8") as f:
                    head = "".join(f.readlines()[:5])
                # Extract name and version from YAML frontmatter
                name_match = re.search(r"name:\s*(.+)", head)
                ver_match = re.search(r"version:\s*(.+)", head)
                skill_name = name_match.group(1).strip() if name_match else os.path.basename(root)
                skill_ver = ver_match.group(1).strip() if ver_match else "?"
                rel = os.path.relpath(root, skills_dir)
                versions[rel] = {"name": skill_name, "version": skill_ver}
            except Exception:
                pass
    vpath = os.path.join(SYNC_DIR, "skills_versions.json")
    vtmp = vpath + ".tmp"
    try:
        with open(vtmp, "w", encoding="utf-8") as f:
            json.dump(versions, f, ensure_ascii=False, indent=2)
        os.replace(vtmp, vpath)
    except OSError:
        _unlink(vtmp)
    return vpath


def rotate_backups(new_path, prune=False, quarantine_invalid=False):
    """轮换：默认仅列候选不删除；--prune 只在验证新备份完整后删除最旧有效份。

    损坏/无效备份：不计入有效份、不参与轮换、不会被当作“可删旧份”删除；
    --quarantine-invalid 时移入 _invalid/。
    """
    backups = list_backups()
    valid, invalid = [], []
    for p in backups:
        ok, reason, stats = verify_backup(p)
        if ok:
            valid.append(p)
        else:
            invalid.append((p, reason))
    for p, reason in invalid:
        print(f"  [INVALID] {os.path.basename(p)} — {reason}（不计入有效备份、不参与轮换）")
    if quarantine_invalid and invalid:
        qdir = os.path.join(SYNC_DIR, INVALID_DIR_NAME)
        os.makedirs(qdir, exist_ok=True)
        for p, _ in invalid:
            try:
                os.replace(p, os.path.join(qdir, os.path.basename(p)))
                print(f"  Quarantined invalid: {os.path.basename(p)} -> {INVALID_DIR_NAME}/")
            except OSError as e:
                print(f"  [WARN] 隔离失败 {os.path.basename(p)}: {e}")
    if len(valid) <= MAX_BACKUPS:
        return
    excess = len(valid) - MAX_BACKUPS
    if new_path:
        candidates = [p for p in valid if os.path.abspath(p) != os.path.abspath(new_path)][:excess]
    else:
        candidates = valid[:excess]
    if not prune:
        for p in candidates:
            print(f"  Rotate candidate (not deleted; use --prune): {os.path.basename(p)}")
        print(f"  Kept {MAX_BACKUPS} newest valid backups; {len(candidates)} oldest valid listed as candidates, nothing deleted.")
        return
    # 显式 --prune：删除任何旧份之前，再确认新备份完整（tar 可读 + 必要文件齐）
    new_ok, new_reason, new_stats = verify_backup(new_path)
    if not new_ok or new_stats.get("files", 0) <= 0 or new_stats.get("skill_md", 0) <= 0:
        print(f"  [ERROR] --prune refused: new backup not verified ({new_reason or 'incomplete'}); no old backup deleted")
        return
    for p in candidates:
        try:
            os.remove(p)
            print(f"  Removed old (prune): {os.path.basename(p)}")
            _unlink(p + ".manifest.json")
        except OSError as e:
            print(f"  [WARN] 无法删除 {os.path.basename(p)}: {e}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="技能目录备份（默认 dry-run 轮换：只列候选，不删旧备份）")
    ap.add_argument("--prune", action="store_true",
                    help=f"显式删除最旧的有效备份，使有效备份保留 {MAX_BACKUPS} 份（新备份须先通过校验）")
    ap.add_argument("--quarantine-invalid", action="store_true",
                    help=f"把损坏/无效备份移入 {INVALID_DIR_NAME}/（默认只报告，不动文件）")
    args = ap.parse_args(argv)

    update_machine_marker()
    current_hash = get_skills_hash()
    latest_hash = get_latest_backup_hash()
    backups = list_backups()
    latest_ok = False
    if latest_hash and latest_hash == current_hash and backups:
        latest_ok, latest_reason, _ = verify_backup(backups[-1])
        if not latest_ok:
            print(f"  [WARN] 最新备份校验失败（{latest_reason}），将重新生成")
    if latest_hash == current_hash and latest_ok:
        print(f"[{datetime.datetime.now():%H:%M:%S}] [{HOSTNAME}] No changes, skipping")
        if args.quarantine_invalid or args.prune:
            if args.prune:
                print("  No new backup was created; --prune will only list candidates and delete nothing.")
            rotate_backups(None, prune=False, quarantine_invalid=args.quarantine_invalid)
        return 0

    made = create_backup()
    if not made:
        print("[CRON_FAILURE] skills backup failed; .backup_hash not updated")
        return 1
    try:
        with open(os.path.join(SYNC_DIR, ".backup_hash"), "w") as f:
            f.write(current_hash)
    except OSError as e:
        print(f"  [WARN] 写 .backup_hash 失败: {e}")
    print(f"[{datetime.datetime.now():%H:%M:%S}] [{HOSTNAME}] Backup: {made['name']} "
          f"({made['files']} files, {made['size_kb']}KB, junctions skipped: {made['junctions']})")
    rotate_backups(made["path"], prune=args.prune, quarantine_invalid=args.quarantine_invalid)
    track_versions(made["name"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
