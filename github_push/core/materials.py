# -*- coding: utf-8 -*-
"""公司参考资料库。

作用：生成文案时勾选公司资料（公司介绍 / 服务范围 / 报价 / 案例 / 合规话术等），
作为提示词上下文注入，让文案里的数据、承诺、卖点来自真实公司信息而不是模型编造。

支持：手工粘贴、.txt/.md/.csv/.json 导入、.html 导入（抽取正文）。
每份资料带：名称、分类、内容、是否启用。
"""
import io
import json
import os
import re
import time

from bs4 import BeautifulSoup

from . import store

DEFAULT_CATEGORIES = [
    "公司简介",
    "服务范围",
    "报价体系",
    "客户案例",
    "团队与实力",
    "合规与话术",
    "交付流程",
    "其他",
]


def get_materials():
    return store._read("materials.json", [])


def save_materials(items):
    with store._LOCK:
        store._write("materials.json", items)
    return items


def _gen_id(items):
    return "m%d" % (len(items) + 1)


def add_material(name, content, category="其他", source="manual", file_path=""):
    items = get_materials()
    items.append({
        "id": _gen_id(items),
        "name": (name or "未命名资料").strip(),
        "category": category if category in DEFAULT_CATEGORIES else "其他",
        "content": content or "",
        "source": source,
        "file_path": file_path or "",   # 上传文件的本地路径，生成文案时可回传到豆包对话
        "enabled": True,
        "created_at": time.strftime("%Y-%m-%d %H:%M"),
    })
    save_materials(items)
    return items[-1]


def update_material(mid, patch):
    items = get_materials()
    for it in items:
        if it["id"] == mid:
            it.update(patch or {})
            break
    save_materials(items)
    return [it for it in items if it["id"] == mid]


def delete_material(mid):
    items = [it for it in get_materials() if it["id"] != mid]
    save_materials(items)
    return items


TEXT_EXTS = (".txt", ".md", ".markdown", ".csv", ".json", ".html", ".htm", ".log", ".xml", ".yaml", ".yml")


def _extract_text(path, ext):
    """把文件转成可注入提示词的文本。二进制文件（pdf/docx/xlsx/图片等）无法直接读取正文，返回说明占位。"""
    if ext in (".html", ".htm"):
        with io.open(path, "r", encoding="utf-8", errors="ignore") as f:
            soup = BeautifulSoup(f.read(), "html.parser")
        for t in soup(["script", "style"]):
            t.decompose()
        return re.sub(r"\n{3,}", "\n\n", soup.get_text("\n")).strip()
    if ext == ".json":
        with io.open(path, "r", encoding="utf-8", errors="ignore") as f:
            raw = f.read()
        try:
            return json.dumps(json.loads(raw), ensure_ascii=False, indent=2)
        except Exception:
            return raw
    if ext in TEXT_EXTS:
        with io.open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    size = os.path.getsize(path)
    return "（已导入文件，格式 %s，大小 %d 字节。系统暂不能直接读取该格式的正文，请把关键信息以文字形式补充到此处。）" % (ext or "未知", size)


def import_file(path, name=None, category="其他"):
    ext = os.path.splitext(path)[1].lower()
    content = _extract_text(path, ext)
    return add_material(name or os.path.basename(path), content, category,
                        source="file", file_path=os.path.abspath(path))


def selected_context(material_ids=None):
    """返回要注入提示词的公司资料文本。material_ids 为 None 时取全部启用项。"""
    items = get_materials()
    if material_ids is None:
        chosen = [it for it in items if it.get("enabled")]
    else:
        want = set(material_ids or [])
        chosen = [it for it in items if it["id"] in want]
    if not chosen:
        return ""
    parts = []
    for it in chosen:
        parts.append("【%s｜%s】\n%s" % (it.get("name", ""), it.get("category", ""), (it.get("content") or "").strip()))
    return "\n\n".join(parts)


def selected_file_paths(material_ids=None):
    """返回勾选资料中「有本地文件」的绝对路径列表（用于上传到豆包对话）。

    手工粘贴的资料没有文件，只走提示词文本；导入的文件则原样上传到豆包，
    让豆包能直接读取 PPT / 图片 / PDF 等非文本格式里的信息。
    """
    items = get_materials()
    if material_ids is None:
        chosen = [it for it in items if it.get("enabled")]
    else:
        want = set(material_ids or [])
        chosen = [it for it in items if it["id"] in want]
    paths = []
    for it in chosen:
        fp = it.get("file_path")
        if fp and os.path.exists(fp):
            paths.append(fp)
    return paths


def summary():
    items = get_materials()
    return {
        "items": items,
        "categories": DEFAULT_CATEGORIES,
        "total": len(items),
        "enabled": len([it for it in items if it.get("enabled")]),
    }
