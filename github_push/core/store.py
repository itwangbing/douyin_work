# -*- coding: utf-8 -*-
"""本地数据存储：配置 / 选题库 / 文案草稿。全部落在 data/ 目录，纯 JSON。"""
import json
import os
import threading
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 打包态：业务代码在 _internal/app/ 下，绝不能把用户数据写进程序目录。
# desktop.py / launcher.py 会通过环境变量指定真正的数据目录（exe 同级 data/）。
# 必须在建目录之前就取好，否则会在程序目录里留下一个多余的 data 文件夹。
_env_data = os.environ.get("DOUYIN_APP_DATA")
DATA_DIR = os.path.abspath(_env_data) if _env_data else os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)


def set_data_dir(path):
    """运行时切换数据目录（打包成 exe 后指向 exe 同级 data/）。"""
    global DATA_DIR
    DATA_DIR = path
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(os.path.join(DATA_DIR, "uploads"), exist_ok=True)
    return DATA_DIR

_LOCK = threading.Lock()


def _path(name):
    return os.path.join(DATA_DIR, name)


def _read(name, default):
    p = _path(name)
    if not os.path.exists(p):
        return default
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write(name, data):
    p = _path(name)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


# ---------------------------------------------------------------- 配置（豆包授权）
DEFAULT_CONFIG = {
    "provider": "ark",            # ark = 火山方舟（豆包大模型）
    "base_url": "https://ark.cn-beijing.volces.com/api/v3",
    "api_key": "",
    "model": "",                 # 方舟的 endpoint id，例如 ep-2024xxxx
    "vision_model": "",          # 留空则用 model
    "temperature": 0.85,
    "max_tokens": 4000,
    # 图片存储位置：跟随程序根目录，不再写死 G 盘。
    # 打包态 DATA_DIR 为 exe 同级 data/，其上一级即 exe 所在目录，images 就在旁边。
    "image_dir": os.path.join(os.path.dirname(DATA_DIR), "images"),
}


# 旧版本写死的路径前缀：换电脑后这些路径不存在，需要自动纠正到程序目录
_LEGACY_PREFIXES = (
    r"G:\AI项目开发\抖音文案开发",
    r"C:\Users\Administrator\WorkBuddy",
)


def _valid_image_dir(value):
    """旧配置里的写死路径：本机仍存在则保留，否则回退到程序目录。"""
    if not value or not isinstance(value, str):
        return ""
    low = value.replace("/", "\\").lower()
    if any(low.startswith(p.replace("/", "\\").lower()) for p in _LEGACY_PREFIXES):
        return value if os.path.isdir(value) else ""
    return value


def get_config():
    cfg = dict(DEFAULT_CONFIG)
    saved = _read("config.json", {})
    cfg.update(saved)
    # 迁移：旧写死路径在新电脑上不存在时，改用跟随程序目录的新默认值
    fixed = _valid_image_dir(cfg.get("image_dir"))
    cfg["image_dir"] = fixed or DEFAULT_CONFIG["image_dir"]
    return cfg


def save_config(patch):
    cfg = get_config()
    cfg.update(patch or {})
    with _LOCK:
        _write("config.json", cfg)
    return cfg


def public_config():
    """给前端看的配置，api_key 只回显是否已配置 + 前后 4 位。"""
    cfg = get_config()
    key = cfg.get("api_key") or ""
    masked = ""
    if key:
        masked = key[:4] + "****" + key[-4:] if len(key) > 10 else "****"
    return {
        "provider": cfg.get("provider"),
        "base_url": cfg.get("base_url"),
        "api_key_masked": masked,
        "api_key_set": bool(key),
        "model": cfg.get("model"),
        "vision_model": cfg.get("vision_model"),
        "temperature": cfg.get("temperature"),
        "max_tokens": cfg.get("max_tokens"),
    }


# ---------------------------------------------------------------- 选题库
def get_library():
    return _read("library.json", {"topics": [], "keywords": [], "source": "", "updated_at": ""})


def save_library(data):
    with _LOCK:
        _write("library.json", data)
    return data


# ---------------------------------------------------------------- 文案草稿
def get_drafts():
    return _read("drafts.json", [])


def save_drafts(drafts):
    with _LOCK:
        _write("drafts.json", drafts)
    return drafts


def append_draft(draft):
    drafts = get_drafts()
    draft.setdefault("id", str(len(drafts) + 1))
    drafts.insert(0, draft)
    save_drafts(drafts)
    return draft


# ---------------------------------------------------------------- 历史爆款分析 / 文案库 / 豆包授权
def get_analyses():
    return _read("analyses.json", [])


def save_analyses(items):
    with _LOCK:
        _write("analyses.json", items)
    return items


def get_copies():
    return _read("copies.json", [])


def save_copies(items):
    with _LOCK:
        _write("copies.json", items)
    return items


def doubao_authorized():
    return bool(_read("doubao_auth.json", {}).get("authorized"))


def set_doubao_authorized(flag):
    with _LOCK:
        _write("doubao_auth.json", {"authorized": bool(flag)})


# ---------------------------------------------------------------- 爆款内容库
# 表格字段：按「可复用模板」的对应字段储存，供随时调用仿写。
# 每项为 (键, 表头)。前端表格与 CSV 导出共用这套字段。
VIRAL_FIELDS = [
    ("name", "模板名称"),
    ("source_url", "来源链接"),
    ("domain", "赛道方向"),
    ("viral_model", "爆款公式"),
    ("hook_type", "钩子类型"),
    ("structure_template", "脚本结构模板"),
    ("hook_templates", "开头句式"),
    ("cta_templates", "CTA句式"),
    ("do_not_copy", "不可照抄"),
    ("tags", "话题标签"),
    ("content_summary", "内容概述"),
    ("created_at", "保存时间"),
]

VIRAL_FILE = "viral_library.json"
VIRAL_CSV = "爆款内容库.csv"


def get_viral_library():
    """爆款内容库：返回模板条目列表（新的在前）。"""
    return _read(VIRAL_FILE, [])


def _join_list(v):
    if isinstance(v, list):
        return " / ".join(str(x) for x in v)
    return "" if v is None else str(v)


def _export_viral_csv(items):
    """把内容库镜像导出为本地 CSV 表格（Excel 可直接打开）。失败不影响主流程。"""
    import csv
    try:
        p = _path(VIRAL_CSV)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow([label for _, label in VIRAL_FIELDS])
            for it in items:
                row = []
                for key, _ in VIRAL_FIELDS:
                    v = it.get(key, "")
                    row.append(_join_list(v))
                w.writerow(row)
        os.replace(tmp, p)
    except Exception:
        pass


def add_viral_item(item):
    """保存一条爆款模板到内容库。item 同时保留 full（完整分析对象）供调用。"""
    items = get_viral_library()
    record = dict(item)
    record.setdefault("id", str(int(time.time() * 1000)) + uuid_hex()[:4])
    record.setdefault("created_at", time.strftime("%Y-%m-%d %H:%M"))
    with _LOCK:
        items.insert(0, record)
        _write(VIRAL_FILE, items)
    _export_viral_csv(items)
    return record


def update_viral_item(iid, patch):
    items = get_viral_library()
    for i, it in enumerate(items):
        if it.get("id") == iid:
            items[i].update(patch or {})
            break
    with _LOCK:
        _write(VIRAL_FILE, items)
    _export_viral_csv(items)
    return True


def delete_viral_item(iid):
    items = [it for it in get_viral_library() if it.get("id") != iid]
    with _LOCK:
        _write(VIRAL_FILE, items)
    _export_viral_csv(items)
    return True


def viral_csv_path():
    """确保 CSV 是最新的，返回其绝对路径。"""
    _export_viral_csv(get_viral_library())
    return _path(VIRAL_CSV)


# ---------------------------------------------------------------- 热点数据
HOTSPOTS_FILE = "hotspots.json"
_EMPTY_HOTSPOTS = {
    "current": {"half_year": [], "three_months": [], "month": [], "now": []},
    "cross_border": {"half_year": [], "three_months": [], "month": [], "now": []},
    "updated_at": "",
}


def _empty_periods():
    return {"half_year": [], "three_months": [], "month": [], "now": []}


def get_hotspots():
    """读取热点数据。结构：
    current / cross_border: 两类通用热点（各含四个时效）
    industries: [{id, name, requirement, updated_at, periods:{...}}] 用户自定义行业热点
    removed: 被用户隐藏的热点 key 列表（格式 kind|period|title），刷新时不再隐藏新结果
    """
    data = _read(HOTSPOTS_FILE, {})
    if not isinstance(data, dict):
        data = {}
    out = {"current": dict(_EMPTY_HOTSPOTS["current"]),
           "cross_border": dict(_EMPTY_HOTSPOTS["cross_border"]),
           "updated_at": data.get("updated_at", ""),
           "industries": [],
           "removed": data.get("removed", []) or [],
           "cross_border_removed_at": data.get("cross_border_removed_at", "") or ""}
    for kind in ("current", "cross_border"):
        block = data.get(kind, {})
        if isinstance(block, dict):
            for period in _EMPTY_HOTSPOTS[kind]:
                out[kind][period] = block.get(period, []) or []
    for ind in data.get("industries", []) or []:
        if not isinstance(ind, dict):
            continue
        periods = _empty_periods()
        src = ind.get("periods", {}) or {}
        for p in periods:
            periods[p] = src.get(p, []) or []
        out["industries"].append({
            "id": ind.get("id", ""),
            "name": ind.get("name", ""),
            "requirement": ind.get("requirement", ""),
            "updated_at": ind.get("updated_at", ""),
            "periods": periods,
        })
    out["removed_industries"] = []
    for ind in data.get("removed_industries", []) or []:
        if not isinstance(ind, dict):
            continue
        periods = _empty_periods()
        src = ind.get("periods", {}) or {}
        for p in periods:
            periods[p] = src.get(p, []) or []
        out["removed_industries"].append({
            "id": ind.get("id", ""),
            "name": ind.get("name", ""),
            "requirement": ind.get("requirement", ""),
            "updated_at": ind.get("updated_at", ""),
            "removed_at": ind.get("removed_at", ""),
            "periods": periods,
        })
    return out


def save_hotspots(data):
    with _LOCK:
        _write(HOTSPOTS_FILE, data)
    return data


def hide_hotspot(key):
    """记录一条被用户删除的热点（kind|period|title）。"""
    data = get_hotspots()
    removed = list(data.get("removed") or [])
    if key not in removed:
        removed.append(key)
    data["removed"] = removed
    save_hotspots(data)
    return data


def upsert_industry(ind):
    """新增或更新一个行业热点块（按 id 匹配）。"""
    data = get_hotspots()
    rest = [x for x in data.get("industries", []) if x.get("id") != ind.get("id")]
    rest.append(ind)
    data["industries"] = rest
    save_hotspots(data)
    return data


RECYCLE_KEEP_DAYS = 30


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _parse_iso(s):
    try:
        return time.mktime(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S"))
    except Exception:
        return 0.0


def _purge_expired(data):
    """删除回收站中超过 RECYCLE_KEEP_DAYS 天的行业热点（按删除时间计算）。有变动时写回磁盘。"""
    items = data.get("removed_industries", []) or []
    limit = time.time() - RECYCLE_KEEP_DAYS * 86400
    kept = [x for x in items if _parse_iso(x.get("removed_at", "")) >= limit]
    changed = len(kept) != len(items)
    if changed:
        data["removed_industries"] = kept
    # 跨境相关热点整栏同样按删除时间过期
    cb_at = data.get("cross_border_removed_at", "") or ""
    if cb_at and _parse_iso(cb_at) < limit:
        data["cross_border"] = _empty_periods()
        data["cross_border_removed_at"] = ""
        changed = True
    if changed:
        save_hotspots(data)
    return data


def get_removed_industries():
    """返回回收站列表（已清理过期项）。每项含 id/name/requirement/removed_at/periods。"""
    data = _purge_expired(get_hotspots())
    return list(data.get("removed_industries", []))


def remove_industry(iid):
    """把行业热点移入回收站，记录删除时间。"""
    data = get_hotspots()
    keep, moved = [], None
    for x in data.get("industries", []):
        if x.get("id") == iid and moved is None:
            moved = dict(x)
        else:
            keep.append(x)
    data["industries"] = keep
    if moved is not None:
        moved["removed_at"] = _now_iso()
        rest = [x for x in data.get("removed_industries", []) if x.get("id") != iid]
        rest.append(moved)
        data["removed_industries"] = rest
    save_hotspots(data)
    return data


def restore_industry(iid):
    """从回收站复原行业热点。返回 True/False（不存在时）。"""
    data = get_hotspots()
    items = data.get("removed_industries", []) or []
    target = next((x for x in items if x.get("id") == iid), None)
    if target is None:
        return False
    item = {k: v for k, v in target.items() if k != "removed_at"}
    data["removed_industries"] = [x for x in items if x.get("id") != iid]
    rest = [x for x in data.get("industries", []) if x.get("id") != iid]
    rest.append(item)
    data["industries"] = rest
    save_hotspots(data)
    return True


CROSS_BORDER_ID = "__cross_border__"


def remove_cross_border():
    """把跨境相关热点整栏移入「已删除」，记录删除时间。数据本身保留，复原时直接显示。"""
    data = get_hotspots()
    data["cross_border_removed_at"] = _now_iso()
    save_hotspots(data)
    return data


def restore_cross_border():
    """复原跨境相关热点整栏。返回 True/False（未在回收站时）。"""
    data = get_hotspots()
    if not data.get("cross_border_removed_at"):
        return False
    data["cross_border_removed_at"] = ""
    save_hotspots(data)
    return True


def purge_cross_border():
    """彻底删除跨境相关热点整栏（清空数据）。返回 True/False（未在回收站时）。"""
    data = get_hotspots()
    if not data.get("cross_border_removed_at"):
        return False
    data["cross_border"] = _empty_periods()
    data["cross_border_removed_at"] = ""
    save_hotspots(data)
    return True


def purge_industry(iid):
    """从回收站彻底删除。返回 True/False（不存在时）。"""
    data = get_hotspots()
    items = data.get("removed_industries", []) or []
    if not any(x.get("id") == iid for x in items):
        return False
    data["removed_industries"] = [x for x in items if x.get("id") != iid]
    save_hotspots(data)
    return True


def uuid_hex():
    import uuid
    return uuid.uuid4().hex


# ---------------------------------------------------------------- 图文图片存储位置
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")


def check_writable_dir(path):
    """校验目录可用：不存在则创建，并实际写入、删除一个临时文件。返回 (ok, 错误信息)。"""
    if not path or not str(path).strip():
        return False, "路径不能为空"
    path = os.path.abspath(str(path).strip())
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".write_probe")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
    except Exception as e:
        return False, "目录不可写：%s" % e
    return True, path


def migrate_images(old_dir, new_dir):
    """把旧目录的图片复制到新目录。

    规则：逐个复制 → 比对大小 → 全部成功后才删除旧文件。
    任何一步失败：不删除任何旧文件，返回错误。
    返回 dict：moved（已迁移数）、skipped（同名已存在而跳过的数）、error（失败原因，无则为空）。
    """
    import shutil
    result = {"moved": 0, "skipped": 0, "error": ""}
    if not old_dir or not os.path.isdir(old_dir):
        return result
    if os.path.abspath(old_dir) == os.path.abspath(new_dir):
        return result
    files = [n for n in os.listdir(old_dir) if n.lower().endswith(IMAGE_EXTS)]
    copied = []  # 本次新复制出来的目标文件，失败时用于回滚
    pairs = []   # (旧文件, 新文件)
    try:
        for name in files:
            src = os.path.join(old_dir, name)
            dst = os.path.join(new_dir, name)
            if os.path.exists(dst):
                # 同名已存在：不覆盖，跳过（旧文件保留，避免误删新目录已有内容）
                result["skipped"] += 1
                continue
            shutil.copy2(src, dst)
            copied.append(dst)
            if os.path.getsize(src) != os.path.getsize(dst):
                raise IOError("复制后大小不一致：%s" % name)
            pairs.append((src, dst))
    except Exception as e:
        # 回滚：删除本次新复制的文件，旧文件一律不动
        for p in copied:
            try:
                os.remove(p)
            except Exception:
                pass
        result["error"] = "迁移失败，已保留旧文件：%s" % e
        return result
    # 全部复制并校验通过，才删除旧文件
    for src, _dst in pairs:
        try:
            os.remove(src)
            result["moved"] += 1
        except Exception as e:
            result["error"] = "部分旧文件删除失败（新文件已完整）：%s" % e
            break
    return result


# ---------------------------------------------------------------- 文案提示词（按文案类型，多条 + 单选）
# 结构：{类型key: {"selected": 提示词id 或 "", "items": [{"id", "name", "text"}, ...]}}
# 每个类型可以有多条提示词，只有 selected 指向的那条会用于生成文案。
# 文案类型本身也可以新增（自定义类型），存于 COPY_TYPES_FILE。
COPY_PROMPTS_FILE = "copy_prompts.json"
COPY_TYPES_FILE = "copy_types.json"


def get_copy_prompt_store():
    """读取文案提示词存储，返回 {类型key: {"selected", "items"}}。"""
    data = _read(COPY_PROMPTS_FILE, {})
    return data if isinstance(data, dict) else {}


def get_custom_copy_types():
    """用户新增的文案类型，返回 [{"key", "label", "guide"}]。"""
    data = _read(COPY_TYPES_FILE, [])
    return data if isinstance(data, list) else []


def save_custom_copy_types(types):
    with _LOCK:
        _write(COPY_TYPES_FILE, types)
    return types


def save_copy_prompt_store(data):
    with _LOCK:
        _write(COPY_PROMPTS_FILE, data)
    return data
