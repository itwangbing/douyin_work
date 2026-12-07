# -*- coding: utf-8 -*-
"""抖音链接抓取与拆解。

抖音网页端有强反爬，因此采用「多路尝试 + 人工兜底」策略：
1. 短链还原：v.douyin.com/xxx → 302 → 真实视频页
2. 页面内嵌 JSON 提取（RENDER_DATA / _ROUTER_DATA / __INIT_PROPS__）
3. 退化提取：og:title / og:description / meta description / 标题
4. 全部失败 → 返回 need_manual，前端让用户粘贴文案/口播稿/字幕文本

这样保证「无论平台是否反爬，拆解流程都不会卡死」。
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers=HEADERS)
    opener = urllib.request.build_opener()
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read()
        for enc in ("utf-8", "gbk", "gb18030"):
            try:
                return resp.geturl(), raw.decode(enc)
            except Exception:
                continue
        return resp.geturl(), raw.decode("utf-8", "ignore")


def _get_safe(url, timeout=15):
    try:
        return _get(url, timeout)
    except Exception as e:
        return None, "ERR:%s" % e


def normalize_link(url):
    """把用户粘贴的各种抖音链接（含分享文案）规整成 URL。"""
    if not url:
        return ""
    u = url.strip()
    m = re.search(r"https?://[^\s一-鿿，。！？]+", u)
    if m:
        u = m.group(0)
    u = u.rstrip(".,;，。；！!？?、）)】]〉》")
    return u


def extract_id(url):
    """从链接里提取 aweme id。"""
    patterns = [
        r"/video/(\d{6,})",
        r"/note/(\d{6,})",
        r"/share/video/(\d{6,})",
        r"modal_id=(\d{6,})",
        r"aweme_id=(\d{6,})",
    ]
    for p in patterns:
        m = re.search(p, url)
        if m:
            return m.group(1)
    return ""


def _walk_find(obj, keys, depth=0):
    """在嵌套 JSON 中递归找第一个含指定 key 的字典。"""
    if depth > 8:
        return None
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and obj[k]:
                return obj[k]
        for v in obj.values():
            r = _walk_find(v, keys, depth + 1)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _walk_find(v, keys, depth + 1)
            if r is not None:
                return r
    return None


def _parse_embedded_json(html):
    """从页面 HTML 中提取内嵌 JSON。"""
    blobs = []
    for pattern in (
        r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>",
        r"self\.__pace_f\.push\(\[1,\s*\"(.*?)\"\]\)",
        r"<script id=\"RENDER_DATA\"[^>]*>(.*?)</script>",
        r"window\.__INITIAL_STATE__\s*=\s*(\{.*?\})\s*</script>",
    ):
        for m in re.finditer(pattern, html, re.S):
            raw = m.group(1)
            try:
                raw2 = urllib.parse.unquote(raw)
            except Exception:
                raw2 = raw
            try:
                blobs.append(json.loads(raw2))
            except Exception:
                continue
    return blobs


def _from_json(blobs):
    for obj in blobs:
        desc = _walk_find(obj, ["desc", "content_desc"])
        if not desc:
            continue
        aweme = _walk_find(obj, ["aweme_detail", "awemeDetail"])
        video = {}
        if isinstance(aweme, dict):
            video = aweme.get("video") or {}
        duration = (video.get("duration") or 0) / 1000.0 if isinstance(video, dict) else 0
        tags = []
        txt_extra = _walk_find(obj, ["text_extra"]) or []
        if isinstance(txt_extra, list):
            for t in txt_extra:
                if isinstance(t, dict) and t.get("hashtag_name"):
                    tags.append(t["hashtag_name"])
        stats = _walk_find(obj, ["statistics"]) or {}
        author = _walk_find(obj, ["nickname"]) or ""
        return {
            "desc": str(desc),
            "duration": round(duration, 1) if duration else 0,
            "tags": tags,
            "stats": stats if isinstance(stats, dict) else {},
            "author": str(author) if author else "",
        }
    return None


def _from_meta(html):
    def grab(prop):
        for pat in (
            r'<meta[^>]+property=["\']%s["\'][^>]+content=["\'](.*?)["\']' % prop,
            r'<meta[^>]+content=["\'](.*?)["\'][^>]+property=["\']%s["\']' % prop,
            r'<meta[^>]+name=["\']%s["\'][^>]+content=["\'](.*?)["\']' % prop,
        ):
            m = re.search(pat, html, re.S | re.I)
            if m:
                return m.group(1).strip()
        return ""

    title = grab("og:title")
    desc = grab("og:description") or grab("description")
    if not title:
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        if m:
            title = re.sub(r"\s+", " ", m.group(1)).strip()
    tags = re.findall(r"#([^\s#，。,\"'<>]{2,20})", desc or "")
    return {
        "desc": desc or "",
        "title": title or "",
        "tags": list(dict.fromkeys(tags)),
        "duration": 0,
        "stats": {},
        "author": "",
    }


def fetch(url):
    """抓取抖音视频基础信息。返回 dict：ok/status/data。"""
    raw_url = normalize_link(url)
    if not raw_url:
        return {"ok": False, "status": "empty", "message": "请输入抖音链接"}

    final_url, html = _get_safe(raw_url)
    if final_url is None:
        return {
            "ok": False,
            "status": "need_manual",
            "message": "无法直接访问该链接（抖音反爬或需要登录）。请粘贴视频文案/口播稿/字幕文本，软件将基于文本完成风格拆解。",
            "url": raw_url,
            "video_id": extract_id(raw_url),
        }

    data = None
    try:
        blobs = _parse_embedded_json(html)
        if blobs:
            data = _from_json(blobs)
    except Exception:
        data = None

    if not data or not data.get("desc"):
        meta = _from_meta(html)
        if meta.get("desc") or meta.get("title"):
            data = {
                "desc": meta["desc"] or meta["title"],
                "title": meta.get("title", ""),
                "tags": meta.get("tags", []),
                "duration": 0,
                "stats": {},
                "author": "",
            }
        else:
            return {
                "ok": False,
                "status": "need_manual",
                "message": "链接可打开但未取到文案内容（抖音网页端动态渲染）。请粘贴视频文案/口播稿/字幕文本，软件将基于文本完成风格拆解。",
                "url": raw_url,
                "video_id": extract_id(raw_url),
                "html_head": html[:1500],
            }

    data["url"] = raw_url
    data["final_url"] = final_url
    data["video_id"] = extract_id(final_url) or extract_id(raw_url)
    data["ok"] = True
    data["status"] = "ok"
    if not data.get("tags") and data.get("desc"):
        data["tags"] = list(dict.fromkeys(re.findall(r"#([^\s#，。,]{2,20})", data["desc"])))
    return data


def split_script(text):
    """把口播稿/字幕按行拆成镜头片段，供结构分析。"""
    lines = [re.sub(r"\s+", " ", l).strip() for l in (text or "").split("\n")]
    return [l for l in lines if l]
