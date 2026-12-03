# -*- coding: utf-8 -*-
"""豆包（火山方舟 / Ark）API 客户端。

授权方式：用户在软件里手动填写 API Key 与模型（endpoint id），保存在本地 config.json，
不经过任何第三方代理。
"""
import json
import urllib.error
import urllib.request

from . import store


class DoubaoError(Exception):
    pass


def _post_json(url, headers, payload, timeout=120):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "ignore")[:800]
        except Exception:
            pass
        raise DoubaoError("接口返回 HTTP %s\n%s" % (e.code, detail))
    except urllib.error.URLError as e:
        raise DoubaoError("网络连接失败：%s（若本机走代理，请检查代理设置）" % e.reason)
    except Exception as e:
        raise DoubaoError("请求异常：%s" % e)


def _get_json(url, headers, timeout=60):
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "ignore")[:800]
        except Exception:
            pass
        raise DoubaoError("接口返回 HTTP %s\n%s" % (e.code, detail))
    except Exception as e:
        raise DoubaoError("请求异常：%s" % e)


def _endpoint(cfg):
    base = (cfg.get("base_url") or "").rstrip("/")
    if not base:
        raise DoubaoError("未配置 base_url")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def _headers(cfg):
    key = (cfg.get("api_key") or "").strip()
    if not key:
        raise DoubaoError("未配置 API Key，请在「授权设置」中手动添加豆包授权")
    return {
        "Content-Type": "application/json",
        "Authorization": "Bearer %s" % key,
    }


def _pick_model(cfg, use_vision=False):
    if use_vision:
        m = (cfg.get("vision_model") or "").strip() or (cfg.get("model") or "").strip()
    else:
        m = (cfg.get("model") or "").strip()
    if not m:
        raise DoubaoError("未配置模型（endpoint id），请在「授权设置」中填写")
    return m


def chat(messages, model=None, temperature=None, json_mode=False, use_vision=False):
    """调用豆包 chat completions，返回 assistant 文本。"""
    cfg = store.get_config()
    m = model or _pick_model(cfg, use_vision)
    payload = {
        "model": m,
        "messages": messages,
        "temperature": cfg.get("temperature", 0.85) if temperature is None else temperature,
        "max_tokens": cfg.get("max_tokens", 4000),
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    data = _post_json(_endpoint(cfg), _headers(cfg), payload)
    try:
        content = data["choices"][0]["message"]["content"]
    except Exception:
        raise DoubaoError("返回格式异常：%s" % json.dumps(data, ensure_ascii=False)[:600])
    if isinstance(content, list):  # 部分模型返回分段数组
        content = "".join(x.get("text", "") for x in content)
    return content or ""


def chat_json(messages, model=None, temperature=0.4, use_vision=False, fallback=False):
    """调用模型并解析 JSON。fallback=True 时，JSON 解析失败则用正则兜底提取。"""
    text = chat(messages, model=model, temperature=temperature, json_mode=False, use_vision=use_vision)
    obj = parse_json(text)
    if obj is None and fallback:
        obj = parse_json_loose(text)
    return obj, text


def parse_json(text):
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.split("```")[1]
        if t.startswith("json"):
            t = t[4:]
    t = t.strip()
    try:
        return json.loads(t)
    except Exception:
        pass
    # 截取最外层大括号
    i, j = t.find("{"), t.rfind("}")
    if i != -1 and j > i:
        try:
            return json.loads(t[i:j + 1])
        except Exception:
            return None
    return None


def parse_json_loose(text):
    """容忍模型输出多余文本 / 尾逗号 / 中文引号。"""
    t = (text or "").strip()
    t = t.replace("“", '"').replace("”", '"').replace("：", ":")
    t = t.replace("，}", "}").replace(",}", "}")
    i, j = t.find("{"), t.rfind("}")
    if i == -1 or j <= i:
        return None
    body = t[i:j + 1]
    try:
        return json.loads(body)
    except Exception:
        try:
            return json.loads(re.sub(r",\s*([}\]])", r"\1", body))
        except Exception:
            return None


def test_connection():
    """测试授权是否可用：发一个极短的请求。"""
    cfg = store.get_config()
    payload = {
        "model": _pick_model(cfg),
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 16,
    }
    data = _post_json(_endpoint(cfg), _headers(cfg), payload, timeout=30)
    ok = bool(data.get("choices"))
    usage = data.get("usage") or {}
    return {
        "ok": ok,
        "model": payload["model"],
        "usage": usage,
        "message": "授权可用，模型 %s 响应正常" % payload["model"] if ok else "响应异常",
    }


def list_models():
    """尝试列出方舟可用模型（若接口未开通则返回提示）。"""
    cfg = store.get_config()
    base = (cfg.get("base_url") or "").rstrip("/")
    if base.endswith("/api/v3"):
        base = base[: -len("/api/v3")]
    url = base + "/api/v3/models"
    return _get_json(url, _headers(cfg))
