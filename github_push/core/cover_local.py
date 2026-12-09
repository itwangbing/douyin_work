"""本地底图封面合成：把文字直接绘制到用户上传的底图上。

完全本地处理，不需要网络、图床或 AI 接口，中文不会出错字。
根据 COVER_STYLES 的 8 种风格套用不同的配色、遮罩和排版。
"""
import io
import os
import re

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# 系统自带中文字体（Windows 全版本都有），打包后依然可用
_FONT_DIR = "C:/Windows/Fonts"
FONT_BOLD = os.path.join(_FONT_DIR, "msyhbd.ttc")      # 微软雅黑粗体
FONT_REGULAR = os.path.join(_FONT_DIR, "msyh.ttc")     # 微软雅黑
FONT_HEI = os.path.join(_FONT_DIR, "simhei.ttf")       # 黑体
FONT_KAI = os.path.join(_FONT_DIR, "simkai.ttf")       # 楷体


def _font(path, size):
    for p in (path, FONT_BOLD, FONT_HEI, FONT_REGULAR):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return ImageFont.load_default()


# 风格 -> 配色方案
# mask:     底部渐变遮罩颜色（让文字压在图上仍清晰）
# text:     文字颜色
# stroke:   描边颜色
# accent:   装饰条 / 标签颜色
# label:    左上角标签文字
# font:     字体文件
STYLES = {
    "bold_text": {
        "mask": (0, 0, 0), "mask_alpha": 150,
        "text": (255, 255, 255), "stroke": (0, 0, 0), "accent": (230, 60, 50),
        "label": "抖音封面", "font": FONT_BOLD, "stroke_w": 4, "shadow": True,
    },
    "clean_minimal": {
        "mask": (255, 255, 255), "mask_alpha": 246,
        "text": (26, 26, 26), "stroke": (255, 255, 255), "accent": (90, 120, 200),
        "label": "", "font": FONT_REGULAR, "stroke_w": 0, "shadow": False,
    },
    "vlog_real": {
        "mask": (40, 26, 20), "mask_alpha": 130,
        "text": (255, 248, 235), "stroke": (60, 35, 25), "accent": (240, 160, 60),
        "label": "生活记录", "font": FONT_BOLD, "stroke_w": 3, "shadow": True,
    },
    "tech_neon": {
        "mask": (4, 8, 24), "mask_alpha": 175,
        "text": (120, 245, 255), "stroke": (10, 20, 60), "accent": (170, 90, 255),
        "label": "科技", "font": FONT_BOLD, "stroke_w": 3, "shadow": True,
    },
    "knowledge_card": {
        "mask": (252, 252, 254), "mask_alpha": 248,
        "text": (30, 40, 55), "stroke": (255, 255, 255), "accent": (230, 70, 55),
        "label": "干货", "font": FONT_BOLD, "stroke_w": 0, "shadow": False,
    },
    "emotion_warm": {
        "mask": (60, 35, 45), "mask_alpha": 120,
        "text": (255, 244, 235), "stroke": (90, 55, 60), "accent": (240, 165, 150),
        "label": "", "font": FONT_KAI, "stroke_w": 2, "shadow": True,
    },
    "funny_meme": {
        "mask": (0, 0, 0), "mask_alpha": 120,
        "text": (255, 232, 40), "stroke": (20, 20, 20), "accent": (255, 90, 40),
        "label": "爆笑", "font": FONT_HEI, "stroke_w": 5, "shadow": True,
    },
    "luxury_gold": {
        "mask": (8, 8, 10), "mask_alpha": 185,
        "text": (240, 216, 150), "stroke": (0, 0, 0), "accent": (200, 170, 100),
        "label": "", "font": FONT_BOLD, "stroke_w": 2, "shadow": True,
    },
}
DEFAULT_STYLE = STYLES["bold_text"]


def _parse_ratio(ratio):
    m = re.match(r"^\s*(\d+)\s*[:：xX×]\s*(\d+)\s*$", str(ratio or ""))
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        if w > 0 and h > 0 and w / h < 5 and h / w < 5:
            return w, h
    return None


def _fit_cover(img, ratio):
    """按目标比例居中裁剪，返回一个新图（不拉伸变形）。"""
    r = _parse_ratio(ratio)
    if not r:
        return img.copy()
    tw, th = r
    w, h = img.size
    target = tw / th
    current = w / h
    if abs(current - target) < 0.02:
        return img.copy()
    if current > target:              # 原图更宽，裁左右
        nw = int(round(h * target))
        left = (w - nw) // 2
        return img.crop((left, 0, left + nw, h))
    else:                             # 原图更高，裁上下
        nh = int(round(w / target))
        top = int(h * 0.35) - nh // 2  # 略微偏上，保留人物/主体
        top = max(0, min(h - nh, top))
        return img.crop((0, top, w, top + nh))


def _bottom_gradient(size, color, alpha):
    """底部渐变遮罩：越往下越不透明，保证文字区域可读。"""
    w, h = size
    mask = Image.new("L", (1, h), 0)
    px = mask.load()
    start = int(h * 0.32)
    for y in range(h):
        if y < start:
            px[0, y] = 0
        else:
            t = (y - start) / max(1, h - start)
            px[0, y] = int(alpha * (t ** 1.35))
    mask = mask.resize((w, h))
    layer = Image.new("RGBA", size, color + (0,))
    layer.putalpha(mask)
    return layer


def _wrap(text, font, max_width, draw, max_lines=5):
    """按像素宽度对中文自动换行。"""
    lines = []
    for para in str(text or "").split("\n"):
        para = para.strip()
        if not para:
            continue
        cur = ""
        for ch in para:
            trial = cur + ch
            if cur and draw.textlength(trial, font=font) > max_width:
                lines.append(cur)
                cur = ch
            else:
                cur = trial
        if cur:
            lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and draw.textlength(last + "…", font=font) > max_width:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines


def _fit_font(text, cfg, max_width, max_height, draw, font_path):
    """自动挑选能放下的最大字号。"""
    size = int(max_height * 0.46)
    size = max(30, min(size, int(max_width / 3)))
    for _ in range(40):
        font = _font(font_path, size)
        lines = _wrap(text, font, max_width, draw, max_lines=5)
        lh = int(size * 1.22)
        if len(lines) * lh <= max_height and all(
                draw.textlength(ln, font=font) <= max_width for ln in lines):
            return font, lines, lh
        size -= max(2, size // 30)
        if size < 24:
            break
    font = _font(font_path, 24)
    return font, _wrap(text, font, max_width, draw, 5), int(24 * 1.22)


def compose(base_bytes, text, style_key="bold_text", ratio="3:4"):
    """把文字合成到底图上，返回 PNG bytes。

    base_bytes: 底图原始字节
    text:       要印在图上的文字
    style_key:  COVER_STYLES 里的 key
    ratio:      目标比例，如 3:4
    """
    if not base_bytes:
        raise RuntimeError("缺少底图")
    if not str(text or "").strip():
        raise RuntimeError("缺少图片上的文字")

    img = Image.open(io.BytesIO(base_bytes))
    img.load()
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGB")
    img = _fit_cover(img, ratio).convert("RGB")

    w, h = img.size
    canvas = img.convert("RGBA")
    cfg = STYLES.get(style_key) or DEFAULT_STYLE

    # 底部渐变遮罩
    canvas = Image.alpha_composite(canvas, _bottom_gradient((w, h), cfg["mask"], cfg["mask_alpha"]))

    draw = ImageDraw.Draw(canvas)

    # 左上角标签
    label = cfg.get("label") or ""
    if label:
        lf = _font(cfg["font"], max(20, int(w * 0.042)))
        pad_x, pad_y = int(w * 0.035), int(w * 0.022)
        box = draw.textbbox((0, 0), label, font=lf)
        tw, th = box[2] - box[0], box[3] - box[1]
        draw.rounded_rectangle(
            (pad_x, pad_y, pad_x + tw + pad_x // 2, pad_y + th + pad_y),
            radius=int(pad_y * 0.6), fill=cfg["accent"])
        draw.text((pad_x + pad_x // 4, pad_y - box[1] + pad_y // 2), label,
                  font=lf, fill=(255, 255, 255))

    # 底部装饰条
    bar_h = max(4, int(h * 0.009))
    draw.rectangle((0, h - bar_h, w, h), fill=cfg["accent"])

    # 主文字：放在底部 58% 区域，居中
    zone_top = int(h * 0.50)
    zone_bottom = int(h * 0.92)
    zone_w = int(w * 0.88)
    font, lines, line_h = _fit_font(text, cfg, zone_w, zone_bottom - zone_top, draw, cfg["font"])

    total_h = line_h * len(lines)
    y = zone_top + max(0, (zone_bottom - zone_top - total_h) // 2)
    stroke_w = max(0, int(cfg.get("stroke_w", 0) * w / 800))
    shadow_on = cfg.get("shadow")

    for line in lines:
        lw = draw.textlength(line, font=font)
        x = (w - lw) / 2
        if shadow_on:
            off = max(2, int(font.size * 0.055))
            draw.text((x + off, y + off), line, font=font,
                      fill=(0, 0, 0, 150))
        if stroke_w:
            draw.text((x, y), line, font=font, fill=cfg["text"],
                      stroke_width=stroke_w, stroke_fill=cfg["stroke"])
        else:
            draw.text((x, y), line, font=font, fill=cfg["text"])
        y += line_h

    out = Image.new("RGB", (w, h), (255, 255, 255))
    out.paste(canvas, mask=canvas.split()[3])
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
