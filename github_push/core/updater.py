# -*- coding: utf-8 -*-
"""版本与在线更新模块（借鉴 GEO 增长指挥中心的可靠做法）。

版本号规则
----------
版本形如 `主版本.次版本.修订号`，每次修改迭代 1 版（修订号 +1）：
  - 例：1.0.0 → 1.0.1 → 1.0.2 …，1.0.9 之后 → 1.0.10
  - 源码库起点为 1.0.0

版本文件
--------
`version.json`（放软件根目录）：
{
  "version": "1.0.0",
  "changes": [ {"n": 1, "date": "2026-11-13", "desc": "..."} , ... ]
}
每追加一条 changes，版本号按上面的规则自动进位。

「当前版本」用 `data/update_config.json` 里的 `installed_version` 标记，
不是代码版本 —— 这样发新版时不必把代码故意落后一版，检查更新照样能报出新版本。

更新流程
--------
检查更新 → 下载 zip → 校验是 zip → 安全解压（保护名单 + 路径逃逸拦截 + 原子替换）
→ 语法自检（有错就中止，保留原版）→ 写 installed_version → 重启。
"""
import datetime
import fnmatch
import hashlib
import json
import os
import shutil
import tempfile
import urllib.request
import urllib.parse
import zipfile

VERSION_FILE = "version.json"
UPDATE_CONFIG = "update_config.json"

# 永不进入更新包 / 永不被更新覆盖的目录与文件
PROTECT_DIRS = {"data", "logs", "update", "__pycache__", ".git", "build", "dist",
                 "构建", "安装包", "backup", "backups", "回收站", "_trash"}
PROTECT_FILES = {"update_config.json", "*.log", "*.bak", "*.pyc", "*.tmp", "*.zip",
                 "*.key", "cookie.txt", ".session_key"}

# 更新包内允许的文件类型（源码与静态资源）
ALLOW_EXT = {".py", ".html", ".css", ".js", ".json", ".txt", ".md", ".ico", ".png",
             ".jpg", ".svg", ".bat", ".cmd", ".yml", ".yaml"}


# ============================================================ 路径
def app_root():
    """软件根目录（exe 所在目录 / 源码目录）。

    支持环境变量 DYCS_APP_ROOT 覆盖（多实例 / 打包测试用）。
    """
    import sys
    env = os.environ.get("DYCS_APP_ROOT")
    if env:
        return os.path.abspath(env)
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def code_root():
    """业务代码所在目录（更新包覆盖这里）。

    打包态：_internal/app/（app.py / core / templates / static / version.json）
    源码态：项目根目录

    之所以要单独区分：打包后业务代码是以真实文件形式落盘的（不进 PYZ 归档），
    只有覆盖这些文件再重启，新的代码才会真正跑起来 —— 这是在线更新能生效的前提。
    """
    import sys
    env = os.environ.get("DYCS_CODE_DIR")
    if env and os.path.isdir(env):
        return os.path.abspath(env)
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", "")
        for cand in (os.path.join(base, "app"), base):
            if os.path.isdir(os.path.join(cand, "core")):
                return os.path.abspath(cand)
        return os.path.abspath(base)
    return app_root()


def data_dir():
    """数据目录：优先用 desktop.py 传入的环境变量，否则跟随程序根目录。

    不再写死 G 盘 —— 换电脑后版本标记读写、检查更新才能正常工作。
    """
    env = os.environ.get("DOUYIN_APP_DATA")
    if env:
        return os.path.abspath(env)
    return os.path.join(app_root(), "data")


# ============================================================ 版本号计算
def next_version(current, steps=1):
    """每次修改迭代一版：修订号 +steps，逐位进位（1.0.9 → 1.0.10）。"""
    try:
        parts = [int(x) for x in str(current).split(".")]
        while len(parts) < 3:
            parts.append(0)
        major, minor, patch = parts[0], parts[1], parts[2]
    except Exception:
        major, minor, patch = 1, 0, 0
    patch += steps
    return "%d.%d.%d" % (major, minor, patch)


def _bundled_version_file():
    """打包后 version.json 被 PyInstaller 放在 _MEIPASS 里，找不到时回退到它。"""
    import sys
    if not getattr(sys, "frozen", False):
        return ""
    base = getattr(sys, "_MEIPASS", "")
    if not base:
        return ""
    for cand in (os.path.join(base, VERSION_FILE),
                 os.path.join(os.path.dirname(base), VERSION_FILE)):
        if os.path.isfile(cand):
            return cand
    return ""


def read_version(root=None):
    """读取 version.json。"""
    root = root or code_root()
    p = os.path.join(root, VERSION_FILE)
    if not os.path.isfile(p):
        alt = _bundled_version_file()
        if alt:
            p = alt
    if not os.path.isfile(p):
        return {"version": "1.0.0", "changes": []}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        d.setdefault("version", "1.0.0")
        d.setdefault("changes", [])
        return d
    except Exception:
        return {"version": "1.0.0", "changes": []}


def write_version(d, root=None):
    root = root or code_root()
    p = os.path.join(root, VERSION_FILE)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    return d


def bump_version(desc, root=None):
    """记录一次修改并推进版本号（发版时调用）。"""
    root = root or code_root()
    d = read_version(root)
    ch = list(d.get("changes") or [])
    ch.append({"n": len(ch) + 1,
               "date": datetime.date.today().strftime("%Y-%m-%d"),
               "desc": desc})
    d["changes"] = ch
    d["version"] = next_version(d.get("version", "1.0.0"), 1)
    write_version(d, root)
    return d


# ============================================================ 更新配置（installed_version）
def load_update_config():
    p = os.path.join(data_dir(), UPDATE_CONFIG)
    if not os.path.isfile(p):
        return {"installed_version": "", "last_update": "", "update_url": ""}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    d.setdefault("installed_version", "")
    d.setdefault("last_update", "")
    d.setdefault("update_url", "")
    return d


def save_update_config(patch):
    d = load_update_config()
    d.update(patch or {})
    os.makedirs(data_dir(), exist_ok=True)
    p = os.path.join(data_dir(), UPDATE_CONFIG)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    return d


def current_version():
    """这台机器已安装的版本。

    没打过标记 → 认为等于代码版本（全新安装）。
    """
    code = read_version().get("version", "1.0.0")
    inst = load_update_config().get("installed_version")
    return inst or code


# ============================================================ 安全解压
def _hit_protect(name):
    low = name.lower()
    if low in {x.lower() for x in PROTECT_DIRS} or low in {x.lower() for x in PROTECT_FILES}:
        return True
    return any(fnmatch.fnmatchcase(low, p) for p in PROTECT_FILES)


def _safe_parts(name):
    """把 zip 内路径拆成安全段，拒绝绝对路径与 .. 逃逸。"""
    name = name.replace("\\", "/")
    if name.startswith("/") or ":" in name.split("/")[0]:
        return None
    parts = []
    for seg in name.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            return None
        parts.append(seg)
    return parts or None


def extract_bundle(zip_path, root):
    """把更新包安全解压到 root。返回 (写入文件相对路径列表, 跳过数)。

    绝不写到 root 之外；写入用 tmp + os.replace 原子替换，避免留下半截文件。
    """
    root = os.path.abspath(root)
    root_l = root.lower()
    written = []
    skipped = 0
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            parts = _safe_parts(name)
            if not parts:
                skipped += 1
                continue
            if any(_hit_protect(p) for p in parts[:-1]) or _hit_protect(parts[-1]):
                skipped += 1
                continue
            ext = os.path.splitext(parts[-1])[1].lower()
            if ext not in ALLOW_EXT:
                skipped += 1
                continue
            tgt = os.path.abspath(os.path.join(root, *parts))
            if not tgt.lower().startswith(root_l + os.sep):
                skipped += 1
                continue
            if name.endswith("/"):
                os.makedirs(tgt, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(tgt), exist_ok=True)
            tmp = tgt + ".updtmp"
            try:
                with z.open(name) as src, open(tmp, "wb") as out:
                    shutil.copyfileobj(src, out)
                os.replace(tmp, tgt)
                written.append(os.path.relpath(tgt, root))
            except Exception:
                try:
                    os.remove(tmp)
                except Exception:
                    pass
                raise
    return written, skipped


def syntax_check(root, rel_files):
    """对写入的 .py 做语法自检；有错就中止更新（否则软件起不来）。"""
    import py_compile
    bad = []
    for rel in rel_files:
        try:
            py_compile.compile(os.path.join(root, rel), doraise=True)
        except Exception as e:
            bad.append((rel, str(e)[:120]))
    return bad


def download(url, dest, timeout=120):
    """下载更新包（支持 http/https 与本地文件路径）。"""
    if url.startswith("file://"):
        src = url[7:].replace("/", os.sep)
        shutil.copy2(src, dest)
        return dest
    if not url.startswith(("http://", "https://")):
        # 视作本地路径
        if os.path.isfile(url):
            shutil.copy2(url, dest)
            return dest
        raise ValueError("更新源地址无效：%s" % url)
    req = urllib.request.Request(url, headers={"User-Agent": "DouyinCopyStudio/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out)
    return dest


def _backup_files(root, rel_files):
    """备份将要被覆盖的文件，供更新失败时回滚。"""
    backup = {}
    tmpdir = tempfile.mkdtemp(prefix="dycs_bak_")
    for rel in rel_files:
        src = os.path.join(root, rel)
        if os.path.isfile(src):
            # 注意：Windows 上 relpath 返回反斜杠，两种分隔符都要处理
            flat = rel.replace("/", "__").replace("\\", "__")
            dst = os.path.join(tmpdir, flat)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            backup[rel] = dst
    return tmpdir, backup


def _rollback(root, backup, tmpdir):
    """更新失败：把原文件写回去。"""
    for rel, bak in (backup or {}).items():
        try:
            dst = os.path.join(root, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(bak, dst)
        except Exception:
            pass
    shutil.rmtree(tmpdir, ignore_errors=True)


def _legacy_apply_update(url, root=None, progress=None):
    """旧版 zip 更新（已由 GitHub 差异更新取代，保留备用）。"""
    # 默认写到「业务代码目录」——打包态就是 _internal/app，
    # 覆盖那里的 .py / 模板 / 静态文件，重启后新代码才会真正生效。
    root = root or code_root()
    say = progress or (lambda p, m: None)

    tmp = tempfile.mkdtemp(prefix="dycs_upd_")
    zpath = os.path.join(tmp, "bundle.zip")
    backup_dir = None
    backup = {}
    try:
        say(5, "正在下载更新包…")
        download(url, zpath)

        with open(zpath, "rb") as fh:
            magic = fh.read(2)
        if magic != b"PK":
            return {"ok": False, "phase": "error",
                    "message": "更新源返回的不是 zip 更新包，请检查更新源地址"}

        # 先看一眼包里有哪些文件，用于备份
        with zipfile.ZipFile(zpath) as z:
            names = z.namelist()
        candidates = []
        for name in names:
            parts = _safe_parts(name)
            if not parts or name.endswith("/"):
                continue
            if any(_hit_protect(p) for p in parts[:-1]) or _hit_protect(parts[-1]):
                continue
            if os.path.splitext(parts[-1])[1].lower() not in ALLOW_EXT:
                continue
            candidates.append(os.path.relpath(os.path.join(root, *parts), root))

        backup_dir, backup = _backup_files(root, candidates)

        say(35, "正在写入新文件…")
        written, skipped = extract_bundle(zpath, root)
        say(70, "已写入 %d 个文件（跳过 %d 个受保护项）…" % (len(written), skipped))

        # 只对本次写入的 .py 做语法自检：有错就回滚，绝不让软件起不来
        py_files = [w for w in written if w.lower().endswith(".py")]
        bad = syntax_check(root, py_files)
        if bad:
            _rollback(root, backup, backup_dir)
            backup_dir = None
            return {"ok": False, "phase": "error",
                    "message": "新代码有语法错误，已回滚并保留原版本：%s" % str(bad[:3])}

        shutil.rmtree(backup_dir, ignore_errors=True)
        backup_dir = None

        # 记录已安装版本
        ver = read_version(root).get("version", "")
        save_update_config({"installed_version": ver,
                            "last_update": datetime.datetime.now().strftime("%Y-%m-%d %H:%M")})
        say(100, "更新完成，正在重启…")
        return {"ok": True, "phase": "done", "written": len(written), "skipped": skipped,
                "version": ver, "message": "已更新到 v%s" % ver}
    except Exception as e:
        if backup:
            _rollback(root, backup, backup_dir or "")
        return {"ok": False, "phase": "error", "message": "更新失败：%s" % e}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_update(update_url=None):
    """检查更新。

    update_url 指向 manifest.json 或 latest.zip：
    - manifest.json → {"version": "1.1.0", "url": "...", "note": "..."}
    - 直接 zip     → 从包内 VERSION 文件读版本
    """
    cfg = load_update_config()
    url = update_url or cfg.get("update_url") or ""
    code_ver = read_version().get("version", "1.0.0")
    inst_ver = current_version()

    if not url:
        return {"ok": False, "has_update": False, "current": inst_ver,
                "code_version": code_ver,
                "message": "未配置更新源（可在设置中填写更新包地址）"}

    tmp = tempfile.mkdtemp(prefix="dycs_chk_")
    try:
        # 先试 manifest.json
        man = None
        for cand in (url, url.rstrip("/") + "/manifest.json"):
            if not cand.startswith(("http://", "https://")) and not os.path.isfile(cand):
                continue
            try:
                p = os.path.join(tmp, "m.json")
                download(cand, p, timeout=30)
                with open(p, encoding="utf-8") as f:
                    man = json.load(f)
                manifest_url = cand
                break
            except Exception:
                continue

        remote_ver = ""
        pkg_url = url
        note = ""
        if man:
            remote_ver = str(man.get("version") or "")
            pkg_ref = man.get("url") or "latest.zip"
            note = man.get("note") or ""
            if manifest_url.startswith(("http://", "https://")):
                pkg_url = urllib.parse.urljoin(manifest_url, pkg_ref)
            elif os.path.isabs(pkg_ref):
                pkg_url = pkg_ref
            else:
                pkg_url = os.path.abspath(os.path.join(os.path.dirname(manifest_url), pkg_ref))
        else:
            # 直接下 zip 读 VERSION
            p = os.path.join(tmp, "latest.zip")
            download(url, p, timeout=60)
            with zipfile.ZipFile(p) as z:
                if "VERSION" in z.namelist():
                    txt = z.read("VERSION").decode("utf-8", "ignore")
                    for line in txt.splitlines():
                        if line.startswith("version="):
                            remote_ver = line.split("=", 1)[1].strip()
                        elif line.startswith("note="):
                            note = line.split("=", 1)[1].strip()

        if not remote_ver:
            return {"ok": False, "has_update": False, "current": inst_ver,
                    "message": "未能从更新源读取版本号"}

        has = _ver_newer(remote_ver, inst_ver)
        return {"ok": True, "has_update": has, "current": inst_ver,
                "remote_version": remote_ver, "note": note,
                "package_url": pkg_url,
                "message": ("发现新版本 v%s，点击「立即更新」" % remote_ver) if has
                           else ("已是最新版本 v%s" % inst_ver)}
    except Exception as e:
        return {"ok": False, "has_update": False, "current": inst_ver,
                "message": "检查更新失败：%s" % e}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _ver_newer(a, b):
    """a 是否比 b 新。"""
    def key(v):
        try:
            p = [int(x) for x in str(v).split(".")]
            while len(p) < 3:
                p.append(0)
            return p[:3]
        except Exception:
            return [0, 0, 0]
    return key(a) > key(b)


# ============================================================ GitHub 源码库检查更新（差异更新）
# 源码库：https://github.com/itwangbing/douyin_work 的 github_push/ 目录。
# 远端 version.json 结构：
#   {"version": "1.0.10", "changes": [...], "files": {"core/updater.py": "<sha256>", ...}}
# files 不含 version.json 本身（它由更新流程写入）。
GITHUB_REPO = "itwangbing/douyin_work"
GITHUB_BRANCH = "main"
GITHUB_SUBDIR = "github_push"
_RAW_PATH = "%s/%s/%s/{rel}" % (GITHUB_REPO, GITHUB_BRANCH, GITHUB_SUBDIR)

# 多线路：同一个文件可从多条线路下载。国内网络下 raw.githubusercontent.com
# 经常超时/被重置，因此内置若干可用的加速镜像与 CDN，逐条尝试，谁通用谁。
# 每条为 (线路名, URL 模板)，{rel} 会替换为 quote 过的相对路径。
DOWNLOAD_LINES = [
    ("官方", "https://raw.githubusercontent.com/" + _RAW_PATH),
    ("ghfast", "https://ghfast.top/https://raw.githubusercontent.com/" + _RAW_PATH),
    ("CDN", "https://cdn.jsdelivr.net/gh/" + GITHUB_REPO + "@" + GITHUB_BRANCH
     + "/" + GITHUB_SUBDIR + "/{rel}"),
    ("gh-proxy", "https://gh-proxy.com/https://raw.githubusercontent.com/" + _RAW_PATH),
    ("ghproxy", "https://ghproxy.net/https://raw.githubusercontent.com/" + _RAW_PATH),
]

# 保留旧常量（app.py 读取 GITHUB_UPDATE_SOURCE 显示在设置界面）
GITHUB_RAW_BASE = "https://raw.githubusercontent.com/%s/%s/%s/" % (
    GITHUB_REPO, GITHUB_BRANCH, GITHUB_SUBDIR)
REMOTE_VERSION_URL = GITHUB_RAW_BASE + "version.json"
GITHUB_UPDATE_SOURCE = REMOTE_VERSION_URL  # 默认更新源，界面只读，点「编辑」才能改


def _http_get(url, timeout=30, retries=3):
    """单线路 GET（保留作备用）；网络层断开时重试。"""
    import time
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "DouyinCopyStudio/1.0",
                                                       "Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise last


def _line_url(template, rel):
    """把相对路径替换进线路模板，并加时间戳绕过 CDN 缓存。"""
    import time
    url = template.replace("{rel}", urllib.parse.quote(rel, safe="/"))
    sep = "&" if "?" in url else "?"
    return url + sep + "t=" + str(int(time.time()))


def _fetch(rel, timeout=12, retries=2, validator=None, lines=None, total_timeout=50):
    """多线路下载单个文件，返回 (内容 bytes, 线路名)。

    - 上次成功的线路排最前（记在 update_config.json 的 fast_line）。
    - 每条线路内部再重试 retries 次，应对偶发断连。
    - 识别「返回网页/空内容」这类假成功，避免把 HTML 当更新包写进去。
    - total_timeout：所有线路的总时间预算，防止网络极差时卡上几分钟。
    - 全部失败抛 RuntimeError，摘要里列出各线路错误，方便定位。
    """
    import time
    cfg = load_update_config()
    fast = (cfg.get("fast_line") or "").strip()
    use_lines = list(lines or DOWNLOAD_LINES)
    if fast:
        use_lines.sort(key=lambda x: 0 if x[0] == fast else 1)
    errors = []
    deadline = time.time() + total_timeout
    for name, template in use_lines:
        if time.time() >= deadline:
            errors.append("已达总时间上限，停止尝试剩余线路")
            break
        url = _line_url(template, rel)
        for attempt in range(retries):
            if time.time() >= deadline:
                break
            try:
                req = urllib.request.Request(url, headers={
                    "User-Agent": "DouyinCopyStudio/1.0",
                    "Cache-Control": "no-cache",
                })
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = resp.read()
                if not data:
                    raise ValueError("返回内容为空")
                head = data[:200].lstrip().lower()
                if head.startswith(b"<!doctype") or head.startswith(b"<html"):
                    raise ValueError("返回的是网页而非文件内容")
                if validator and not validator(data):
                    raise ValueError("内容校验未通过")
                if (cfg.get("fast_line") or "") != name:
                    save_update_config({"fast_line": name})
                return data, name
            except Exception as e:
                errors.append("%s[%d]: %s" % (name, attempt + 1, str(e)[:70]))
                if attempt + 1 < retries:
                    time.sleep(0.6 * (attempt + 1))
    raise RuntimeError("已尝试 %d 条线路均失败：%s" % (len(use_lines), "; ".join(errors[:6])))


def fetch_remote_manifest():
    """读取 GitHub 上的 version.json（多线路 + 格式校验）。"""
    def valid(data):
        try:
            d = json.loads(data.decode("utf-8"))
        except Exception:
            return False
        return bool(d.get("version")) and isinstance(d.get("files"), dict)

    raw, _line = _fetch("version.json", validator=valid)
    return json.loads(raw.decode("utf-8"))


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _allowed_rel(rel):
    """相对路径是否允许更新：安全、非保护、类型在白名单内。"""
    parts = _safe_parts(rel)
    if not parts:
        return None
    if any(_hit_protect(p) for p in parts):
        return None
    if os.path.splitext(parts[-1])[1].lower() not in ALLOW_EXT:
        return None
    return parts


def diff_files(root, manifest):
    """只返回本地缺失或哈希不同的文件（相对路径列表）。"""
    changed = []
    for rel, want in (manifest.get("files") or {}).items():
        parts = _allowed_rel(rel)
        if not parts:
            continue
        local = os.path.join(root, *parts)
        if not os.path.isfile(local) or file_sha256(local) != str(want).lower():
            changed.append(rel)
    return changed


def check_github_update():
    """检查更新：读远端版本号，只有比本机新才列出差异文件。"""
    inst = current_version()
    try:
        man = fetch_remote_manifest()
    except Exception as e:
        return {"ok": False, "has_update": False, "current": inst,
                "message": "检查更新失败：多条下载线路均无法连接，可能是当前网络访问 GitHub 受限。"
                           "请稍后重试或换网络。详情：%s" % e}
    remote = str(man["version"])
    has = _ver_newer(remote, inst)
    changed = diff_files(code_root(), man) if has else []
    return {"ok": True, "has_update": has, "current": inst,
            "remote_version": remote, "changed_files": changed,
            "message": ("发现新版本 v%s，共 %d 个文件有变化，点击「立即更新」"
                        % (remote, len(changed))) if has
                       else ("已是最新版本 v%s" % inst)}


def apply_github_update(expected_version=None, progress=None):
    """立即更新：核对版本号 → 只下载有变化的文件 → 校验哈希 → 写入 → 语法自检。

    expected_version：检查更新时看到的版本号。远端版本若已变化，要求重新检查，
    避免按旧清单更新。数据目录与受保护文件不会被写入。
    """
    say = progress or (lambda p, m: None)
    root = code_root()
    tmp = tempfile.mkdtemp(prefix="dycs_gh_")
    backup_dir = tempfile.mkdtemp(prefix="dycs_gh_bak_")
    written = []
    backup = {}
    try:
        say(3, "核对源码库版本…")
        man = fetch_remote_manifest()
        remote = str(man["version"])
        if expected_version and remote != str(expected_version):
            return {"ok": False, "phase": "error",
                    "message": "源码库版本已变为 v%s，与检查时的 v%s 不一致，请重新检查更新"
                               % (remote, expected_version)}
        inst = current_version()
        if not _ver_newer(remote, inst):
            return {"ok": False, "phase": "error", "has_update": False,
                    "message": "当前已是最新版本 v%s，无需更新" % inst}

        changed = diff_files(root, man)
        downloaded = {}
        for i, rel in enumerate(changed):
            say(5 + int(60 * i / max(len(changed), 1)),
                "下载 %s（%d/%d）" % (rel, i + 1, len(changed)))
            data, line = _fetch(rel, timeout=30)
            if hashlib.sha256(data).hexdigest() != str(man["files"][rel]).lower():
                raise ValueError("文件校验失败（哈希不一致，线路 %s）：%s" % (line, rel))
            p = os.path.join(tmp, str(i))
            with open(p, "wb") as f:
                f.write(data)
            downloaded[rel] = p

        # 备份将被覆盖的文件，失败时回滚
        for i, rel in enumerate(changed):
            local = os.path.join(root, *_allowed_rel(rel))
            if os.path.isfile(local):
                bak = os.path.join(backup_dir, str(i))
                shutil.copy2(local, bak)
                backup[rel] = bak

        say(75, "写入新文件…")
        for rel in changed:
            tgt = os.path.join(root, *_allowed_rel(rel))
            os.makedirs(os.path.dirname(tgt), exist_ok=True)
            shutil.copyfile(downloaded[rel], tgt + ".updtmp")
            os.replace(tgt + ".updtmp", tgt)
            written.append(rel)

        bad = syntax_check(root, [r for r in written if r.lower().endswith(".py")])
        if bad:
            raise RuntimeError("新代码有语法错误：%s" % str(bad[:3]))

        write_version(man, root)  # 同步本地 version.json（与源码库一致）
        save_update_config({"installed_version": remote,
                            "last_update": datetime.datetime.now().strftime("%Y-%m-%d %H:%M")})
        say(100, "更新完成，正在重启…")
        return {"ok": True, "phase": "done", "version": remote, "updated": len(changed),
                "message": "已更新到 v%s（更新 %d 个文件）" % (remote, len(changed))}
    except Exception as e:
        # 回滚：已备份的恢复原文件；新增的文件删除
        for rel in written:
            if rel in backup:
                try:
                    shutil.copy2(backup[rel], os.path.join(root, *_allowed_rel(rel)))
                except Exception:
                    pass
            else:
                try:
                    os.remove(os.path.join(root, *_allowed_rel(rel)))
                except Exception:
                    pass
        return {"ok": False, "phase": "error", "message": "更新失败，已回滚：%s" % e}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(backup_dir, ignore_errors=True)


def restart_app():
    """重启软件（更新后调用）。"""
    import subprocess
    import sys
    root = app_root()
    exe = sys.executable if getattr(sys, "frozen", False) else ""
    try:
        if os.path.isfile(exe):
            subprocess.Popen([exe], cwd=root)
        else:
            subprocess.Popen([sys.executable, os.path.join(root, "desktop.py")], cwd=root)
    except Exception:
        pass
