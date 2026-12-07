# -*- coding: utf-8 -*-
"""基础授权：图片模型接入 + AI 大模型 API。

照搬 GEO 增长指挥中心「基础授权」里两个能力的实现：
  1) 图片模型接入 —— OpenAI 兼容 /images/generations，支持 POST / GET，测试时真发一次请求；
  2) AI 大模型授权 —— OpenAI 兼容 /chat/completions，可接多个接口，测试通过才生效。

与 GEO 的差异：本项目是单机单用户，没有「公司档案」概念，配置统一落 data/basic_auth.json。
API KEY 不明文回给前端（public() 只给掩码 + 是否已配置）。
"""
import hashlib
import json
import os
import re
import threading
import urllib.error
import urllib.request
from urllib.parse import urlencode

from . import store

_LOCK = threading.Lock()


# ---------------------------------------------------------------- 落库
def _blank():
    return {
        "image": {"api_key": "", "base_url": "", "model": "", "method": "POST",
                  "tested": False, "sig": "", "at": "", "note": ""},
        "llms": [],   # [{id, name, api_key, base_url, model, tested, sig, at, note}]
    }


def load():
    d = store._read("basic_auth.json", {})
    out = _blank()
    if isinstance(d, dict):
        if isinstance(d.get("image"), dict):
            out["image"].update(d["image"])
        if isinstance(d.get("llms"), list):
            out["llms"] = [x for x in d["llms"] if isinstance(x, dict)]
    return out


def _save(data):
    with _LOCK:
        store._write("basic_auth.json", data)


def _now():
    import time
    return time.strftime("%Y-%m-%d %H:%M")


def _mask(key):
    key = str(key or "")
    if not key:
        return ""
    return key[:4] + "****" + key[-4:] if len(key) > 10 else "****"


# ---------------------------------------------------------------- 前端视图（隐藏 KEY）
def public():
    """给前端展示的授权状态，API KEY 只回掩码。"""
    d = load()
    img = d["image"]
    llms = []
    for c in d["llms"]:
        llms.append({
            "id": c.get("id", ""), "name": c.get("name", ""),
            "api_key_masked": _mask(c.get("api_key")),
            "base_url": c.get("base_url", ""), "model": c.get("model", ""),
            "tested": bool(c.get("tested")), "at": c.get("at", ""),
            "note": c.get("note", ""),
        })
    return {
        "image": {
            "api_key_masked": _mask(img.get("api_key")),
            "api_key_set": bool((img.get("api_key") or "").strip()),
            "base_url": img.get("base_url", ""), "model": img.get("model", ""),
            "method": img.get("method", "POST"), "tested": bool(img.get("tested")),
            "at": img.get("at", ""), "note": img.get("note", ""),
        },
        "llms": llms,
        "image_ready": image_verified(img),
        "llm_ready": any(_llm_ok(c) for c in d["llms"]),
    }


# ================================================================ 图片模型接入
def _image_method(cfg):
    m = str(cfg.get("method") or "").strip().upper()
    return m if m in ("POST", "GET") else "POST"


def _image_sig(cfg):
    parts = [str(cfg.get(k) or "").strip() for k in ("api_key", "base_url", "model")]
    m = str(cfg.get("method") or "").strip().upper()
    if m:
        parts.append(m)
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def image_verified(cfg=None):
    cfg = cfg if cfg is not None else load()["image"]
    return bool(cfg.get("tested")) and cfg.get("sig") == _image_sig(cfg) \
        and bool((cfg.get("api_key") or "").strip())


def image_test(cfg):
    """测试图片模型并把通过的配置落库（签名防前端伪造）。"""
    res = _image_test_inner(cfg)
    d = load()
    rec = {"api_key": (cfg.get("api_key") or "").strip(),
           "base_url": (cfg.get("base_url") or "").strip().rstrip("/"),
           "model": (cfg.get("model") or "").strip(),
           "method": _image_method(cfg)}
    # 留空表示沿用上次已保存的 key（前端只回掩码，不回明文）
    if not rec["api_key"]:
        rec["api_key"] = d["image"].get("api_key", "")
    rec.update(tested=bool(res.get("ok")), sig=_image_sig(rec) if res.get("ok") else "",
               at=_now(), note=res.get("note") or res.get("error") or "")
    d["image"] = rec
    _save(d)
    res["public"] = public()
    return res


def _image_test_inner(cfg):
    """按 baseURL + KEY 真发一次请求：先 /models 轻探，再按所选方式发一张最小图。"""
    key = (cfg.get("api_key") or "").strip()
    base = (cfg.get("base_url") or "").strip().rstrip("/")
    model = (cfg.get("model") or "").strip()
    method = _image_method(cfg)
    missing = [n for n, v in (("API KEY", key), ("接口地址", base), ("模型名", model)) if not v]
    if missing:
        return {"ok": False, "error": "请先填写：" + "、".join(missing)}
    if not base.startswith("http"):
        return {"ok": False, "error": "接口地址要以 http:// 或 https:// 开头"}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(url, payload=None, timeout=12, verb=None):
        v = verb or ("POST" if payload is not None else "GET")
        data = json.dumps(payload).encode("utf-8") if (v == "POST" and payload is not None) else None
        req = urllib.request.Request(url, data=data, method=v)
        req.add_header("Authorization", "Bearer " + key)
        req.add_header("Content-Type", "application/json")
        try:
            with opener.open(req, timeout=timeout) as resp:
                return resp.status, resp.read()[:4000].decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, (e.read()[:2000].decode("utf-8", "replace") if e.fp else "")
        except Exception as e:
            return 0, repr(e)[:200]

    st, body = call(base + "/models", verb="GET")
    if st == 200 and model and (model.lower() in body.lower() or '"data"' in body):
        found = model.lower() in body.lower()
        return {"ok": True, "route": "/models", "model_found": found, "method": method,
                "note": "接口连通、KEY 有效" + ("，模型名已确认" if found else "（模型名不在列表里，仍可尝试出图）")}
    if st == 0:
        hint = ""
        low = body.lower()
        if "timed out" in low or "10060" in low:
            hint = "（连接超时：当前网络到不了这个域名，换国内可达的中转地址）"
        elif "name or service" in low or "getaddrinfo" in low:
            hint = "（域名解析失败，检查接口地址是否写错）"
        elif "refused" in low:
            hint = "（端口拒绝连接，检查接口地址和端口）"
        return {"ok": False, "error": "接口连不上%s" % (hint or "：" + body[:160])}

    payload = {"model": model, "prompt": "a white square on white background", "n": 1, "size": "512x512"}
    if method == "GET":
        st2, body2 = call(base + "/images/generations?" + urlencode(payload), verb="GET")
    else:
        st2, body2 = call(base + "/images/generations", payload, verb="POST")
    if st2 == 200:
        return {"ok": True, "route": "/images/generations", "model_found": True, "method": method,
                "note": "已成功出图（%s 请求），接口、KEY、模型名都可用" % method}
    detail = (body2 or body or "").strip()[:240]
    hint = ""
    other = "GET" if method == "POST" else "POST"
    if st2 == 405 or st == 405:
        hint = "（请求方式不对：这个地址不接受 %s，把「请求方式」切成 %s 再试）" % (method, other)
    elif st in (401, 403) or st2 in (401, 403):
        hint = "（KEY 无效或无权限）"
    elif st2 == 404 or st == 404:
        hint = "（接口地址不对，检查 baseURL 是否为 /v1 结尾）"
    elif st2 == 400:
        hint = "（模型名可能不存在）"
    return {"ok": False, "error": "测试失败 %s%s %s" % (st2 or st, hint, detail), "method": method}


# ================================================================ AI 大模型授权
def _llm_sig(cfg):
    raw = "|".join(str(cfg.get(k) or "").strip() for k in ("api_key", "base_url", "model"))
    return hashlib.sha256(("llm|" + raw).encode("utf-8")).hexdigest()


def _llm_ok(cfg):
    return bool(cfg.get("tested") and cfg.get("api_key") and cfg.get("base_url")
                and cfg.get("model") and cfg.get("sig") == _llm_sig(cfg))


def llm_configs():
    """当前生效的接口列表（只含字段，不含测试元信息），供生成时调用。"""
    d = load()
    out = []
    for c in d["llms"]:
        if _llm_ok(c):
            out.append({k: str(c[k]).strip() for k in ("id", "name", "api_key", "base_url", "model") if k in c})
    return out


def llm_chat(cfg, prompt, timeout=120, max_tokens=None):
    """发一轮对话，返回文本；失败抛 RuntimeError。"""
    base = cfg["base_url"].rstrip("/")
    payload = {"model": cfg["model"], "messages": [{"role": "user", "content": prompt}], "stream": False}
    if max_tokens:
        payload["max_tokens"] = max_tokens
    req = urllib.request.Request(base + "/chat/completions", data=json.dumps(payload).encode("utf-8"), method="POST")
    req.add_header("Authorization", "Bearer " + cfg["api_key"])
    req.add_header("Content-Type", "application/json")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        detail = (e.read()[:300].decode("utf-8", "replace") if e.fp else "")
        hint = {401: "（KEY 无效）", 403: "（KEY 无权限）", 404: "（接口地址不对，一般以 /v1 结尾）",
                400: "（模型名可能不对）", 429: "（请求太频繁或额度用完）"}.get(e.code, "")
        raise RuntimeError("API 返回 %s%s %s" % (e.code, hint, detail))
    except Exception as e:
        raise RuntimeError("API 连不上：%s" % repr(e)[:160])
    if body.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        raise RuntimeError("接口地址返回的是网页，不是模型接口（地址可能少了 /v1）")
    try:
        d = json.loads(body)
        text = d["choices"][0]["message"].get("content") or ""
    except Exception:
        raise RuntimeError("API 返回格式不认识：" + body[:200])
    if isinstance(text, list):
        text = "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in text)
    if not str(text).strip():
        raise RuntimeError("API 回答为空")
    return str(text)


def _llm_similar_models(key, base, model):
    fam = re.split(r"[-_.:/\s]", model.lower())[0] or model.lower()
    try:
        req = urllib.request.Request(base.rstrip("/") + "/models")
        req.add_header("Authorization", "Bearer " + key)
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=15) as resp:
            ids = [str(x.get("id") or "") for x in json.loads(resp.read().decode("utf-8", "replace")).get("data") or []]
    except Exception:
        return []
    return sorted({i for i in ids if fam in i.lower() and i != model})[:12]


def llm_test(cfg):
    """真实发一句话测试；通过就落库生效，返回 id。"""
    key = (cfg.get("api_key") or "").strip()
    base = (cfg.get("base_url") or "").strip().rstrip("/")
    model = (cfg.get("model") or "").strip()
    missing = [n for n, v in (("API KEY", key), ("接口地址", base), ("模型名", model)) if not v]
    if missing:
        return {"ok": False, "error": "请先填写：" + "、".join(missing)}
    if not base.startswith("http"):
        return {"ok": False, "error": "接口地址要以 http:// 或 https:// 开头"}
    tries = [base] + ([base + "/v1"] if not re.search(r"/v\d+[a-z]*$", base, re.I) else [])
    first = ""
    for b in tries:
        try:
            txt = llm_chat({"api_key": key, "base_url": b, "model": model}, "请只回复两个字母：OK",
                           timeout=60, max_tokens=50)
        except RuntimeError as e:
            first = first or str(e)
            if "网页" in str(e) or "404" in str(e):
                continue
            if "400" in str(e) or "模型名" in str(e):
                alt = _llm_similar_models(key, b, model)
                if alt:
                    return {"ok": False, "error": "%s。这个接口现在能用的同类模型（挑一个填进模型名）：%s"
                            % (e, "、".join(alt))}
            return {"ok": False, "error": str(e)}
        # 通过 → 落库
        rec = {"api_key": key, "base_url": b, "model": model,
               "name": (cfg.get("name") or "").strip(), "tested": True}
        rec["sig"] = _llm_sig(rec)
        rec["at"] = _now()
        rec["note"] = "模型回复：%s" % txt.strip()[:30]
        d = load()
        rid = str(cfg.get("id") or "").strip()
        if not rid:
            n = 1
            while "a%d" % n in {x.get("id") for x in d["llms"]}:
                n += 1
            rid = "a%d" % n
        rec["id"] = rid
        found = False
        for i, x in enumerate(d["llms"]):
            if x.get("id") == rid:
                d["llms"][i] = rec
                found = True
                break
        if not found:
            d["llms"].append(rec)
        _save(d)
        note = "接口、KEY、模型名都可用（模型回复：%s）" % txt.strip()[:30]
        if b != base:
            note += "；接口地址已自动补成 %s" % b
        return {"ok": True, "note": note, "base_url": b, "id": rid, "at": rec["at"], "public": public()}
    return {"ok": False, "error": first}


def llm_clear(api_id):
    d = load()
    d["llms"] = [x for x in d["llms"] if str(x.get("id")) != str(api_id)]
    _save(d)
    return {"ok": True, "public": public()}
