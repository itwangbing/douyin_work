# -*- coding: utf-8 -*-
"""选题清单解析器。

支持两类输入：
1. Markdown 表格（30条选题清单_可复制版.md）：`| # | 组别 | 主题 | 抖音标题 | 视频号标题 | 核心关键词 | CTA |`
2. HTML 报告（跨境视频关键词调研与30条双平台选题.html）：`div.topic` 结构，含完整钩子/结构/形式CTA

另外从两份文件中抽取关键词词表（抖音词簇、视频号词簇、核心关键词统计）。
"""
import io
import os
import re

from bs4 import BeautifulSoup

MD_TABLE_HEADER = ("抖音标题", "视频号标题", "核心关键词")


# ============================================================ 通用工具
def _clean(s):
    if s is None:
        return ""
    s = s.replace("\u00a0", " ").replace("\u3000", " ")
    return re.sub(r"\s+", " ", s).strip()


def _split_md_row(line):
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [_clean(c) for c in line.split("|")]


def _is_sep_row(cells):
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c or "") for c in cells)


# ============================================================ Markdown 解析
def parse_markdown(text):
    """解析 Markdown：返回 topics / keywords / meta。"""
    text = text.replace("\r\n", "\n")
    lines = text.split("\n")

    topics = []
    keywords = []
    meta = {"title": "", "date": "", "audience": ""}

    # 标题
    m = re.search(r"^#\s+(.+)$", text, re.M)
    if m:
        meta["title"] = _clean(m.group(1))
    m = re.search(r"调研日期[：:]\s*([0-9\-年月日]+)", text)
    if m:
        meta["date"] = _clean(m.group(1))
    m = re.search(r"面向[：:]\s*(.+)", text)
    if m:
        meta["audience"] = _clean(m.group(1))

    # ---- 30 条选题表
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("|") and "抖音标题" in line:
            header = _split_md_row(line)
            # 表头可能是两列合并的怪表头，做一次柔性匹配
            cols = {"num": 0, "group": 1, "theme": 2, "dy": 3, "sph": 4, "kw": 5, "cta": 6}
            idx_dy = next((k for k, v in enumerate(header) if "抖音" in v), None)
            idx_sph = next((k for k, v in enumerate(header) if "视频号" in v), None)
            idx_kw = next((k for k, v in enumerate(header) if "关键词" in v), None)
            idx_cta = next((k for k, v in enumerate(header) if "CTA" in v.upper()), None)
            if idx_dy is None:
                i += 1
                continue
            cols["dy"] = idx_dy
            cols["sph"] = idx_sph if idx_sph is not None else idx_dy + 1
            cols["kw"] = idx_kw if idx_kw is not None else idx_dy + 2
            cols["cta"] = idx_cta if idx_cta is not None else cols["kw"] + 1
            cols["group"] = 1 if len(header) > 1 else 0
            cols["theme"] = 2 if len(header) > 2 else cols["group"] + 1

            j = i + 1
            while j < len(lines):
                l2 = lines[j].strip()
                if not l2.startswith("|"):
                    if topics and not l2.strip():
                        break
                    if topics:
                        break
                    j += 1
                    continue
                cells = _split_md_row(l2)
                if _is_sep_row(cells):
                    j += 1
                    continue
                if not cells or not re.fullmatch(r"\d+", cells[0] or ""):
                    break

                def get(idx):
                    return cells[idx] if idx < len(cells) else ""

                topics.append({
                    "no": int(cells[0]),
                    "group": get(cols["group"]),
                    "theme": get(cols["theme"]),
                    "dy_title": get(cols["dy"]),
                    "sph_title": get(cols["sph"]),
                    "keywords": get(cols["kw"]),
                    "cta": get(cols["cta"]),
                    "structure": "",
                    "format": "",
                    "source": "md",
                })
                j += 1
            i = j
            continue
        i += 1

    # ---- 关键词词表（词簇 | 关键词 | 意图 | 热度）
    for blk in re.findall(r"^(\|[^\n]*\|)\n(\|[^\n]*\|)\n((?:\|[^\n]*\|\n?)+)", text, re.M):
        pass
    for line in lines:
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = _split_md_row(s)
        if len(cells) < 2:
            continue
        head = cells[0]
        if "词簇" in head and "关键词" in head:
            continue
        if not cells[1]:
            continue
        # 词簇行：关键词单元以 、 分隔
        if "、" in cells[1] and len(cells[1]) > 8 and len(cells) >= 3 and cells[2] in (
                "入门决策", "找货找机会", "提效救链接", "找解决方案", "避险", "比价找服务商",
                "偏宏观、企业视角", "更接近采购询价", "常与微信生态词共现"):
            keywords.append({
                "cluster": cells[0].replace("**", "").strip(),
                "words": [w for w in re.split(r"[、，,]", cells[1]) if w.strip()],
                "intent": cells[2] if len(cells) > 2 else "",
                "heat": cells[3] if len(cells) > 3 else "",
                "platform": "抖音" if "视频号" not in head and "差别" not in head else "视频号",
            })

    # ---- 核心关键词统计（关键词 | 是否有卖家搜索 | 判断与证据 | 建议用法）
    for line in lines:
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = _split_md_row(s)
        if len(cells) < 4:
            continue
        kw = cells[0].replace("**", "").strip()
        if not kw or kw.startswith("关键词") or _is_sep_row(cells):
            continue
        if cells[1] in ("有卖家搜索", "是否有卖家搜索"):
            continue
        if any(ch in kw for ch in "。？！（）") and len(kw) > 25:
            continue
        keywords.append({
            "cluster": "核心关键词",
            "words": [kw],
            "intent": cells[1],
            "heat": "",
            "platform": "",
            "evidence": cells[2],
            "advice": cells[3],
            "focus": True,
        })

    return {"topics": topics, "keywords": keywords, "meta": meta}


# ============================================================ HTML 解析
def parse_html(text):
    """解析 HTML 报告：div.topic 逐条抽取完整信息 + 关键词表格。"""
    soup = BeautifulSoup(text, "html.parser")

    meta = {"title": "", "date": "", "audience": ""}
    h1 = soup.find("h1")
    if h1:
        meta["title"] = _clean(h1.get_text(" "))
    sub = soup.select_one(".sub")
    if sub:
        meta["audience"] = _clean(sub.get_text(" "))
    for chip in soup.select(".chip"):
        t = chip.get_text(" ")
        if "调研日期" in t:
            meta["date"] = _clean(t.replace("调研日期：", "").replace("调研日期:", ""))

    topics = []
    for div in soup.select("div.topic"):
        num_el = div.select_one(".num")
        grp_el = div.select_one(".group")
        title_el = div.select_one(".topic-t")
        no = int(_clean(num_el.get_text())) if num_el and _clean(num_el.get_text()).isdigit() else len(topics) + 1

        dy_el = div.select_one(".dy")
        sph_el = div.select_one(".sph")

        def plat(block):
            if not block:
                return {"title": "", "desc": ""}
            ti = block.select_one(".ti")
            full = _clean(block.get_text(" "))
            ti_txt = _clean(ti.get_text(" ")) if ti else ""
            # 描述 = 去掉标题后的剩余文本
            desc = full
            if ti_txt and desc.startswith(ti_txt):
                desc = desc[len(ti_txt):]
            desc = _clean(re.sub(r"^(抖音版|视频号版)", "", desc))
            return {"title": ti_txt.strip("「」“”\""), "desc": desc}

        dy = plat(dy_el)
        sph = plat(sph_el)

        rowlines = {}
        for rl in div.select(".rowline"):
            text_all = _clean(rl.get_text(" "))
            m = re.match(r"^([^:：]{2,8})[：:]\s*(.*)$", text_all)
            if m:
                rowlines[m.group(1).strip()] = _clean(m.group(2))
        kw_line = rowlines.get("关键词", "")
        kw_line = re.sub(r"\s*(问题词|高意图|核心词|品类词|报价词|案例词|服务商词)\s*$", "", kw_line)
        keywords = [k.strip() for k in re.split(r"[、，,]", kw_line) if k.strip()]

        topics.append({
            "no": no,
            "group": _clean(grp_el.get_text(" ")) if grp_el else "",
            "theme": _clean(title_el.get_text(" ")) if title_el else "",
            "dy_title": dy["title"],
            "dy_desc": dy["desc"],
            "sph_title": sph["title"],
            "sph_desc": sph["desc"],
            "keywords": "、".join(keywords),
            "keyword_list": keywords,
            "structure": rowlines.get("结构", ""),
            "format": rowlines.get("形式 / CTA", "") or rowlines.get("形式/CTA", ""),
            "cta": rowlines.get("形式 / CTA", "") or rowlines.get("形式/CTA", ""),
            "source": "html",
        })

    # ---- HTML 中的关键词表格
    keywords = []
    for table in soup.find_all("table"):
        rows = []
        for tr in table.select("tr"):
            cells = [_clean(td.get_text(" ")) for td in tr.select("th,td")]
            if cells:
                rows.append(cells)
        if not rows:
            continue
        header = rows[0]
        joined = " ".join(header)
        for row in rows[1:]:
            if _is_sep_row(row):
                continue
            if len(row) < 2:
                continue
            first = row[0].replace("**", "").strip()
            words = [w for w in re.split(r"[、，,]", row[1]) if w.strip()] if len(row) > 1 else []
            if len(words) > 1 or (len(row) > 2 and row[1]):
                keywords.append({
                    "cluster": first,
                    "words": words,
                    "intent": row[2] if len(row) > 2 else "",
                    "heat": row[3] if len(row) > 3 else "",
                    "platform": "",
                })

    # ---- 落地要点（关键词埋放等运营规则）
    rules = []
    for li in soup.select("li"):
        t = _clean(li.get_text(" "))
        if any(k in t for k in ("关键词埋放", "标签", "节奏", "承接", "指标", "避坑", "标题前")):
            rules.append(t)

    return {"topics": topics, "keywords": keywords, "meta": meta, "rules": rules}


# ============================================================ 统一入口
def parse_file(path):
    ext = os.path.splitext(path)[1].lower()
    with io.open(path, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()
    if ext in (".md", ".markdown", ".txt"):
        res = parse_markdown(text)
        res["rules"] = []
    elif ext in (".html", ".htm"):
        res = parse_html(text)
    else:
        # 自动嗅探
        if "<table" in text or "div class=\"topic\"" in text or "div class='topic'" in text:
            res = parse_html(text)
        else:
            res = parse_markdown(text)
            res["rules"] = []
    res["source_name"] = os.path.basename(path)
    return res


def merge_topics(html_res, md_res):
    """HTML 为主（信息全），MD 用于补充缺失字段。"""
    md_map = {t["no"]: t for t in md_res.get("topics", [])}
    merged = []
    for t in html_res.get("topics", []):
        m = md_map.get(t["no"])
        if m:
            t = dict(t)
            t["dy_title"] = t.get("dy_title") or m.get("dy_title", "")
            t["sph_title"] = t.get("sph_title") or m.get("sph_title", "")
            t["keywords"] = t.get("keywords") or m.get("keywords", "")
            t["cta"] = t.get("cta") or m.get("cta", "")
            t["group"] = t.get("group") or m.get("group", "")
            t["theme"] = t.get("theme") or m.get("theme", "")
        merged.append(t)

    have = {t["no"] for t in merged}
    for no in sorted(md_map):
        if no not in have:
            merged.append(md_map[no])
    merged.sort(key=lambda x: x.get("no", 0))
    return merged


def build_library(paths):
    """多文件构建选题库。"""
    html_res, md_res = None, None
    for p in paths:
        try:
            res = parse_file(p)
        except Exception as e:
            continue
        if res.get("source_name", "").lower().endswith((".html", ".htm")) or res.get("topics") and res["topics"] and res["topics"][0].get("source") == "html":
            html_res = res
        else:
            md_res = res

    topics = []
    if html_res:
        topics = merge_topics(html_res, md_res or {"topics": []})
    elif md_res:
        topics = md_res["topics"]

    keywords = []
    seen = set()
    for res in (html_res, md_res):
        if not res:
            continue
        for kw in res.get("keywords", []):
            key = (kw.get("cluster"), "|".join(kw.get("words", [])))
            if key in seen:
                continue
            seen.add(key)
            keywords.append(kw)

    meta = (html_res or md_res or {}).get("meta", {})
    rules = []
    for res in (html_res, md_res):
        rules.extend(res.get("rules", []))
    rules = list(dict.fromkeys(rules))

    return {
        "topics": topics,
        "keywords": keywords,
        "meta": meta,
        "rules": rules,
        "source": "、".join(os.path.basename(p) for p in paths),
        "updated_at": "",
    }
