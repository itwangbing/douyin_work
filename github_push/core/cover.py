"""AI 封面生成：底图+文字 或 文案库文案 二选一，调用已配置的图片模型出图。

图片服务采用「异步任务」接口（MoodMax /open_api/v2 同款）：
  1) POST {base}/create-task    创建任务，拿 taskId
  2) POST {base}/query-task     轮询状态，直到 completed
  3) GET  outputFiles[].url     下载图片
认证：请求体里的 apiKey 字段（不是 Authorization 头）。
任务放后台线程跑，前端轮询 job 状态。
"""
import base64
import json
import os
import threading
import time
import urllib.error
import urllib.request
import uuid

from core import basic_auth, store

# 热门抖音封面风格（前端下拉使用，写死的预设）
COVER_STYLES = [
    {"key": "bold_text", "label": "大字报风", "desc": "纯色底、超大粗体标题，强对比色块"},
    {"key": "clean_minimal", "label": "极简干净", "desc": "留白多，单一主色，文字少而精"},
    {"key": "vlog_real", "label": "真实vlog", "desc": "生活实拍感，暖色调，口语化贴纸"},
    {"key": "tech_neon", "label": "科技霓虹", "desc": "深色背景，霓虹描边，科技感光效"},
    {"key": "knowledge_card", "label": "干货知识卡", "desc": "分区排版，序号标签，信息清晰"},
    {"key": "emotion_warm", "label": "情绪治愈", "desc": "柔和渐变，手写字体，温暖氛围"},
    {"key": "funny_meme", "label": "搞笑梗图", "desc": "夸张表情，醒目箭头，弹幕字幕"},
    {"key": "luxury_gold", "label": "高级质感", "desc": "黑金配色，细线装饰，精致排版"},
]
STYLE_MAP = {s["key"]: s for s in COVER_STYLES}

# 接口要求的接入方版本号（主版本 >=1 即可）
SKILL_VERSION = "1.1.6"

_JOBS = {}
_LOCK = threading.Lock()


def styles():
    return COVER_STYLES


def _copy_text(draft):
    """从草稿里取可用于封面的文字：抖音标题优先，其次正文字段。"""
    r = (draft or {}).get("result") or {}
    dy = r.get("douyin") or {}
    t = (draft or {}).get("topic") or {}
    parts = []
    title = dy.get("title") or t.get("dy_title") or ""
    if title:
        parts.append(str(title))
    for k in ("hook", "body", "content", "text"):
        v = dy.get(k)
        if isinstance(v, str) and v.strip():
            parts.append(v.strip())
            break
    return "\n".join(parts)[:300]


def build_prompt(text, style_key, ratio, source):
    style = STYLE_MAP.get(style_key) or {"label": "通用", "desc": "清晰醒目的短视频封面"}
    lines = [
        "生成一张抖音短视频封面图。",
        "封面风格：%s（%s）。" % (style["label"], style["desc"]),
        "封面上要清晰呈现的文字（中文，原样保留，不要错字）：%s" % text,
    ]
    if ratio:
        lines.append("画面比例：%s。" % ratio)
    if source == "base":
        lines.append("以提供的底图为背景进行设计，保留底图主体，把文字排版到画面醒目位置。")
    lines.append("文字要大、易读，适合手机竖屏浏览。")
    return "\n".join(lines)


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _post_json(url, payload, timeout=60):
    """POST JSON，返回 (status, text)。接口认证用请求体里的 apiKey。"""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    try:
        with _opener().open(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, (e.read()[:1000].decode("utf-8", "replace") if e.fp else "")
    except Exception as e:
        return 0, repr(e)[:300]


def _json_body(txt, what):
    low = (txt or "").lstrip().lower()
    if low.startswith("<!doctype") or low.startswith("<html"):
        raise RuntimeError("%s返回的是网页首页，请确认接口地址填的是生图服务 API 地址（如 .../open_api/v2）" % what)
    try:
        return json.loads(txt)
    except Exception:
        raise RuntimeError("%s返回无法解析：%s" % (what, txt[:200]))


def _normalize_ratio(ratio):
    """把 3:4 / 9:16 / 1:1 这类比例规整为接口支持的 size。"""
    import re
    m = re.match(r"^\s*(\d+)\s*[:：xX×]\s*(\d+)\s*$", str(ratio or ""))
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        if w > 0 and h > 0:
            return "%d:%d" % (w, h)
    return ""


def _call_image_model(cfg, prompt, base_bytes=None, base_mime=None, size=None, ratio=None,
                      progress_cb=None):
    """按 moodmax 异步接口生图，返回图片 bytes。"""
    key = (cfg.get("api_key") or "").strip()
    base = (cfg.get("base_url") or "").strip().rstrip("/")
    model = (cfg.get("model") or "").strip()
    if not key or not base:
        raise RuntimeError("图片模型配置不完整，请先到「设置 → 授权设置」填写 KEY 和接口地址")
    # 兼容旧配置：model 误填成了 URL 或留空时，落到通用生图模型
    if not model or model.startswith("http"):
        model = "seedream-5.0-flash-volcano"

    def note(msg):
        if progress_cb:
            try:
                progress_cb(msg)
            except Exception:
                pass

    # ---- 1. 创建任务 ----
    params = {}
    r = _normalize_ratio(ratio) or _normalize_ratio(size)
    if r:
        params["size"] = r
    # 分辨率档位：默认 1K（省钱）；只接受 1K/2K/4K
    res = str(cfg.get("resolution") or "1K").strip().upper()
    params["resolution"] = res if res in ("1K", "2K", "4K") else "1K"
    payload = {
        "apiKey": key,
        "modelCode": model,
        "prompt": prompt,
        "skillVersion": SKILL_VERSION,
        "params": params,
    }
    if base_bytes:
        # 文档：参考图只支持公网 URL，不支持 Base64/本地文件
        ref = (cfg.get("reference_image_url") or "").strip()
        if not ref:
            raise RuntimeError("当前服务商的「上传底图」需要图片公网 URL，不支持本地文件。"
                               "请在「设置 → 授权设置」填一个可访问的图片地址，"
                               "或改用「从文案库选文案」的纯文字生图")
        payload["inputFiles"] = [{"type": "image", "url": ref}]

    note("任务已提交，等待生成…")
    st, txt = _post_json(base + "/create-task", payload)
    d = _json_body(txt, "创建任务接口")
    if st != 200 or d.get("code") != 0:
        raise RuntimeError("创建任务失败 HTTP %s：%s" % (st, (d.get("message") or txt)[:200]))
    task_id = (d.get("data") or {}).get("taskId")
    if task_id is None:
        raise RuntimeError("创建任务接口没有返回任务号")

    # ---- 2. 轮询任务 ----
    deadline = time.time() + 600
    last_status = ""
    while time.time() < deadline:
        st, txt = _post_json(base + "/query-task", {"apiKey": key, "taskId": task_id})
        d = _json_body(txt, "查询任务接口")
        if st != 200 or d.get("code") != 0:
            raise RuntimeError("查询任务失败 HTTP %s：%s" % (st, (d.get("message") or txt)[:200]))
        data = d.get("data") or {}
        status = str(data.get("status") or "").lower()
        if status != last_status:
            note("生成中（%s）…" % status)
            last_status = status
        if status == "completed":
            files = data.get("outputFiles") or []
            img_url = ""
            for f in files:
                if isinstance(f, dict) and f.get("url"):
                    img_url = f["url"]
                    break
            if not img_url:
                raise RuntimeError("任务已完成但接口没有返回图片地址")
            note("图片已生成，正在下载…")
            with _opener().open(img_url, timeout=180) as resp:
                return resp.read()
        if status == "failed":
            raise RuntimeError("任务失败：" + str(data.get("errorMessage") or "服务商未给出原因")[:200])
        time.sleep(3)
    raise RuntimeError("生图任务轮询超时（10 分钟）")


def _run(jid, cfg, prompt, base_bytes, base_mime, size, ratio, ratio_note,
         local_text=None, local_style=None):
    try:
        def note(msg):
            with _LOCK:
                if jid in _JOBS:
                    _JOBS[jid]["message"] = msg

        if base_bytes:
            # 底图模式：完全本地合成，把文字画到用户上传的图上，不走网络/图床
            from core import cover_local
            note("正在合成封面…")
            img = cover_local.compose(base_bytes, local_text or "", local_style or "bold_text",
                                      ratio)
        else:
            img = _call_image_model(cfg, prompt, base_bytes, base_mime, size, ratio, note)
        out_dir = os.path.join(store.get_config().get("image_dir", ""), "covers")
        os.makedirs(out_dir, exist_ok=True)
        name = "cover_%s.png" % time.strftime("%Y%m%d_%H%M%S")
        path = os.path.join(out_dir, name)
        with open(path, "wb") as f:
            f.write(img)
        with _LOCK:
            _JOBS[jid].update(status="done", path=path,
                              data_url="data:image/png;base64," + base64.b64encode(img).decode(),
                              message="生成成功啦")
    except Exception as e:
        with _LOCK:
            _JOBS[jid].update(status="failed", error=str(e))


def start(text, style_key, ratio, size, base_bytes=None, base_mime=None, source_title=""):
    """提交封面任务。返回 job_id。

    底图模式：本地合成，不需要图片模型授权。
    文案库模式：调用图片模型生图，需要先通过授权测试。
    """
    is_local = bool(base_bytes)
    cfg = basic_auth.load().get("image") or {}
    if not is_local and not basic_auth.image_verified(cfg):
        raise RuntimeError("图片模型还没通过测试，请先到「设置 → 授权设置」完成图片模型测试")
    source = "base" if is_local else "copy"
    prompt = build_prompt(text, style_key, ratio, source)
    jid = uuid.uuid4().hex[:12]
    with _LOCK:
        _JOBS[jid] = {"status": "running", "message": "正在生成中，请稍候…",
                      "title": source_title, "style": style_key, "ratio": ratio}
    threading.Thread(
        target=_run,
        args=(jid, cfg, prompt, base_bytes, base_mime, size, ratio, ratio, text, style_key),
        daemon=True,
    ).start()
    return jid


def get_job(jid):
    with _LOCK:
        j = _JOBS.get(jid)
        return dict(j) if j else None


def copy_text_from_draft(draft):
    return _copy_text(draft)
