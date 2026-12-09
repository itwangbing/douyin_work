# -*- coding: utf-8 -*-
"""Flask 后端：本地 Web UI（浏览器打开使用，端口 8788 起）。"""
import io
import os
import shutil
import sys
import tempfile
import time
import uuid

from flask import Flask, jsonify, render_template, request, send_file

from core import ai_engine, doubao, doubao_web, materials, parser, store, updater
from core import basic_auth
from core import douyin as dy_crawler

# 打包成 exe 后由 desktop.py 指定数据目录（exe 同级 data/）
_env_data = os.environ.get("DOUYIN_APP_DATA")
if _env_data:
    store.set_data_dir(_env_data)

# 打包后 Flask 无法从 __name__ 推导根目录，必须显式指向资源位置
def _resolve_root():
    """定位资源根目录（模板 / 静态文件所在处）。

    业务代码始终以真实文件形式存在于磁盘（打包态：_internal/app/），
    所以直接用本文件所在目录最可靠 —— templates / static 就在它旁边。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    if os.path.isdir(os.path.join(here, "templates")):
        return here
    # 兜底：在 _MEIPASS 及相邻目录里找
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        for cand in (base, os.path.join(base, "app"), os.path.dirname(base)):
            cand = os.path.abspath(cand)
            if os.path.isdir(os.path.join(cand, "templates")):
                return cand
    return here


_RES_ROOT = _resolve_root()
app = Flask(__name__,
            static_folder=os.path.join(_RES_ROOT, "static"),
            template_folder=os.path.join(_RES_ROOT, "templates"))
# 公司资料支持 PPT/图片等大文件：放宽到 1GB。注意 tiptap/豆包端可能仍有各自上限。
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024 * 1024

UPLOAD_DIR = os.path.join(store.DATA_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)


def create_app(port=8788):
    """供桌面外壳调用：返回配置好的 Flask app。"""
    app.config["DOUYIN_PORT"] = port
    return app


def ok(data=None, **kw):
    body = {"ok": True}
    if isinstance(data, dict):
        body.update(data)
    else:
        body["data"] = data
    body.update(kw)
    return jsonify(body)


def fail(msg, code=400, **kw):
    body = {"ok": False, "message": str(msg)}
    body.update(kw)
    return jsonify(body), code


# ============================================================ 版本与更新
@app.route("/api/version", methods=["GET"])
def api_version():
    """版本信息：代码版本 / 已安装版本 / 修改记录。"""
    meta = updater.read_version()
    cfg = updater.load_update_config()
    return ok(
        code_version=meta.get("version", "1.0.0"),
        installed_version=updater.current_version(),
        changes=meta.get("changes", []),
        update_url=cfg.get("update_url") or updater.GITHUB_UPDATE_SOURCE,
        last_update=cfg.get("last_update", ""),
        data_dir=store.DATA_DIR,
    )


@app.route("/api/version/check", methods=["POST"])
def api_check_update():
    """检查更新。"""
    try:
        res = updater.check_github_update()
    except Exception as e:
        res = {"ok": False, "has_update": False, "message": "检查更新失败：%s" % e}
    return ok(result=res)


@app.route("/api/version/apply", methods=["POST"])
def api_apply_update():
    """立即更新：核对版本号 → 只更新有变化的文件 → 语法自检 → 记版本 → 重启。"""
    d = request.get_json(force=True, silent=True) or {}
    expected = (d.get("expected_version") or "").strip() or None
    try:
        res = updater.apply_github_update(expected_version=expected)
    except Exception as e:
        res = {"ok": False, "phase": "error", "message": "更新失败：%s" % e}
    if res.get("ok"):
        # 延迟重启，让前端先把结果渲染出来
        try:
            import threading
            threading.Timer(2.0, updater.restart_app).start()
        except Exception:
            pass
    return ok(result=res)


@app.route("/api/version/source", methods=["POST"])
def api_set_update_source():
    d = request.get_json(force=True, silent=True) or {}
    url = (d.get("update_url") or "").strip()
    updater.save_update_config({"update_url": url})
    return ok(update_url=url, message="更新源已保存")


@app.route("/api/version/bump", methods=["POST"])
def api_bump_version():
    """记录一次修改并推进版本（每次修改修订号 +1）。"""
    d = request.get_json(force=True, silent=True) or {}
    desc = (d.get("desc") or "").strip()
    if not desc:
        return fail("请填写本次修改说明")
    meta = updater.bump_version(desc)
    return ok(version=meta["version"], changes=meta["changes"],
              message="版本已推进到 v%s" % meta["version"])


# ============================================================ 数据目录（软件内部文件存储）
@app.route("/api/datadir", methods=["GET"])
def api_datadir():
    """返回软件数据目录信息，供界面展示「上传文件存哪里」。"""
    d = store.DATA_DIR
    uploads = os.path.join(d, "uploads")
    try:
        files = []
        for fn in sorted(os.listdir(uploads))[:60]:
            p = os.path.join(uploads, fn)
            files.append({"name": fn, "size": os.path.getsize(p),
                          "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(p)))})
    except Exception:
        files = []
    return ok(data_dir=d, uploads_dir=uploads, files=files,
              exists=os.path.isdir(d))


@app.route("/api/datadir/open", methods=["POST"])
def api_open_datadir():
    """打开数据目录（桌面版可调起资源管理器）。"""
    d = request.get_json(force=True, silent=True) or {}
    target = d.get("target") or store.DATA_DIR
    if target in ("data", "uploads"):
        target = os.path.join(store.DATA_DIR, target)
    try:
        os.makedirs(target, exist_ok=True)
        os.startfile(target)
        return ok(message="已打开：%s" % target)
    except Exception as e:
        return fail("打开失败：%s" % e)


@app.route("/api/datadir/file", methods=["POST"])
def api_delete_uploaded():
    """删除 uploads 里的某个存档文件。"""
    d = request.get_json(force=True, silent=True) or {}
    name = (d.get("name") or "").strip()
    if not name:
        return fail("参数错误")
    p = os.path.join(UPLOAD_DIR, os.path.basename(name))
    if not os.path.isfile(p):
        return fail("文件不存在")
    try:
        os.remove(p)
    except Exception as e:
        return fail("删除失败：%s" % e)
    return ok(message="已删除 %s" % name)


# ============================================================ 页面
@app.route("/")
def index():
    return render_template("index.html")


# ============================================================ 授权设置
@app.route("/api/config", methods=["GET"])
def api_get_config():
    return ok(config=store.public_config())


@app.route("/api/config", methods=["POST"])
def api_save_config():
    d = request.get_json(force=True, silent=True) or {}
    patch = {}
    for k in ("provider", "base_url", "model", "vision_model"):
        if k in d and d[k] is not None:
            patch[k] = str(d[k]).strip()
    if "api_key" in d:
        key = str(d["api_key"]).strip()
        if key:                      # 留空表示保持原 key 不变
            patch["api_key"] = key
        elif d.get("clear_key"):
            patch["api_key"] = ""
    if "temperature" in d:
        try:
            patch["temperature"] = max(0.0, min(2.0, float(d["temperature"])))
        except Exception:
            pass
    if "max_tokens" in d:
        try:
            patch["max_tokens"] = max(256, min(32000, int(d["max_tokens"])))
        except Exception:
            pass
    store.save_config(patch)
    return ok(config=store.public_config(), message="授权配置已保存到本地")


@app.route("/api/image_dir", methods=["GET"])
def api_get_image_dir():
    return ok(image_dir=store.get_config().get("image_dir", ""))


@app.route("/api/image_dir", methods=["POST"])
def api_set_image_dir():
    """设置抖音图文图片存储位置。路径变更时，把旧目录的图片迁移到新目录。"""
    d = request.get_json(force=True, silent=True) or {}
    new_dir = str(d.get("image_dir") or "").strip()
    old_dir = store.get_config().get("image_dir", "")
    good, info = store.check_writable_dir(new_dir)
    if not good:
        return fail(info)
    new_abs = info
    moved = {"moved": 0, "skipped": 0, "error": ""}
    if old_dir and os.path.abspath(old_dir) != new_abs:
        moved = store.migrate_images(old_dir, new_abs)
        if moved["error"]:
            # 迁移失败：不切换路径，旧目录与旧文件保持不变
            return fail(moved["error"])
    store.save_config({"image_dir": new_abs})
    msg = "图片存储位置已设置"
    if moved["moved"] or moved["skipped"]:
        msg += "，已迁移 %d 张图片" % moved["moved"]
        if moved["skipped"]:
            msg += "（%d 张同名已存在，已跳过）" % moved["skipped"]
    return ok(image_dir=new_abs, moved=moved["moved"], skipped=moved["skipped"], message=msg)


@app.route("/api/config/test", methods=["POST"])
def api_test_config():
    try:
        res = doubao.test_connection()
        return ok(result=res)
    except doubao.DoubaoError as e:
        return fail(str(e), 200)


@app.route("/api/config/models", methods=["GET"])
def api_list_models():
    try:
        return ok(models=doubao.list_models())
    except doubao.DoubaoError as e:
        return fail(str(e), 200)


# ============================================================ 选题库
@app.route("/api/library", methods=["GET"])
def api_get_library():
    lib = store.get_library()
    lib["count"] = len(lib.get("topics", []))
    return ok(library=lib)


@app.route("/api/library/upload", methods=["POST"])
def api_upload_library():
    files = request.files.getlist("files")
    if not files:
        return fail("未收到文件")
    paths = []
    names = []
    archived = []
    for f in files:
        ext = os.path.splitext(f.filename)[1].lower()
        if ext not in (".md", ".markdown", ".txt", ".html", ".htm", ".csv", ".json"):
            return fail("不支持的文件类型：%s（支持 md / txt / html / csv / json）" % f.filename)
        safe = "%s_%s" % (time.strftime("%Y%m%d%H%M%S"), f.filename.replace("/", "_"))
        p = os.path.join(UPLOAD_DIR, safe)
        f.save(p)
        paths.append(p)
        names.append(f.filename)
        archived.append(f.filename)

    lib = parser.build_library(paths)
    imported_at = time.strftime("%Y-%m-%d %H:%M")
    for t in lib.get("topics", []):
        t.setdefault("imported_at", imported_at)
    lib["updated_at"] = time.strftime("%Y-%m-%d %H:%M")
    if not lib["topics"]:
        return fail("文件已上传，但未解析出选题条目。请确认文件是 Markdown 表格或 HTML 报告格式。")
    store.save_library(lib)
    return ok(library=lib, archived=archived,
              message="已解析 %d 条选题（来源：%s）" % (len(lib["topics"]), "、".join(names)))


@app.route("/api/library/topics", methods=["POST"])
def api_save_topics():
    """保存手工编辑后的选题（可增删改）。"""
    d = request.get_json(force=True, silent=True) or {}
    topics = d.get("topics")
    if not isinstance(topics, list):
        return fail("参数错误")
    lib = store.get_library()
    lib["topics"] = topics
    lib["updated_at"] = time.strftime("%Y-%m-%d %H:%M")
    store.save_library(lib)
    return ok(library=lib, message="选题已保存")


@app.route("/api/library/keywords", methods=["POST"])
def api_save_keywords():
    d = request.get_json(force=True, silent=True) or {}
    lib = store.get_library()
    if isinstance(d.get("keywords"), list):
        lib["keywords"] = d["keywords"]
        lib["updated_at"] = time.strftime("%Y-%m-%d %H:%M")
        store.save_library(lib)
    return ok(library=lib, message="关键词已保存")


@app.route("/api/extract", methods=["POST"])
def api_extract():
    """按文件顺序抽取选题。"""
    d = request.get_json(force=True, silent=True) or {}
    lib = store.get_library()
    if not lib.get("topics"):
        return fail("选题库为空，请先上传选题清单文件")
    count = int(d.get("count") or 1)
    used = d.get("used") or []
    start_no = d.get("start_no")
    picked = ai_engine.extract_topics(lib, count=count, used_nos=used, start_no=start_no)
    if not picked:
        return fail("选题已全部抽取完（或指定序号不存在）")
    return ok(topics=picked, message="已抽取 %d 条选题" % len(picked))


# ============================================================ 热点与选题创作
@app.route("/api/hotspots", methods=["GET"])
def api_get_hotspots():
    return ok(hotspots=store.get_hotspots())


@app.route("/api/hotspots/fetch", methods=["POST"])
def api_fetch_hotspots():
    """提交「去豆包联网抓取抖音热点」任务，返回 job_id。"""
    d = request.get_json(force=True, silent=True) or {}
    prompt = ai_engine.build_hotspot_prompt(d.get("note", ""))
    jid = doubao_web.create_job("hotspots", prompt, meta={
        "expect_keys": ["current", "cross_border"],
    })
    return ok(job_id=jid, message="已提交豆包，正在联网检索热点")


@app.route("/api/hotspots/fetch/job/<jid>", methods=["GET"])
def api_fetch_hotspots_job(jid):
    """查询热点抓取任务；完成后解析并写入本地 hotspots.json。"""
    job = doubao_web.get_job(jid)
    if job is None:
        return fail("任务不存在", 404)
    if job["status"] == "failed":
        return fail("热点抓取失败：%s" % job["error"])
    if job["status"] != "done":
        return ok(status=job["status"], progress=job["progress"],
                  stage=job["stage"], logs=job["logs"])
    parsed = ai_engine.parse_hotspot_result(job["result"])
    prev = store.get_hotspots()
    hotspots = {k: parsed[k] for k in ("current", "cross_border")}
    hotspots["updated_at"] = time.strftime("%Y-%m-%d %H:%M")
    # 刷新时保留行业热点与隐藏记录；被隐藏的条目若仍在新结果里，按「刷新时补回」处理，
    # 即不再隐藏，所以 removed 清空（用户可再次删除）
    hotspots["industries"] = prev.get("industries", [])
    hotspots["removed"] = []
    store.save_hotspots(hotspots)
    return ok(status="ok", hotspots=store.get_hotspots(), message="热点已更新")


@app.route("/api/hotspots/remove", methods=["POST"])
def api_remove_hotspot():
    """隐藏一条热点（只隐藏这一条，key 形如 kind|period|title）。"""
    d = request.get_json(force=True, silent=True) or {}
    key = str(d.get("key", "")).strip()
    if not key:
        return fail("缺少热点标识")
    store.hide_hotspot(key)
    return ok(message="已删除该热点")


@app.route("/api/hotspots/industry", methods=["POST"])
def api_add_industry():
    """新增行业热点：提交豆包检索该行业热点，返回 job_id。"""
    d = request.get_json(force=True, silent=True) or {}
    name = str(d.get("name", "")).strip()
    requirement = str(d.get("requirement", "")).strip()
    if not name:
        return fail("请填写行业名称")
    prompt = ai_engine.build_industry_hotspot_prompt(name, requirement)
    jid = doubao_web.create_job("industry_hotspots", prompt, meta={
        "industry_name": name, "requirement": requirement,
        "expect_keys": ["now"],
    })
    return ok(job_id=jid, message="已提交豆包，正在检索「%s」热点" % name)


@app.route("/api/hotspots/industry/job/<jid>", methods=["GET"])
def api_add_industry_job(jid):
    """查询行业热点任务；完成后写入 industries。"""
    job = doubao_web.get_job(jid)
    if job is None:
        return fail("任务不存在", 404)
    if job["status"] == "failed":
        return fail("行业热点检索失败：%s" % job["error"])
    if job["status"] != "done":
        return ok(status=job["status"], progress=job["progress"],
                  stage=job["stage"], logs=job["logs"])
    meta = job.get("meta") or {}
    name = meta.get("industry_name", "")
    requirement = meta.get("requirement", "")
    periods = ai_engine.parse_industry_hotspot_result(job["result"])
    ind = {
        # 刷新沿用原行业 ID（覆盖原块）；新增则以任务 ID 作为新行业 ID
        "id": meta.get("industry_id") or job["id"],
        "name": name,
        "requirement": requirement,
        "updated_at": time.strftime("%Y-%m-%d %H:%M"),
        "periods": periods,
    }
    store.upsert_industry(ind)
    return ok(status="ok", hotspots=store.get_hotspots(), message="「%s」热点已添加" % name)


@app.route("/api/hotspots/industry/<iid>/refresh", methods=["POST"])
def api_refresh_industry(iid):
    """刷新单个行业热点：沿用该行业的名称与要求，重新检索。"""
    cur = next((x for x in store.get_hotspots().get("industries", []) if x.get("id") == iid), None)
    if cur is None:
        return fail("行业不存在", 404)
    prompt = ai_engine.build_industry_hotspot_prompt(cur["name"], cur.get("requirement", ""))
    jid = doubao_web.create_job("industry_hotspots", prompt, meta={
        "industry_name": cur["name"], "requirement": cur.get("requirement", ""),
        "industry_id": iid, "expect_keys": ["now"],
    })
    return ok(job_id=jid, message="已提交豆包，正在刷新「%s」热点" % cur["name"])


@app.route("/api/hotspots/industry/<iid>", methods=["DELETE"])
def api_delete_industry(iid):
    store.remove_industry(iid)
    return ok(message="已移入「已删除」，可在 30 天内复原")


@app.route("/api/hotspots/cross_border", methods=["DELETE"])
def api_delete_cross_border():
    store.remove_cross_border()
    return ok(message="已移入「已删除」，可在 30 天内复原")


@app.route("/api/hotspots/removed", methods=["GET"])
def api_list_removed():
    """已删除列表：跨境相关热点整栏（若已删除）+ 行业热点。"""
    data = store.get_hotspots()
    items = []
    if data.get("cross_border_removed_at"):
        items.append({
            "id": store.CROSS_BORDER_ID,
            "name": "跨境相关热点",
            "requirement": "",
            "removed_at": data["cross_border_removed_at"],
            "kind": "cross_border",
        })
    items.extend(store.get_removed_industries())
    return ok(items=items, keep_days=store.RECYCLE_KEEP_DAYS)


@app.route("/api/hotspots/removed/<iid>/restore", methods=["POST"])
def api_restore_industry(iid):
    if iid == store.CROSS_BORDER_ID:
        if not store.restore_cross_border():
            return fail("跨境相关热点已不在「已删除」中")
        return ok(message="已复原跨境相关热点")
    if not store.restore_industry(iid):
        return fail("该行业热点已不存在")
    return ok(message="已复原该行业热点")


@app.route("/api/hotspots/removed/<iid>", methods=["DELETE"])
def api_purge_industry(iid):
    if iid == store.CROSS_BORDER_ID:
        if not store.purge_cross_border():
            return fail("跨境相关热点已不在「已删除」中")
        return ok(message="已彻底删除跨境相关热点")
    if not store.purge_industry(iid):
        return fail("该行业热点已不存在")
    return ok(message="已彻底删除该行业热点")


@app.route("/api/hotspots/topics/generate", methods=["POST"])
def api_gen_topic_ideas():
    """提交「热点+行业+资料 → 选题方向」任务，返回 job_id。"""
    d = request.get_json(force=True, silent=True) or {}
    hotspots = d.get("hotspots")
    industry = d.get("industry", "")
    reference = d.get("reference", "")
    material_ids = d.get("material_ids")
    if not hotspots and not (industry or "").strip():
        return fail("请至少选择一个热点或填写相关行业")
    if not material_ids:
        return fail("请至少勾选一份公司资料")
    upload_files = materials.selected_file_paths(material_ids)
    prompt = ai_engine.build_topic_ideas_prompt(
        hotspots, industry, reference, library=store.get_library(),
        material_ids=material_ids)
    jid = doubao_web.create_job("topic_ideas", prompt, meta={
        "hotspots": hotspots, "industry": industry, "reference": reference,
        "material_ids": material_ids, "upload_files": upload_files,
        "expect_keys": ["topics"],
    })
    return ok(job_id=jid, message="已提交豆包，正在生成选题方向")


@app.route("/api/hotspots/topics/job/<jid>", methods=["GET"])
def api_gen_topic_ideas_job(jid):
    job = doubao_web.get_job(jid)
    if job is None:
        return fail("任务不存在", 404)
    if job["status"] == "failed":
        return fail("选题生成失败：%s" % job["error"])
    if job["status"] != "done":
        return ok(status=job["status"], progress=job["progress"],
                  stage=job["stage"], logs=job["logs"])
    result = ai_engine.parse_topic_ideas_result(job["result"])
    return ok(status="ok", topics=result["topics"], message="选题方向已生成")


@app.route("/api/hotspots/topics/confirm", methods=["POST"])
def api_confirm_topic_ideas():
    """把选中的选题追加进选题清单表格（按当前最大序号顺延）。"""
    d = request.get_json(force=True, silent=True) or {}
    selected = d.get("topics")
    if not isinstance(selected, list) or not selected:
        return fail("没有选中的选题")
    lib = store.get_library()
    topics = lib.get("topics", [])
    max_no = 0
    for t in topics:
        try:
            max_no = max(max_no, int(t.get("no", 0)) or 0)
        except Exception:
            pass
    added = []
    for src in selected:
        if not isinstance(src, dict):
            continue
        max_no += 1
        added.append({
            "no": max_no,
            "group": str(src.get("group", "")).strip(),
            "theme": str(src.get("theme", "")).strip(),
            "dy_title": str(src.get("dy_title", "")).strip(),
            "sph_title": str(src.get("sph_title", "")).strip(),
            "keywords": str(src.get("keywords", "")).strip(),
            "structure": str(src.get("structure", "")).strip(),
            "format": str(src.get("format", "")).strip(),
            "customer": str(src.get("customer", "")).strip(),
            "pain_points": str(src.get("pain_points", "")).strip(),
            "content_focus": str(src.get("content_focus", "")).strip(),
            "source": "热点创作",
            "imported_at": time.strftime("%Y-%m-%d %H:%M"),
        })
    if not added:
        return fail("没有有效的选题")
    topics.extend(added)
    lib["topics"] = topics
    lib["updated_at"] = time.strftime("%Y-%m-%d %H:%M")
    store.save_library(lib)
    return ok(library=lib, added=added, message="已加入选题清单 %d 条" % len(added))


# ============================================================ 链接拆解
@app.route("/api/analyze/link", methods=["POST"])
def api_analyze_link():
    d = request.get_json(force=True, silent=True) or {}
    url = d.get("url", "")
    manual = d.get("manual_text", "")
    note = d.get("note", "")
    if not url.strip() and not manual.strip():
        return fail("请提供抖音链接或粘贴视频文案/口播稿")

    prompt = ai_engine.build_link_analysis_prompt(url.strip(), manual, note)
    jid = doubao_web.create_job("analyze", prompt, meta={
        "url": url.strip(),
        "expect_keys": ["content_summary", "subject_direction", "structure", "viral_model"],
    })
    return ok(job_id=jid, message="已提交豆包，正在联网分析链接")


@app.route("/api/analyze/job/<jid>", methods=["GET"])
def api_analyze_job(jid):
    """查询拆解任务。豆包回答完成后解析为拆解结构并返回。"""
    job = doubao_web.get_job(jid)
    if job is None:
        return fail("任务不存在", 404)
    if job["status"] == "failed":
        return fail("拆解失败：%s" % job["error"])
    if job["status"] != "done":
        return ok(status=job["status"], progress=job["progress"], stage=job["stage"], logs=job["logs"])

    analysis = ai_engine.parse_analysis_result(job["result"], (job["meta"] or {}).get("url", ""))
    return ok(status="ok", analysis=analysis, message="拆解完成")


# ============================================================ 文案生成
@app.route("/api/generate", methods=["POST"])
def api_generate():
    d = request.get_json(force=True, silent=True) or {}
    topic = d.get("topic")
    if not topic:
        return fail("缺少选题")
    lib = store.get_library()
    analysis = d.get("analysis") or {}
    material_ids = d.get("material_ids")
    opening = (d.get("opening") or "").strip()
    ending = (d.get("ending") or "").strip()
    platform = d.get("platform", "both")
    try:
        count = max(1, min(10, int(d.get("count", 1) or 1)))
    except (TypeError, ValueError):
        count = 1
    duration_min = d.get("duration_min") or d.get("duration") or None
    copy_type = (d.get("copy_type") or "auto").strip() or "auto"
    if copy_type != "auto" and not _type_exists(copy_type):
        copy_type = "auto"

    prompt = ai_engine.build_generate_prompt(topic, analysis, lib,
                                             material_ids=material_ids,
                                             opening=opening, ending=ending, platform=platform,
                                             count=count, duration_min=duration_min,
                                             copy_type=copy_type)
    # 勾选的公司资料若有原始文件（PPT/图片/PDF 等），一并上传到豆包新任务对话，
    # 让豆包能直接读取非文本资料；手工粘贴的文字资料仍只走提示词。
    upload_files = materials.selected_file_paths(material_ids) if material_ids else []
    # 完成判定：豆包可能用 versions 数组输出任意篇数（含单篇），也可能用 douyin/shipinhao
    # 单篇结构。app.py 的 parse_generate_result 两种都兼容，判定也必须两种都认，
    # 否则单篇却输出 versions 时 hits=0 → complete=False → 死等超时（实测 bug）。
    # need=1（len=2），任一命中即算完整。
    expect = ["versions", "douyin"]
    jid = doubao_web.create_job("generate", prompt, meta={
        "topic": topic, "analysis": analysis, "material_ids": material_ids,
        "platform": platform, "opening": opening, "ending": ending, "upload_files": upload_files,
        "count": count, "expect_keys": expect,
        "duration_min": duration_min, "copy_type": copy_type,
    })
    return ok(job_id=jid, message="已提交豆包，正在生成文案")


@app.route("/api/generate/job/<jid>", methods=["GET"])
def api_generate_job(jid):
    """查询生成任务。豆包回答完成后解析为文案，保存为草稿并返回。"""
    job = doubao_web.get_job(jid)
    if job is None:
        return fail("任务不存在", 404)
    if job["status"] == "failed":
        return fail("生成失败：%s" % job["error"])
    if job["status"] != "done":
        return ok(status=job["status"], progress=job["progress"], stage=job["stage"], logs=job["logs"])

    meta = job["meta"]
    topic = meta.get("topic") or {}
    result = ai_engine.parse_generate_result(job["result"], topic)
    if not result.get("versions") and not result.get("douyin") and not result.get("shipinhao"):
        return fail("豆包返回内容无法解析为文案，请到任务日志查看原文")
    draft = {
        "id": "d%d" % int(time.time() * 1000 % 1000000),
        "topic": topic,
        "analysis": meta.get("analysis") or {},
        "result": result,
        "material_ids": meta.get("material_ids"),
        "platform": meta.get("platform", "both"),
        "note": meta.get("note", ""),
        "duration_min": meta.get("duration_min"),
        "copy_type": meta.get("copy_type", "auto"),
        "created_at": time.strftime("%Y-%m-%d %H:%M"),
    }
    store.append_draft(draft)
    return ok(status="done", draft=draft, message="文案已生成")


@app.route("/api/cover/styles", methods=["GET"])
def api_cover_styles():
    from core import cover
    return ok(styles=cover.styles())


@app.route("/api/cover/generate", methods=["POST"])
def api_cover_generate():
    """AI 封面：底图+文字 或 文案库草稿，二选一。multipart 上传底图，或 JSON 传 draft_id。"""
    from core import cover
    style = (request.form.get("style") or "").strip()
    ratio = (request.form.get("ratio") or "").strip()
    text = (request.form.get("text") or "").strip()
    draft_id = (request.form.get("draft_id") or "").strip()
    base_file = request.files.get("base")
    if not request.form and not request.files:
        d = request.get_json(force=True, silent=True) or {}
        style = str(d.get("style") or "").strip()
        ratio = str(d.get("ratio") or "").strip()
        text = str(d.get("text") or "").strip()
        draft_id = str(d.get("draft_id") or "").strip()
    has_base = base_file is not None and bool(base_file.filename)
    has_text = bool(text)
    has_draft = bool(draft_id)
    if has_draft and (has_base or has_text):
        return fail("底图和文案库文案只能选一种")
    if not has_draft and not (has_base and has_text):
        return fail("请上传底图并填写图片上的文字，或从文案库选择一条文案")
    if not style:
        return fail("请选择封面风格")
    if not ratio:
        return fail("请输入比例，例如 3:4、9:16、1:1")
    size = None
    import re
    m = re.match(r"^\s*(\d+)\s*[:：xX×]\s*(\d+)\s*$", ratio)
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        if w > 0 and h > 0:
            base_side = 1024
            if w >= h:
                size = "%dx%d" % (base_side, max(1, round(base_side * h / w)))
            else:
                size = "%dx%d" % (max(1, round(base_side * w / h)), base_side)
    base_bytes = base_mime = None
    source_title = ""
    if has_draft:
        drafts = store.get_drafts()
        draft = next((x for x in drafts if x.get("id") == draft_id), None)
        if not draft:
            return fail("没有找到这条文案")
        text = cover.copy_text_from_draft(draft)
        if not text:
            return fail("这条文案没有可用的标题或正文")
        source_title = text.split("\n")[0][:40]
    else:
        base_bytes = base_file.read()
        base_mime = base_file.mimetype or "image/png"
    try:
        jid = cover.start(text, style, ratio, size, base_bytes=base_bytes, base_mime=base_mime,
                          source_title=source_title)
    except RuntimeError as e:
        return fail(str(e))
    return ok(job_id=jid, message="正在生成中")


@app.route("/api/cover/job/<jid>", methods=["GET"])
def api_cover_job(jid):
    from core import cover
    job = cover.get_job(jid)
    if job is None:
        return fail("任务不存在", 404)
    return ok(**job)


@app.route("/api/rewrite/image_note", methods=["POST"])
def api_rewrite_image_note():
    """把单篇文案交给豆包改写成图文笔记版（新工作任务，无需上传资料）。"""
    d = request.get_json(force=True, silent=True) or {}
    title = d.get("title", "")
    content = d.get("content", "")
    tags = d.get("tags") or []
    platform = d.get("platform", "douyin")
    if not str(content).strip():
        return fail("文案内容为空，无法改写")
    prompt = ai_engine.build_rewrite_image_note_prompt(title, content, tags, platform)
    jid = doubao_web.create_job("rewrite_image_note", prompt, meta={
        "title": title, "content": content, "tags": tags, "platform": platform,
        "expect_keys": ["title", "content", "tags"],
    })
    return ok(job_id=jid, message="已提交豆包改写为图文笔记")


@app.route("/api/rewrite/job/<jid>", methods=["GET"])
def api_rewrite_job(jid):
    """查询文案改写图文任务，完成后返回改写结果。"""
    job = doubao_web.get_job(jid)
    if job is None:
        return fail("任务不存在", 404)
    if job["status"] == "failed":
        return fail("改写失败：%s" % job["error"])
    if job["status"] != "done":
        return ok(status=job["status"], progress=job["progress"], stage=job["stage"], logs=job["logs"])
    result = ai_engine.parse_rewrite_image_note_result(job["result"])
    if not result.get("title") and not result.get("content"):
        return fail("豆包返回内容无法解析为图文笔记，请查看任务日志")
    return ok(status="done", result=result, message="改写完成")


@app.route("/api/drafts", methods=["GET"])
def api_drafts():
    return ok(drafts=store.get_drafts())


@app.route("/api/drafts/save", methods=["POST"])
def api_save_draft():
    d = request.get_json(force=True, silent=True) or {}
    draft = d.get("draft")
    if not draft or not draft.get("id"):
        return fail("参数错误")
    drafts = store.get_drafts()
    found = False
    for i, it in enumerate(drafts):
        if it.get("id") == draft["id"]:
            drafts[i] = draft
            found = True
            break
    if not found:
        drafts.insert(0, draft)
    store.save_drafts(drafts)
    return ok(message="已保存")


@app.route("/api/drafts/<did>", methods=["DELETE"])
def api_del_draft(did):
    drafts = [d for d in store.get_drafts() if d.get("id") != did]
    store.save_drafts(drafts)
    return ok(message="已删除")


# ============================================================ 爆款内容库
def _flatten_analysis_to_viral(a, name="", source_url=""):
    """把拆解分析结果拍平成内容库表格字段（按可复用模板的对应字段）。"""
    a = a or {}
    S, D, ST, SEO, T = (a.get("style") or {}), (a.get("subject_direction") or {}), \
                       (a.get("structure") or {}), (a.get("seo") or {}), (a.get("transferable") or {})
    src = source_url or (a.get("_source_video") or {}).get("url", "")
    if not name:
        name = (a.get("viral_model") or a.get("content_summary") or "未命名模板")[:40]
    return {
        "name": name,
        "source_url": src,
        "domain": D.get("domain", ""),
        "viral_model": a.get("viral_model", ""),
        "hook_type": ST.get("hook_type", ""),
        "structure_template": T.get("structure_template", ""),
        "hook_templates": T.get("hook_templates", []),
        "cta_templates": T.get("cta_templates", []),
        "do_not_copy": T.get("do_not_copy", []),
        "tags": a.get("tags", []),
        "content_summary": a.get("content_summary", ""),
        "persona": S.get("persona", ""),
        "tone": S.get("tone", ""),
        "style": S,
        "structure": ST,
        "seo": SEO,
        "transferable": T,
        "subject_direction": D,
        "full": a,  # 保存完整结构，供「调用」时还原到生成流程
    }


def _copy_types_result(msg=""):
    return ok(items=ai_engine.copy_prompt_items(), message=msg)


def _type_exists(key):
    return any(t["key"] == key for t in ai_engine.all_copy_types())


@app.route("/api/copy_prompts", methods=["GET"])
def api_copy_prompts_list():
    """文案类型列表：每个类型下的提示词条目与当前选中项。"""
    return _copy_types_result()


@app.route("/api/copy_prompts/type", methods=["POST"])
def api_copy_prompt_add_type():
    """新增文案类型。key 自动生成，label 必填。"""
    d = request.get_json(force=True, silent=True) or {}
    label = str(d.get("label", "")).strip()
    guide = str(d.get("guide", "")).strip()
    if not label:
        return fail("请填写文案类型名称")
    if len(label) > 20:
        return fail("类型名称过长（上限 20 字）")
    customs = store.get_custom_copy_types()
    key = "custom_" + uuid.uuid4().hex[:8]
    customs.append({"key": key, "label": label, "guide": guide[:4000]})
    store.save_custom_copy_types(customs)
    return _copy_types_result("已新增文案类型")


@app.route("/api/copy_prompts/type/<key>/edit", methods=["POST"])
def api_copy_prompt_edit_type(key):
    """编辑用户新增的文案类型的名称与写作要求（内置类型不可改）。"""
    d = request.get_json(force=True, silent=True) or {}
    label = str(d.get("label", "")).strip()
    guide = str(d.get("guide", "")).strip()
    if not label:
        return fail("请填写文案类型名称")
    if len(label) > 20:
        return fail("类型名称过长（上限 20 字）")
    customs = store.get_custom_copy_types()
    hit = [t for t in customs if isinstance(t, dict) and t.get("key") == key]
    if not hit:
        return fail("只能编辑自定义文案类型")
    hit[0]["label"] = label
    hit[0]["guide"] = guide[:4000]
    store.save_custom_copy_types(customs)
    return _copy_types_result("已保存文案类型")


@app.route("/api/copy_prompts/type/<key>", methods=["DELETE"])
def api_copy_prompt_del_type(key):
    """删除用户新增的文案类型（内置类型不可删）。"""
    customs = store.get_custom_copy_types()
    if not any(t.get("key") == key for t in customs if isinstance(t, dict)):
        return fail("只能删除自定义文案类型")
    store.save_custom_copy_types([t for t in customs if t.get("key") != key])
    data = store.get_copy_prompt_store()
    data.pop(key, None)
    store.save_copy_prompt_store(data)
    return _copy_types_result("已删除文案类型")


@app.route("/api/copy_prompts/<key>/items", methods=["POST"])
def api_copy_prompt_add_item(key):
    """为某类型新增一条提示词（名称 + 正文）。第一条自动设为选中。"""
    if not _type_exists(key):
        return fail("未知的文案类型")
    d = request.get_json(force=True, silent=True) or {}
    name = str(d.get("name", "")).strip() or "提示词"
    text = str(d.get("text", "")).strip()
    if not text:
        return fail("提示词内容不能为空")
    if len(text) > 4000 or len(name) > 30:
        return fail("名称不超过 30 字，内容不超过 4000 字")
    data = store.get_copy_prompt_store()
    entry = data.get(key) or {"selected": "", "items": []}
    item = {"id": uuid.uuid4().hex[:10], "name": name, "text": text}
    entry["items"] = (entry.get("items") or []) + [item]
    if not entry.get("selected"):
        entry["selected"] = item["id"]
    data[key] = entry
    store.save_copy_prompt_store(data)
    return _copy_types_result("已新增提示词")


@app.route("/api/copy_prompts/<key>/items/<iid>", methods=["POST"])
def api_copy_prompt_update_item(key, iid):
    """修改某条提示词的名称或正文。"""
    d = request.get_json(force=True, silent=True) or {}
    data = store.get_copy_prompt_store()
    entry = data.get(key) or {}
    items = entry.get("items") or []
    target = next((it for it in items if it.get("id") == iid), None)
    if not target:
        return fail("提示词不存在")
    if "name" in d:
        name = str(d.get("name", "")).strip() or "提示词"
        if len(name) > 30:
            return fail("名称不超过 30 字")
        target["name"] = name
    if "text" in d:
        text = str(d.get("text", "")).strip()
        if not text:
            return fail("提示词内容不能为空")
        if len(text) > 4000:
            return fail("内容不超过 4000 字")
        target["text"] = text
    store.save_copy_prompt_store(data)
    return _copy_types_result("已保存")


@app.route("/api/copy_prompts/<key>/items/<iid>/delete", methods=["POST"])
def api_copy_prompt_del_item(key, iid):
    """删除某条提示词。若删的是选中项，选中项改为第一条（没有则清空）。"""
    data = store.get_copy_prompt_store()
    entry = data.get(key) or {}
    items = [it for it in (entry.get("items") or []) if it.get("id") != iid]
    entry["items"] = items
    if entry.get("selected") == iid:
        entry["selected"] = items[0]["id"] if items else ""
    data[key] = entry
    store.save_copy_prompt_store(data)
    return _copy_types_result("已删除提示词")


@app.route("/api/copy_prompts/<key>/select", methods=["POST"])
def api_copy_prompt_select(key):
    """设置某类型生成时使用的提示词（单选）。"""
    if not _type_exists(key):
        return fail("未知的文案类型")
    d = request.get_json(force=True, silent=True) or {}
    iid = str(d.get("id", ""))
    data = store.get_copy_prompt_store()
    entry = data.get(key) or {"selected": "", "items": []}
    if iid and not any(it.get("id") == iid for it in entry.get("items") or []):
        return fail("提示词不存在")
    entry["selected"] = iid
    data[key] = entry
    store.save_copy_prompt_store(data)
    return _copy_types_result("已切换生成时使用的提示词")


@app.route("/api/viral", methods=["GET"])
def api_viral_list():
    return ok(items=store.get_viral_library(), fields=store.VIRAL_FIELDS)


@app.route("/api/viral/save", methods=["POST"])
def api_viral_save():
    d = request.get_json(force=True, silent=True) or {}
    analysis = d.get("analysis")
    if not analysis:
        return fail("缺少拆解分析结果")
    record = _flatten_analysis_to_viral(
        analysis, name=d.get("name", ""), source_url=d.get("source_url", ""))
    # 同名同链接视为更新，避免重复保存
    if d.get("replace_id"):
        store.update_viral_item(d["replace_id"], record)
        return ok(message="已更新模板", item=record)
    item = store.add_viral_item(record)
    return ok(message="已保存到爆款内容库", item=item)


@app.route("/api/viral/<vid>", methods=["DELETE"])
def api_viral_delete(vid):
    store.delete_viral_item(vid)
    return ok(message="已删除")


@app.route("/api/viral/export", methods=["GET"])
def api_viral_export():
    import datetime
    path = store.viral_csv_path()
    if not os.path.exists(path):
        return fail("内容库为空，无可导出数据")
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return send_file(path, as_attachment=True, download_name="爆款内容库_%s.csv" % ts)


# ============================================================ 公司资料
@app.route("/api/materials", methods=["GET"])
def api_materials():
    return ok(**materials.summary())


@app.route("/api/materials", methods=["POST"])
def api_add_material():
    d = request.get_json(force=True, silent=True) or {}
    name = (d.get("name") or "").strip()
    content = d.get("content") or ""
    if not content.strip():
        return fail("资料内容为空")
    item = materials.add_material(name, content, d.get("category", "其他"))
    return ok(item=item, message="资料已添加")


@app.route("/api/materials/<mid>", methods=["POST", "PUT"])
def api_update_material(mid):
    d = request.get_json(force=True, silent=True) or {}
    materials.update_material(mid, d)
    return ok(message="已更新")


@app.route("/api/materials/<mid>", methods=["DELETE"])
def api_del_material(mid):
    materials.delete_material(mid)
    return ok(message="已删除")


@app.route("/api/materials/upload", methods=["POST"])
def api_upload_material():
    files = request.files.getlist("file")
    files = [f for f in files if f and f.filename]
    if not files:
        return fail("未收到文件")
    category = request.form.get("category", "其他")
    items = []
    for f in files:
        safe = f.filename.replace("\\", "_").replace("/", "_")
        p = os.path.join(UPLOAD_DIR, "mat_%s_%s_%s" % (
            time.strftime("%Y%m%d%H%M%S"), str(uuid.uuid4().hex)[:6], safe))
        f.save(p)   # 所有类型文件原样保存（PPT/图片/PDF 等由豆包直接读取），不限制扩展名
        items.append(materials.import_file(p, name=f.filename, category=category))
    return ok(items=items, item=items[0], message="已导入 %d 份资料" % len(items))


# ============================================================ 导出
@app.route("/api/export", methods=["POST"])
def api_export():
    d = request.get_json(force=True, silent=True) or {}
    draft = d.get("draft") or {}
    result = draft.get("result", {})
    topic = draft.get("topic", {})
    fmt = d.get("format", "md")

    lines = []
    versions = result.get("versions")
    first_title = ""
    if isinstance(versions, list) and versions and isinstance(versions[0], dict):
        first_title = versions[0].get("title") or ""
    if not first_title:
        first_title = (result.get("douyin") or {}).get("title") or topic.get("dy_title") or "抖音文案"
    lines.append("# %s" % first_title)
    lines.append("")
    lines.append("- 选题序号：%s ｜ 组别：%s" % (topic.get("no", ""), topic.get("group", "")))
    lines.append("- 主题：%s" % topic.get("theme", ""))
    lines.append("- 核心关键词：%s" % topic.get("keywords", ""))
    if draft.get("duration_min"):
        lines.append("- 视频时长：约 %s 分钟" % draft.get("duration_min"))
    if draft.get("copy_type") and draft.get("copy_type") != "auto":
        lines.append("- 文案类型：%s" % ai_engine.copy_type_label(draft.get("copy_type")))
    lines.append("- 生成时间：%s" % draft.get("created_at", time.strftime("%Y-%m-%d %H:%M")))
    lines.append("")
    # 新版多篇：标题 / 文案内容 / 标签
    if isinstance(versions, list) and versions:
        for i, v in enumerate(versions):
            if not isinstance(v, dict):
                continue
            plat_label = "视频号" if v.get("platform") == "shipinhao" else "抖音"
            lines.append("## 第 %d 篇（%s）" % (i + 1, plat_label))
            lines.append("### 标题\n%s\n" % v.get("title", ""))
            lines.append("### 文案内容\n%s\n" % v.get("content", ""))
            tags = v.get("tags") or []
            if isinstance(tags, list):
                tags = " ".join(str(t) for t in tags)
            lines.append("### 话题标签\n%s\n" % tags)
    for plat, label in (("douyin", "抖音版"), ("shipinhao", "视频号版")):
        blk = result.get(plat)
        if not isinstance(blk, dict):
            continue
        lines.append("## %s" % label)
        for key, name in (("title", "标题"), ("hook_3s", "前3秒钩子"), ("script", "口播稿"),
                          ("subtitle", "字幕"), ("shot_list", "分镜"), ("tags", "话题标签"),
                          ("cta", "CTA"), ("keyword_note", "埋词说明")):
            v = blk.get(key)
            if not v:
                continue
            if isinstance(v, list):
                v = "\n".join("- %s" % x for x in v)
            lines.append("### %s\n%s\n" % (name, v))
    if result.get("company_hooks"):
        lines.append("## 公司可信点\n%s\n" % "\n".join("- %s" % x for x in result["company_hooks"]))
    if result.get("risks"):
        lines.append("## 风险提示\n%s\n" % "\n".join("- %s" % x for x in result["risks"]))
    if result.get("notes"):
        lines.append("## 执行备注\n%s\n" % result["notes"])
    # 图文笔记改写结果：作为独立附录，不改动上面的原抖音文案
    rw_store = draft.get("rewriteResults") or {}
    if isinstance(rw_store, dict) and rw_store:
        lines.append("\n\n# 附录：图文笔记改写结果（独立于原抖音文案）")
        for idx in sorted(rw_store.keys(), key=lambda x: int(x) if str(x).isdigit() else 0):
            rw = rw_store[idx] or {}
            lines.append("\n## 对应第 %s 篇抖音文案的图文笔记" % (int(idx) + 1 if str(idx).isdigit() else idx))
            lines.append("### 图文标题\n%s\n" % (rw.get("title") or ""))
            lines.append("### 图文正文\n%s\n" % (rw.get("content") or ""))
            rtags = rw.get("tags") or []
            if isinstance(rtags, list):
                rtags = " ".join(str(t) for t in rtags)
            lines.append("### 话题标签\n%s\n" % rtags)

    content = "\n".join(lines)
    buf = io.BytesIO(content.encode("utf-8"))
    buf.seek(0)
    fname = "douyin_copy_%s.md" % time.strftime("%Y%m%d_%H%M%S")
    return send_file(buf, as_attachment=True, download_name=fname,
                     mimetype="text/markdown; charset=utf-8")


@app.route("/api/export/rewrite", methods=["POST"])
def api_export_rewrite():
    """单独导出图文笔记改写结果（不混入原抖音文案）。"""
    d = request.get_json(force=True, silent=True) or {}
    rw = d.get("rewrite") or {}
    lines = ["# %s" % (rw.get("title") or "图文笔记"), ""]
    tags = rw.get("tags") or []
    if isinstance(tags, list):
        tags = " ".join(str(t) for t in tags)
    if tags:
        lines += ["话题标签：%s" % tags, ""]
    lines += [str(rw.get("content") or ""), "",
              "---", "由抖音文案工作台「文案改写图文」生成，原抖音文案未改动。"]
    return ok(content="\n".join(lines))


# ============================================================ 豆包自动化（链接拆解）
ANALYZE_PROMPT_TMPL = """请联网打开并分析下面这个抖音视频链接，然后按以下结构输出中文分析报告（不要输出代码块）：

视频链接：{url}
{manual}
请分析：
1. 内容类型（口播 / 剧情 / 测评 / 教程 / 其他）与所属赛道
2. 内容方向：主题、目标人群、打中的痛点、提供的价值
3. 内容结构：开头钩子（前3秒怎么开口）、中段推进、结尾转化（CTA）
4. 文案标题与文案构成：标题公式、正文结构、标签话题
5. 爆款原因：为什么这条视频能火（节奏、情绪、信息密度、人设等）
6. 可复用的模板：开头句式、结构模板、CTA 句式（用占位符表示）

如果无法直接访问链接，请明确说明，并基于链接中可识别的信息给出分析。"""


def build_analyze_prompt(url, manual_text=""):
    manual = ""
    if manual_text.strip():
        manual = "用户提供的口播稿/字幕（以此为最高优先级依据）：\n%s\n" % manual_text.strip()
    return ANALYZE_PROMPT_TMPL.format(url=url.strip(), manual=manual)


# ============================================================ 基础授权（图片模型 / AI 大模型）
@app.route("/api/authz/status", methods=["GET"])
def api_authz_status():
    """基础授权状态：豆包网页授权 + 图片模型接入 + AI 大模型 API。API KEY 只回掩码。"""
    st = basic_auth.public()
    # 不再每次打开软件都实时检测豆包，直接读取上次记录的登录状态；
    # 实时检测只在点「检测登录」或任务执行遇到未登录时进行
    st["doubao"] = store.doubao_authorized()
    return ok(**st)


@app.route("/api/authz/image_test", methods=["POST"])
def api_authz_image_test():
    """测试图片模型：真发一次请求，通过后落库。KEY 留空表示沿用上次保存的。"""
    d = request.get_json(force=True, silent=True) or {}
    try:
        return ok(**basic_auth.image_test(d.get("image") or {}))
    except Exception as e:
        return fail("测试异常：%s" % e, 200)


@app.route("/api/authz/llm_test", methods=["POST"])
def api_authz_llm_test():
    """测试 AI 大模型 API：真实发一句话，通过后所有功能生效。"""
    d = request.get_json(force=True, silent=True) or {}
    try:
        return ok(**basic_auth.llm_test(d.get("llm") or {}))
    except Exception as e:
        return fail("测试异常：%s" % e, 200)


@app.route("/api/authz/llm_clear", methods=["POST"])
def api_authz_llm_clear():
    d = request.get_json(force=True, silent=True) or {}
    return ok(**basic_auth.llm_clear(d.get("id")))


@app.route("/api/doubao/authorized", methods=["GET"])
def api_doubao_authorized():
    """检测豆包登录状态。登录确认后关闭浏览器，登录态已保存在 data\\doubao_web。"""
    from core import browser_cdp
    if not browser_cdp.is_running():
        return ok(authorized=False, message="独立浏览器未打开")
    good, msg = browser_cdp.check_login()
    store.set_doubao_authorized(bool(good))
    if good:
        browser_cdp.close_browser()
        return ok(authorized=True, message="豆包已登录，登录状态已保存，浏览器已关闭")
    return ok(authorized=False, message=msg)


@app.route("/api/doubao/login", methods=["POST"])
def api_doubao_login():
    """用独立浏览器打开豆包，登录状态保存在 data\\doubao_web，之后任务直接复用。"""
    from core import browser_cdp
    import os
    profile = os.path.join(os.environ.get("DOUYIN_APP_DATA", ""), "doubao_web")
    # 授权需要人工登录，窗口放到屏幕前
    _, msg = browser_cdp.launch(profile, "https://www.doubao.com/chat/", offscreen=False)
    browser_cdp.set_window_visible(True)
    return ok(authorized=False, message=msg + "。登录后点「检测登录」即可，成功后浏览器自动关闭")


@app.route("/api/doubao/analyze", methods=["POST"])
def api_doubao_analyze():
    """提交链接拆解任务：把链接和分析提示词交给豆包，由桌面外壳全自动执行。"""
    d = request.get_json(force=True, silent=True) or {}
    url = (d.get("url") or "").strip()
    manual = (d.get("manual_text") or "").strip()
    if not url and not manual:
        return fail("请填写抖音链接，或粘贴视频文案")
    prompt = build_analyze_prompt(url or "（未提供链接）", manual)
    jid = doubao_web.create_job("analyze", prompt, meta={"url": url})
    return ok(job_id=jid, message="已提交豆包，正在自动分析")


@app.route("/api/doubao/job/<jid>", methods=["GET"])
def api_doubao_job(jid):
    job = doubao_web.get_job(jid)
    if job is None:
        return fail("任务不存在", 404)
    return ok(job={k: job[k] for k in ("id", "kind", "status", "progress", "stage",
                                       "logs", "result", "error", "meta")})


if __name__ == "__main__":
    import socket
    port = 8788
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
    except OSError:
        port = 8779
    finally:
        s.close()
    store.get_removed_industries()  # 启动时清理超过 30 天的已删除行业热点
    print("抖音文案工作台已启动： http://127.0.0.1:%d" % port)
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
