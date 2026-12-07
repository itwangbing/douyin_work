# -*- coding: utf-8 -*-
"""AI 引擎：拆解分析 → 风格对齐 → 文案生成。

设计原则：
- 拆解输出结构化 JSON（风格/方向/结构/钩子/标签/可复用模板），前端逐字段可改
- 生成时把「拆解结果 + 抽取的选题 + 关键词 + 公司资料」四者一起喂给豆包，
  保证产出与对标视频同类型同方向，同时内容真实落地
- 所有 AI 返回都带 raw 原文，前端可整段替换
"""
import json
import re
import time

from . import doubao, materials, store

# ============================================================ 拆解分析
ANALYZE_SYSTEM = """你是资深短视频内容策略师，专精抖音爆款拆解与「可复用爆款模型」提炼。

【核心目标】
用户拆解这条视频，不是为了复述它讲了什么，而是要把它的爆款套路提炼成一个
「通用爆款模型」：以后用户拿到新的产品或新的选题方向，能照着这个模型仿写出
结构、风格、节奏相近的爆款文案。因此你的分析必须「可迁移、可套用、带占位符」，
而不是停留在"这条视频内容不错"这类空话。

【输出要求】
1. 只输出 JSON，不要输出任何解释文字、不要用 markdown 代码块。
2. 每个字段都要写具体、可执行的结论。例如不要写"开头吸引人"，要写"前3秒用
   '十几分钟 vs 好几天'的数字反差直接给结论，画面是成品特写"。
3. 严格区分「该视频特有的内容/案例」与「可迁移的方法论」，把后者写进
   transferable 和 viral_model —— 这才是用户真正要的东西。
4. 标签/话题要给具体值，不要写"相关标签"。
5. transferable 里的模板要用【占位符】（如【产品】【痛点】【数字】【结果】），
   方便用户替换成自己的内容直接套用。

JSON 结构（严格遵守字段名，值必须是针对该视频的具体分析结果，不要照抄这里的说明文字）：
{
  "content_summary": "这条视频1-2句话讲了什么（具体，不要写提示语）",
  "viral_model": "用一段话概括可复用的爆款公式：钩子类型+内容结构+人设口吻+转化方式，让用户看这一段就能照着仿写",
  "subject_direction": {
    "domain": "这条视频所属的赛道与主题方向（具体结论）",
    "target_audience": "目标人群的具体画像",
    "pain_point": "打中的具体痛点",
    "value_point": "给出的具体价值或结论"
  },
  "style": {
    "persona": "人设与口吻的具体判断（如：过来人直给/专业顾问吐槽）",
    "tone": "语言风格的具体特征",
    "pacing": "节奏特征（快剪/慢讲/口播密度）",
    "visual": "画面风格与拍摄手法的具体描述",
    "text_style": "字幕/花字风格",
    "distinctive": "最有辨识度的1-2个记忆点"
  },
  "structure": {
    "hook_type": "钩子类型的具体判断（如：数字反差/痛点提问/反常识）",
    "hook_3s": "前3秒具体怎么开口、画面是什么",
    "beats": [
      {"time": "0-3秒", "content": "这一段具体讲什么", "purpose": "作用（留人/给价值/推进/促单）"}
    ],
    "cta": "结尾具体的转化动作",
    "duration": "建议的时长区间及理由"
  },
  "tags": ["该视频的具体话题标签1", "具体话题标签2"],
  "seo": {
    "core_keyword": "主关键词",
    "long_tail": ["具体长尾词1", "具体长尾词2"],
    "title_pattern": "从这条视频总结出的标题公式（如：数字反差+疑问+损失）",
    "keyword_placement": "关键词埋词位置建议"
  },
  "transferable": {
    "structure_template": "可直接套用的分镜/脚本结构模板，用【产品】【痛点】【数字】【结果】等占位符标注可替换处",
    "hook_templates": ["可套用的开头句式1（带占位符）", "开头句式2"],
    "cta_templates": ["可套用的结尾转化句式（带占位符）"],
    "do_not_copy": ["这条视频里不要照抄的表达/画面/案例细节"]
  },
  "risks": ["仿写这个方向时需要注意的点1", "点2"]
}"""


def analyze_video(video_info, manual_text="", extra_note=""):
    """拆解一条抖音视频，返回结构化分析。"""
    desc = video_info.get("desc", "") if video_info else ""
    title = video_info.get("title", "") if video_info else ""
    tags = video_info.get("tags", []) if video_info else []
    duration = video_info.get("duration", 0) if video_info else 0
    author = video_info.get("author", "") if video_info else ""
    url = video_info.get("url", "") if video_info else ""

    payload = [
        "【待拆解视频信息】",
        "链接：%s" % (url or "（用户未提供链接，仅提供文本）"),
        "账号：%s" % (author or "未知"),
        "时长：%s" % (("%s秒" % duration) if duration else "未知"),
        "话题标签：%s" % ("、".join(tags) if tags else "无"),
        "标题：%s" % (title or "无"),
        "视频文案/描述：\n%s" % (desc or "（无）"),
    ]
    if manual_text.strip():
        payload.append("用户提供的口播稿/字幕/画面描述（以此为最高优先级依据）：\n%s" % manual_text.strip())
    if extra_note.strip():
        payload.append("用户补充说明：%s" % extra_note.strip())

    payload.append("""
请按系统提示的 JSON 结构输出该视频的完整拆解分析。
注意：若用户提供了口播稿/字幕，务必以它为事实依据来推断结构与节奏，不要臆造画面细节。""")

    obj, raw = doubao.chat_json(
        [{"role": "system", "content": ANALYZE_SYSTEM},
         {"role": "user", "content": "\n".join(payload)}],
        temperature=0.3, fallback=True,
    )
    if obj is None:
        obj = {}
    obj["_raw"] = raw
    obj["_source_video"] = {
        "url": url, "desc": desc, "title": title, "tags": tags,
        "duration": duration, "author": author,
        "manual_text": manual_text,
    }
    return obj


# ============================================================ 选题抽取
def extract_topics(library, count=1, used_nos=None, start_no=None):
    """按文件中的原始顺序抽取选题（可选起始序号）。"""
    topics = library.get("topics", [])
    used = set(used_nos or [])
    if start_no:
        for i, t in enumerate(topics):
            if t.get("no") == int(start_no):
                return topics[i:i + count]
    out = []
    for t in topics:
        if len(out) >= count:
            break
        if t.get("no") not in used:
            out.append(t)
    return out


def topic_brief(topic):
    """把选题压成提示词里的紧凑描述。"""
    lines = [
        "序号：%s" % topic.get("no", ""),
        "组别：%s" % (topic.get("group", "") or "未分组"),
        "主题：%s" % (topic.get("theme", "") or ""),
        "抖音标题：%s" % (topic.get("dy_title", "") or ""),
    ]
    if topic.get("dy_desc"):
        lines.append("抖音打法（原始策划说明）：%s" % topic["dy_desc"])
    lines.append("视频号标题：%s" % (topic.get("sph_title", "") or ""))
    if topic.get("sph_desc"):
        lines.append("视频号打法：%s" % topic["sph_desc"])
    if topic.get("structure"):
        lines.append("原定结构：%s" % topic["structure"])
    if topic.get("format"):
        lines.append("原定形式/CTA：%s" % topic["format"])
    if topic.get("keywords"):
        lines.append("核心关键词：%s" % topic["keywords"])
    return "\n".join(lines)


# ============================================================ 文案生成
GEN_SYSTEM = """你是跨境电商视觉服务赛道的短视频文案操盘手，根据【公司参考资料】为该公司写抖音/视频号内容。

核心要求（按优先级）：
1. 只输出一个 JSON 对象，顶层为 {"versions": [...]}，不要解释文字、markdown 代码块或分段标题。
2. 事实只能来自【公司参考资料】。资料里没有的价格、案例、客户、数字一律写「（待补充）」或「（需向老板核实）」，不得编造。涉及政策、标准号、日期的句子句末标注「需复核官方口径」。
3. 风格与结构沿用【对标视频拆解】（钩子、节奏、镜头感），但拆解内容本身不得原样输出。抖音与视频号分别成稿，标题、开场、结尾不同。
4. 钩子要有好奇心或真实焦虑，并让观众知道看完能解决什么问题。语言口语化、句子通顺，不营销、不堆感叹号、不喊口号。
5. 禁用词：包过、保证、100%、内部渠道、赋能、限时、优惠、最、第一、根治、永不、特效。
6. 公司或产品只在结尾附近提及一次，且要承接视频里讲的具体问题（如"这个问题我们是这样处理的"），不得单独起一段硬性介绍公司、罗列产品或喊"欢迎咨询"。产品内容必须和标题、视频主题直接相关，不能与前文话题脱节。

输出结构（严格遵守，这是唯一允许的顶层结构）：
{"versions": [ {"title": "...", "content": "完整口播文案（含开场/正文/结尾CTA，可分段）", "tags": ["#标签1", "#标签2"], "platform": "douyin或shipinhao"} ]}

重要：【对标视频拆解】只用来学习风格与结构，绝不能原样输出。你的回答里不得出现 content_summary、risks、seo、structure、hook_3s、transferable、viral_model 等拆解字段，也不得出现任何分段标题（如"一、""=========="）。"""


# ---------------------------------------------------------------- 文案类型写作指南
# 参考抖音/短视频主流脚本结构整理，供 build_generate_prompt 按用户所选类型注入提示词。
COPY_TYPE_GUIDES = {
    "auto": ("智能匹配（沿用对标视频结构）", "不额外指定类型，完全沿用【对标视频拆解】里的结构与节奏。"),
    "oral": ("口播干货型", "结构：钩子→观点→例证→金句→单一CTA。靠信息密度撑节奏，每3-5秒一个信息点；短句、口语、多用「你」；禁止长句和书面腔；只留一个行动指令，不同时喊点赞收藏关注。"),
    "story": ("故事感悟型", "结构：反转式钩子→简短小故事→提炼道理→联系观众生活→引导评论。用第一人称增强代入感；故事要短、快、有落点（主体控制在15-30秒）；有张有弛，留回味；结尾引导评论而非硬广。"),
    "tutorial": ("教程步骤型", "结构：钩子（很多人不会的技巧）→准备材料→步骤1/2/3→效果展示→注意事项。强调强收藏属性，条理清晰、编号分步；每一步只讲一个动作；结尾提醒易错点。"),
    "review": ("测评对比型", "结构：钩子（两款常选错）→A款优缺点→B款优缺点→给出客观选择标准→适合人群。客观中立但要有观点，给出具体数据；只讲客观差异，禁止恶意诋毁竞品，避免违规投诉。"),
    "avoid_pit": ("避坑揭秘型", "结构：钩子（很多人踩坑）→列出3个常见错误→每个坑的危害→正确做法→总结口诀。高完播、高信任；每个坑用「错误做法+后果」对照；结尾给一句可记忆的口诀。"),
    "list": ("清单干货型", "结构：钩子（记住这几条少走弯路）→逐条1/2/3/4讲解，每条配简单解释→一句话汇总→引导收藏。条理清晰、利于收藏与长尾流量；条目数量与字数预算匹配，不宜过多。"),
    "emotional": ("情感共鸣型", "结构：情感共鸣开场→具体场景/痛点→情绪递进→价值升华→CTA。接地气、多用「你是不是也」；先共情再给方案；情绪真实不煽情。"),
    "plot": ("剧情演绎型", "结构：人设→动机→冲突→转折→反转→落点。台词符合人设、冲突推动剧情；靠事件密度撑节奏；需标注角色、场景、分镜；结尾反转要有记忆点。"),
    "selling": ("带货转化型", "结构：痛点钩子→痛点放大→给出方案→讲清好在哪里→打消顾虑→CTA。制造紧迫感但合规；禁止绝对化用语（最/第一/100%/根治/永不）；卖点用具体数据支撑。"),
}

def all_copy_types():
    """全部文案类型（不含智能匹配）：内置 + 用户新增。返回 [{"key", "label", "guide", "builtin"}]。"""
    out = []
    for key, (label, guide) in COPY_TYPE_GUIDES.items():
        if key == "auto":
            continue
        out.append({"key": key, "label": label, "guide": guide, "builtin": True})
    for t in store.get_custom_copy_types():
        if isinstance(t, dict) and t.get("key"):
            out.append({"key": t["key"], "label": t.get("label", t["key"]),
                        "guide": t.get("guide", ""), "builtin": False})
    return out


def copy_type_label(copy_type):
    for t in all_copy_types():
        if t["key"] == copy_type:
            return t["label"]
    return copy_type


def copy_type_guide(copy_type):
    """生成时使用的写作要求：被选中的提示词优先，没有则回退到类型的默认指南。"""
    entry = store.get_copy_prompt_store().get(copy_type) or {}
    sel = entry.get("selected") or ""
    for it in entry.get("items") or []:
        if isinstance(it, dict) and it.get("id") == sel and (it.get("text") or "").strip():
            return it["text"].strip()
    for t in all_copy_types():
        if t["key"] == copy_type:
            return t["guide"]
    return ""


def copy_prompt_items():
    """前端展示：每个文案类型下的全部提示词条目与当前选中项。"""
    prompt_store = store.get_copy_prompt_store()
    out = []
    for t in all_copy_types():
        entry = prompt_store.get(t["key"]) or {}
        items = [it for it in (entry.get("items") or []) if isinstance(it, dict) and it.get("id")]
        out.append({
            "key": t["key"],
            "label": t["label"],
            "builtin": t["builtin"],
            "default": t["guide"],
            "selected": entry.get("selected") or "",
            "items": items,
        })
    return out


# 按口播语速估算每分钟字数（抖音常见口播语速约 280-320 字/分钟，取 300，2 分钟约 600 字）
_WORDS_PER_MINUTE = 300


def _duration_guide(duration_min):
    """根据分钟数生成字数预算要求。"""
    try:
        minutes = float(duration_min)
    except (TypeError, ValueError):
        return ""
    if minutes <= 0:
        return ""
    words = int(round(minutes * _WORDS_PER_MINUTE))
    low = int(words * 0.9)
    high = int(words * 1.1)
    return ("视频时长约 %g 分钟：口播正文（不含画面标注/标点）目标字数约 %d 字，"
            "字数下限 %d 字、上限 %d 字（按每分钟约 %d 字估算）。"
            "文案必须写满时长，不得低于下限，不得只写一个简短版本；"
            "内容不够时补充具体证据、案例细节和过程说明，不要凑废话。"
            "写完请自查字数，低于下限必须重写扩充。"
            % (minutes, words, low, high, _WORDS_PER_MINUTE))


def build_generate_prompt(topic, analysis, library, material_ids=None, opening="", ending="", platform="both", count=1,
                          duration_min=None, copy_type="auto"):
    """拼出文案生成提示词。核心是选题与方向，公司资料作参考，拆解结果定框架。

    count>1 时要求豆包一次产出多篇，输出 versions 数组；count==1 保持原单篇结构。
    """
    company_ctx = materials.selected_context(material_ids)
    kw_text = _keyword_context(library, topic)
    rules = "\n".join("- " + r for r in library.get("rules", [])[:12])

    payload = []
    if analysis:
        payload += [
            "========== 一、对标视频结构约束（有拆解时生效，按其结构和节奏写）==========",
            json.dumps(_strip_private(analysis), ensure_ascii=False, indent=2),
            "",
        ]
    payload += [
        "========== 二、本次选题（来自用户上传的选题清单）==========",
        topic_brief(topic),
        "",
        "========== 三、关键词库（供埋词参考）==========",
        kw_text,
        "",
        "========== 四、公司参考资料（唯一可信数据来源）==========",
        company_ctx if company_ctx.strip() else "（未提供公司参考资料。凡涉及具体价格/数字/客户案例的地方，一律写「（待补充：具体信息）」占位，不得编造。）",
        "",
        "========== 五、落地规则 ==========",
        rules if rules.strip() else "- 标题前15字放核心词；每条锁定1主词+2长尾词；字幕必须完整",
        "",
        "========== 六、生成要求 ==========",
        "平台范围：%s" % {"both": "抖音 + 视频号 两版都要", "douyin": "只要抖音版", "shipinhao": "只要视频号版"}[platform],
    ]
    # 文案类型：注入所选类型的结构公式与注意事项
    payload.append("文案类型：%s（%s）。写作要求：%s" % (copy_type_label(copy_type), copy_type, copy_type_guide(copy_type)))
    if copy_type != "auto":
        payload.append("合规红线：禁止绝对化用语（最/第一/100%/根治/永不/特效）；钩子8-22字且与正文强相关，不做标题党。")
    # 时长→字数
    dur = _duration_guide(duration_min)
    if dur:
        payload.append(dur)
    opening = (opening or "").strip()
    ending = (ending or "").strip()
    if opening:
        payload.append("固定开头（用户指定，需伪原创）：%s" % opening)
    if ending:
        payload.append("固定结尾（用户指定，需伪原创）：%s" % ending)
    if opening or ending:
        payload.append(
            "固定开头/结尾伪原创规则：不得原样照抄，要改写句式和措辞，保留原意；"
            "人名、品牌名、产品名、专业名称、数字和专有术语保持不变；"
            "开头写在文案第一段，结尾写在最后一段；未填写的一端不做处理。"
        )

    count = max(1, min(10, int(count or 1)))
    if count > 1:
        payload.append("""
现在生成文案。务必做到：
- 风格与方向严格对齐第一节的拆解结果（钩子逻辑、结构、节奏、镜头感一致）
- 内容方向与第二节的选题一致，不要跑题成泛泛而谈
- 第四节没有的公司信息一律不编造
- 一次输出 %d 篇不同的文案：它们选题相同但标题、开场钩子、切入角度、案例或表达方式各不相同，绝不能只是改几个字
- 每篇都要有完整的标题、文案内容、话题标签（最多5个）
- 顶层结构固定为：{"versions": [ {"title": "...", "content": "完整口播文案（含开场/正文/结尾CTA，可分段）", "tags": ["#标签1","#标签2"], "platform": "douyin或shipinhao"}, ... ]}
- versions 数组必须恰好 %d 个元素；platform 字段按平台范围填写：both 时前一半 douyin、后一半 shipinhao 交替；仅抖音全填 douyin；仅视频号全填 shipinhao
- 只输出 JSON""" % (count, count))
    else:
        payload.append("""
现在生成文案。务必做到：
- 风格与方向严格对齐第一节的拆解结果（钩子逻辑、结构、节奏、镜头感一致）
- 内容方向与第二节的选题一致，不要跑题成泛泛而谈
- 第四节没有的公司信息一律不编造
- 只输出 JSON""")

    # 系统规则与用户内容合并成一段提示词，交给豆包网页执行
    return GEN_SYSTEM + "\n\n" + "\n".join(payload)


def parse_generate_result(raw_text, topic, company_ctx_len=0):
    """把豆包网页返回的文本解析成文案结构，并附带元信息。

    兼容两种结构：
    - 新版多篇：{"versions":[{title,content,tags,platform},...]}
    - 旧版单篇：{"douyin":{...},"shipinhao":{...}}
    统一补出 versions 数组，便于前端按标签页渲染。
    """
    obj = doubao.parse_json_loose(raw_text) or doubao.parse_json(raw_text) or {}
    # 兜底：上面两种解析都失败时，复用 CDP 端的裸引号修复能力，直接取解析后的 dict 对象。
    # 豆包常在字符串值里写未转义的裸引号（如 先看"300、8000"三个版本），标准 json.loads 会失败。
    # 注意：必须用 _loads_doubao_json 返回的【dict】，不能用 _extract_json_object 返回的
    # 【改写后文本】——后者会把内容引号全替换成左引号并可能截断，再次解析必然失败。
    if not isinstance(obj, dict) or not obj:
        try:
            from . import browser_cdp
            # 关键：raw_text 常混入豆包 UI 尾巴（"免费/今天 12:57/推荐问题"等），
            # 必须先截取首尾大括号拿到纯 JSON 主体，再交给 _loads_doubao_json 解析，
            # 否则整段带尾巴文本 json.loads 必然失败（实测 4395 字回答因此返回 0 篇）。
            _body = browser_cdp._extract_json_object(raw_text or "") or (raw_text or "")
            _fixed, _obj = browser_cdp._loads_doubao_json(_body)
            if isinstance(_obj, dict):
                obj = _obj
            else:
                # 再兜一次：直接用原文（应对 _extract_json_object 因括号配平失败的情况）
                _fixed2, _obj2 = browser_cdp._loads_doubao_json(raw_text or "")
                if isinstance(_obj2, dict):
                    obj = _obj2
        except Exception:
            obj = {}
    if not isinstance(obj, dict):
        obj = {}
    obj["_raw"] = raw_text
    obj["_meta"] = {
        "topic_no": topic.get("no"),
        "topic_theme": topic.get("theme"),
        "company_context_len": company_ctx_len,
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
    }
    # 规范化 versions：前端统一按此渲染
    versions = obj.get("versions")
    if not isinstance(versions, list) or not versions:
        # 旧版单篇结构 → 拆成 versions（title 用 douyin/shipinhao 各自的 title）
        versions = []
        for plat, label in (("douyin", "抖音版"), ("shipinhao", "视频号版")):
            blk = obj.get(plat)
            if not isinstance(blk, dict):
                continue
            tags = blk.get("tags") or []
            if isinstance(tags, str):
                tags = [x.strip() for x in tags.split("\n") if x.strip()]
            content = blk.get("script") or blk.get("subtitle") or ""
            hook = blk.get("hook_3s") or ""
            cta = blk.get("cta") or ""
            parts = [x for x in (hook, content, cta) if x]
            versions.append({
                "title": blk.get("title") or ("%s文案" % label),
                "content": "\n\n".join(parts),
                "tags": tags[:5],
                "platform": plat,
            })
    # 逐条清洗：tags 最多5个、字段转字符串
    clean = []
    for i, v in enumerate(versions):
        if not isinstance(v, dict):
            continue
        tags = v.get("tags") or []
        if isinstance(tags, str):
            tags = [x.strip() for x in tags.replace(",", "\n").split("\n") if x.strip()]
        clean.append({
            "title": str(v.get("title") or ("文案 %d" % (i + 1))),
            "content": str(v.get("content") or ""),
            "tags": [str(t) for t in tags][:5],
            "platform": str(v.get("platform") or "douyin"),
        })
    obj["versions"] = clean
    return obj


LINK_ANALYZE_TASK = """请联网打开下面这条抖音视频链接，读取视频的标题、文案、话题标签、口播内容和画面信息，然后按要求拆解。

视频链接：%s
%s
拆解要求（只输出一个 JSON 对象，不要任何解释文字，不要 markdown 代码块）：
- 内容类型、方向：判断这条视频属于什么内容类型和赛道方向。
- 结构：拆出钩子、分段节奏、结尾转化动作。
- 文案标题与构成：说明标题公式和文案由哪几部分组成。
- 爆款原因：分析它为什么能火（留人、互动、转化各自的抓点）。
- 如果无法读取视频内容，请如实在 content_summary 里写明原因，不要编造画面和台词。

JSON 结构：
%s"""


def build_link_analysis_prompt(url, manual_text="", extra_note=""):
    manual = ""
    if manual_text.strip():
        manual = "用户提供的口播稿/字幕（以此为最高优先级依据）：\n%s\n" % manual_text.strip()
    if extra_note.strip():
        manual += "用户补充说明：%s\n" % extra_note.strip()
    return LINK_ANALYZE_TASK % (url or "（未提供链接，仅使用用户提供的文字）", manual, ANALYZE_SYSTEM)


def parse_analysis_result(raw_text, url=""):
    """把豆包网页返回的文本解析成拆解结构。解析失败时保留原文到 content_summary，并标记 _parse_ok=False。"""
    obj = doubao.parse_json_loose(raw_text) or doubao.parse_json(raw_text)
    parse_ok = isinstance(obj, dict) and bool(obj)
    if not parse_ok:
        obj = {"content_summary": (raw_text or "").strip()}
    obj["_parse_ok"] = parse_ok
    obj["_raw"] = raw_text
    obj["_source_video"] = {"url": url, "manual_text": ""}
    return obj


def _strip_private(analysis):
    """去掉拆解结果里的内部字段，只把可读部分喂给模型。"""
    if not isinstance(analysis, dict):
        return analysis
    return {k: v for k, v in analysis.items() if not k.startswith("_")}


def _keyword_context(library, topic):
    kws = library.get("keywords", [])
    topic_kw = [k.strip() for k in re.split(r"[、，,]", topic.get("keywords", "")) if k.strip()]
    lines = []
    if topic_kw:
        lines.append("本条选题指定关键词：" + "、".join(topic_kw))
    focus = [k for k in kws if k.get("focus")]
    if focus:
        lines.append("\n【核心关键词及使用建议】")
        for k in focus[:8]:
            lines.append("- %s | 搜索意愿：%s | 建议：%s" % (
                k["words"][0] if k.get("words") else "", k.get("intent", ""), k.get("advice", "")))
    clusters = [k for k in kws if not k.get("focus") and k.get("words")]
    if clusters:
        lines.append("\n【扩展词簇（备选长尾词来源）】")
        for k in clusters[:10]:
            lines.append("- %s：%s" % (k.get("cluster", ""), "、".join(k.get("words", [])[:12])))
    return "\n".join(lines) if lines else "（无）"


# ============================================================ 热点与选题创作
# 热点分类：两类热点（current 当前热点 / cross_border 跨境热点）× 四个时效
PERIOD_KEYS = ("half_year", "three_months", "month", "now")
PERIOD_LABELS = {
    "half_year": "近半年", "three_months": "近3个月", "month": "本月", "now": "当下",
}
HOTSPOT_KIND_LABELS = {"current": "抖音当前热点", "cross_border": "跨境电商相关热点"}

HOTSPOT_SYSTEM = """你是短视频热点研究专家，熟悉抖音平台与跨境电商赛道。
任务：联网检索并总结抖音平台的热点话题，按「两类热点 × 四个时间维度」整理。

两类热点：
- current：抖音全平台通用热点（泛娱乐、社会、生活方式、节日节点等）。
- cross_border：跨境电商相关热点（亚马逊/TikTok Shop/独立站/外贸政策/AI电商工具/跨境物流等）。

四个时间维度（务必区分时效，不要混在一起）：
- half_year：近半年内持续发酵的热点。
- three_months：近3个月内的热点。
- month：本月（自然月）内的热点。
- now：当下正在爆发、这几天最火的热点。

要求：
1. 必须联网检索真实信息，优先近期真实事件/话题，标注大致时间；不要编造。
2. 每个「类别×时效」组合给 5-8 条热点，两类合计 40-64 条。
3. 每条热点字段：title（热点话题名，12字内）、summary（一句话说明，40字内）、reason（为什么火/可借鉴点，40字内）、heat（热度：高/中/低）。
4. 只输出一个 JSON 对象，不要解释文字，不要用 markdown 代码块。
5. 时效判断有疑问时，以话题最近一次明显爆发的时间为准。

JSON 结构（严格遵守字段名）：
{
  "current": {
    "half_year": [{"title":"", "summary":"", "reason":"", "heat":""}, ...],
    "three_months": [...],
    "month": [...],
    "now": [...]
  },
  "cross_border": {
    "half_year": [...], "three_months": [...], "month": [...], "now": [...]
  }
}"""


def build_hotspot_prompt(note=""):
    """构造「抓取抖音热点」的豆包提示词。"""
    parts = [HOTSPOT_SYSTEM]
    if note and note.strip():
        parts.append("\n【补充关注方向】\n" + note.strip())
    parts.append("\n请立即联网检索并输出上述 JSON。")
    return "\n".join(parts)


INDUSTRY_HOTSPOT_SYSTEM = """你是短视频热点研究专家。
任务：只针对下面指定的【行业】，联网检索抖音平台上与该行业相关的热点话题，按四个时间维度整理。

【行业】%s
【热点要求】%s

四个时间维度：
- half_year：近半年内持续发酵的热点。
- three_months：近3个月内的热点。
- month：本月（自然月）内的热点。
- now：当下正在爆发、这几天最火的热点。

要求：
1. 必须联网检索真实信息，不要编造；优先与【行业】直接相关的话题。
2. 每个时效给 5-8 条热点，共 20-32 条。
3. 每条热点字段：title（热点话题名，12字内）、summary（一句话说明，40字内）、reason（为什么火/可借鉴点，40字内）、heat（热度：高/中/低）。
4. 只输出一个 JSON 对象，不要解释文字，不要用 markdown 代码块。

JSON 结构（严格遵守字段名）：
{
  "half_year": [{"title":"", "summary":"", "reason":"", "heat":""}, ...],
  "three_months": [...],
  "month": [...],
  "now": [...]
}"""


def build_industry_hotspot_prompt(industry, requirement=""):
    """构造「指定行业热点」的豆包提示词。"""
    return INDUSTRY_HOTSPOT_SYSTEM % (
        (industry or "").strip() or "（未指定）",
        (requirement or "").strip() or "（无额外要求，按行业热度选取）",
    ) + "\n请立即联网检索并输出上述 JSON。"


def parse_periods_block(obj):
    """把一个「四时效」对象规整成标准结构，缺失补空数组。"""
    out = {}
    for period in PERIOD_KEYS:
        items = obj.get(period, []) if isinstance(obj, dict) else []
        cleaned = []
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                cleaned.append({
                    "title": str(it.get("title", "")).strip(),
                    "summary": str(it.get("summary", "")).strip(),
                    "reason": str(it.get("reason", "")).strip(),
                    "heat": str(it.get("heat", "")).strip(),
                })
        out[period] = cleaned
    return out


def parse_industry_hotspot_result(raw_text):
    """解析行业热点 JSON，返回四时效结构。"""
    obj = doubao.parse_json_loose(raw_text) or doubao.parse_json(raw_text) or {}
    return parse_periods_block(obj)


def parse_hotspot_result(raw_text):
    """解析豆包返回的热点 JSON，规整成两类×四时效结构，缺失补空数组。"""
    obj = doubao.parse_json_loose(raw_text) or doubao.parse_json(raw_text) or {}
    result = {"_raw": raw_text}
    for kind in ("current", "cross_border"):
        result[kind] = {}
        block = obj.get(kind) if isinstance(obj, dict) else None
        for period in PERIOD_KEYS:
            items = block.get(period, []) if isinstance(block, dict) else []
            cleaned = []
            if isinstance(items, list):
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    cleaned.append({
                        "title": str(it.get("title", "")).strip(),
                        "summary": str(it.get("summary", "")).strip(),
                        "reason": str(it.get("reason", "")).strip(),
                        "heat": str(it.get("heat", "")).strip(),
                    })
            result[kind][period] = cleaned
    result["_ok"] = bool(result["current"].get("now") or result["cross_border"].get("now"))
    return result


TOPIC_IDEA_SYSTEM = """你是资深短视频选题策划师，擅长把热点转化为可落地的爆款选题。
任务：基于「已选热点 + 相关行业 + 参考资料」，生成一批可直接使用的双平台选题与方向。

【已选热点】
%s

【相关行业 / 赛道】
%s

【参考资料（公司资料、产品、案例、要求等）】
%s

要求：
1. 选题必须紧扣上面的热点与行业，可借鉴热点的结构和切入角度，但不要照抄。
2. 结合参考资料里的真实信息（产品、案例、数据），避免编造不存在的信息。
3. 生成 8-12 条选题，覆盖不同角度（痛点/教程/测评/清单/故事/观点等）。
4. 字段与选题表格一致，逐条给出：
   - group：所属组别/方向分类（如"痛点解决""实操教程""趋势观点"）
   - theme：主题（选题一句话概括）
   - dy_title：抖音标题（有钩子、口语化、20字内）
   - sph_title：视频号标题（稍正式、信息密度高）
   - keywords：核心关键词（3-5个，用中文顿号分隔）
   - structure：内容结构要点（开头钩子→主体→结尾，简写）
   - format：形式/CTA（如"口播+录屏；结尾引导私信"）
   - customer：对应客户群体（这条选题主要打动谁，如"亚马逊新手卖家""工厂老板"）
   - pain_points：该群体最在意的痛点（2-3条，用中文分号分隔）
   - content_focus：该群体最想看到的内容（一句话说明视频要给他什么）
5. 语言要求：不能太过营销性，避免夸大与绝对化承诺；标题和文案要能引起好奇心、焦虑感，或解决客户问题；语句通顺，观众一看就懂在说什么。
6. 只输出一个 JSON 对象，不要解释文字，不要用 markdown 代码块。

JSON 结构（严格遵守字段名）：
{
  "topics": [
    {"group":"", "theme":"", "dy_title":"", "sph_title":"", "keywords":"", "structure":"", "format":"", "customer":"", "pain_points":"", "content_focus":""}
  ]
}"""


def build_topic_ideas_prompt(hotspots, industry, reference, library=None, material_ids=None):
    """构造「热点+行业+资料 → 选题方向」的豆包提示词。

    hotspots: 选中的热点列表（dict 或 list），industry: 行业文字，reference: 参考资料文字。
    """
    if isinstance(hotspots, dict):
        hs_lines = []
        for k, v in hotspots.items():
            if isinstance(v, dict):
                v = "；".join(str(x) for x in v.values() if x)
            hs_lines.append("- %s：%s" % (k, v))
        hs_text = "\n".join(hs_lines) if hs_lines else "（未指定，请综合当下热点）"
    elif isinstance(hotspots, list):
        hs_text = "\n".join("- %s" % (h.get("title", "") + ("：" + h.get("summary", "") if h.get("summary") else "")
                                      if isinstance(h, dict) else str(h)) for h in hotspots)
    else:
        hs_text = str(hotspots) if hotspots else "（未指定，请综合当下热点）"
    # 公司资料：勾选的资料文本 + 用户补充的参考资料，合并进提示词
    company_ctx = materials.selected_context(material_ids) if material_ids else ""
    ref_parts = [p for p in [company_ctx, (reference or "").strip()] if p]
    ref_text = "\n\n".join(ref_parts) or "（无参考资料）"
    prompt = TOPIC_IDEA_SYSTEM % (
        hs_text or "（未指定）",
        (industry or "").strip() or "（未指定，请据此推断）",
        ref_text,
    )
    # 若选题库已有关键词，追加作为候选词参考
    if library:
        ctx = _keyword_context(library, {})
        if ctx and ctx != "（无）":
            prompt += "\n\n【现有关键词库（可选用）】\n" + ctx[:1500]
    return prompt


def parse_topic_ideas_result(raw_text):
    """解析豆包返回的选题 JSON，输出与选题表格字段一致的条目列表。"""
    obj = doubao.parse_json_loose(raw_text) or doubao.parse_json(raw_text) or {}
    items = obj.get("topics", []) if isinstance(obj, dict) else []
    topics = []
    if isinstance(items, list):
        for it in items:
            if not isinstance(it, dict):
                continue
            topics.append({
                "group": str(it.get("group", "")).strip(),
                "theme": str(it.get("theme", "")).strip(),
                "dy_title": str(it.get("dy_title", "")).strip(),
                "sph_title": str(it.get("sph_title", "")).strip(),
                "keywords": str(it.get("keywords", "")).strip(),
                "structure": str(it.get("structure", "")).strip(),
                "format": str(it.get("format", "")).strip(),
                "customer": str(it.get("customer", "")).strip(),
                "pain_points": str(it.get("pain_points", "")).strip(),
                "content_focus": str(it.get("content_focus", "")).strip(),
            })
    return {"topics": topics, "_raw": raw_text}


# ============================================================ 文案改写图文
REWRITE_IMAGE_NOTE_SYSTEM = """你是短视频文案与图文笔记改写专家。把给定的短视频口播文案改写成适合图文笔记平台（小红书/公众号图文/视频号图文）的版本。

铁律：
1. 只输出 JSON，不要解释文字，不要 markdown 代码块。
2. 保留原文案的核心信息、产品/公司主体与可信点，不得编造新数据。
3. 图文笔记要更适合"读"：短句、分段、适当 emoji、口语但有干货感。
4. 话题标签最多 5 个。

JSON 结构（严格遵守字段名）：
{
  "title": "吸睛的图文笔记标题（20字内，可带1个emoji）",
  "content": "图文笔记正文，分段排版，每段之间用空行分隔，适当使用emoji增强可读性",
  "tags": ["#标签1", "#标签2", "#标签3"]
}"""


def build_rewrite_image_note_prompt(title, content, tags=None, platform="douyin"):
    """拼出把单篇文案改写成图文笔记的提示词。"""
    tag_text = "、".join(tags or []) if isinstance(tags, list) else str(tags or "")
    plat_label = {"douyin": "抖音", "shipinhao": "视频号"}.get(platform, platform)
    payload = [
        "请把下面这条%s短视频文案改写成图文笔记版本。" % plat_label,
        "",
        "========== 原短视频文案 ==========",
        "标题：%s" % (title or ""),
        "话题标签：%s" % (tag_text or "（无）"),
        "",
        "正文内容：",
        content or "（无正文）",
        "",
        "========== 改写要求 ==========",
        "- 标题更吸睛、更适合图文笔记场景（20字内，可带1个emoji）",
        "- 正文重新分段排版，短句为主，适当 emoji，读起来轻松有干货",
        "- 保留原文案的产品/公司主体与可信信息，不编造数据",
        "- 话题标签最多5个",
        "- 只输出 JSON",
    ]
    return REWRITE_IMAGE_NOTE_SYSTEM + "\n\n" + "\n".join(payload)


def parse_rewrite_image_note_result(raw_text):
    """解析图文笔记改写结果。"""
    obj = doubao.parse_json_loose(raw_text) or doubao.parse_json(raw_text) or {}
    tags = obj.get("tags") or []
    if isinstance(tags, str):
        tags = [x.strip() for x in tags.replace(",", "\n").split("\n") if x.strip()]
    return {
        "title": str(obj.get("title") or ""),
        "content": str(obj.get("content") or ""),
        "tags": [str(t) for t in tags][:5],
        "_raw": raw_text,
    }
